#!/usr/bin/env python3
"""Audit existing LP/QP/SDP raw files with common criteria; never run a solver."""
import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cluster_opt import bandwidth, partition, scheduling
from cluster_opt.common import parse_kv_text, read_number_lines
from cluster_opt.metrics import stopping_metrics
from scripts.delivery.collect_muxi_evidence import REQUIRED


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ranks(path):
    values = read_number_lines(path)
    require(values and all(math.isfinite(v) and v > 0 and v.is_integer() for v in values),
            'Invalid rank list')
    return [int(v) for v in values]


def parameters(argv, expected):
    require(isinstance(argv, list) and argv, 'Missing recorded solver argv')
    for flag, expected_value in expected.items():
        require(argv.count(flag) == 1, 'Missing/duplicate parameter: ' + flag)
        at = argv.index(flag)
        require(at + 1 < len(argv), 'Missing parameter value: ' + flag)
        value = float(argv[at + 1])
        require(math.isfinite(value) and value == expected_value, 'Unexpected parameter: ' + flag)


def evaluate_app(app, run, source, temporary):
    out = run / app
    for name in REQUIRED[app]:
        path = out / name
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError('Missing or empty required evidence: ' + app + '/' + name)
    summary = json.loads((out / 'summary.json').read_text())
    require(summary.get('check') == 'pass' and summary.get('status') == 'OPTIMAL',
            'Original application did not report pass/OPTIMAL')
    solver = out / 'solver'
    log = (solver / 'solver.log').read_text(errors='replace')
    require(bool(log.strip()), 'Empty solver log')
    argv = summary.get('solver_argv') or summary.get('command')
    require(argv and Path(argv[0]).name == 'cluster-' + app, 'Unexpected application executable')
    data_path = source / 'examples' / app
    if (out / 'input').is_dir():
        for p in data_path.iterdir():
            if p.suffix in ('.csv', '.json'):
                require(sha(out / 'input' / p.name) == sha(p), 'Run input differs: ' + p.name)
    if app == 'bandwidth':
        parameters(argv, {'-ifPre': 0, '-savesol': 1, '-dPrimalTol': 1e-6,
                          '-dDualTol': 1e-8, '-dGapTol': 1e-8, '-nIterLim': 10000, '-dTimeLim': 60})
        case, edges = bandwidth.load_case(data_path)
        model = bandwidth.build_model(case, edges)
        generated = temporary / 'bandwidth.mps'
        bandwidth.write_mps(generated, model)
        raw = json.loads((solver / 'summary.json').read_text())
        require(raw['terminationCode'] == 'OPTIMAL', 'Raw solver is not OPTIMAL')
        iterate = str(raw['terminationIterate'])
        require(iterate in ('LAST_ITERATE', 'AVERAGE_ITERATE'), 'Unknown termination iterate')
        selected = dict(raw)
        suffix = 'Average' if iterate == 'AVERAGE_ITERATE' else ''
        if suffix:
            selected['dPrimalFeas'] = raw['dPrimalFeasAverage']
        result = bandwidth.recover(case, edges, model,
                    json.loads((solver / 'solution.json').read_text())['col_value'], selected, log)
        require(result['solve_path'] == 'gpu_main_loop', 'LP did not enter main loop')
        result = {k: v for k, v in result.items() if k != 'rows'}
        result.update(termination_iterate=iterate, absolute_gap=abs(float(raw['dDualityGap' + suffix])))
        model_name = 'bandwidth.mps'
        # Compare full application output table, not just its objective.
        expected_rows = bandwidth.recover(case, edges, model,
                    json.loads((solver / 'solution.json').read_text())['col_value'], selected, log)['rows']
        table_names = [('bandwidth.csv', expected_rows)]
    elif app == 'scheduling':
        parameters(argv, {'--presolve': 0, '--eps_opt': 1e-6, '--eps_feas': 1e-6,
                          '--time_limit': 60, '--iter_limit': 100000})
        data = scheduling.load_case(data_path)
        model = scheduling.build_model(data)
        generated = temporary / 'schedule.qps'
        scheduling.write_qps(generated, model)
        raw = parse_kv_text((solver / 'schedule_summary.txt').read_text())
        require(raw['Termination Reason'] == 'OPTIMAL', 'Raw solver is not OPTIMAL')
        recovered = scheduling.recover(data, model, read_number_lines(solver / 'schedule_primal_solution.txt'), raw)
        table_names = [('allocation.csv', recovered['allocation']),
                       ('node_utilization.csv', recovered['nodes'])]
        result = {k: v for k, v in recovered.items() if k not in ('allocation', 'nodes')}
        model_name = 'schedule.qps'
    else:
        parameters(argv, {'-T': 180, '-e': 1e-4})
        nodes, edges = partition.load_graph(data_path)
        generated = temporary / 'partition.dat-s'
        partition.write_sdpa(generated, len(nodes), edges)
        raw = parse_kv_text((solver / 'partition_summary.txt').read_text())
        solved = {'summary': raw, 'values': read_number_lines(solver / 'partition_primal_factor.txt'),
                  'rank_list': ranks(solver / 'partition_rank_list.txt')}
        result = partition._evaluate(len(nodes), edges, solved)
        result['groups'] = list(result['groups'])
        four = out / 'model_check'
        four_model = temporary / 'four.dat-s'
        partition.write_sdpa(four_model, 4, [(0, 1, 1.), (2, 3, 1.)])
        require(sha(four_model) == sha(four / 'four.dat-s'), 'Raw four-point model differs')
        four_log = (four / 'solver.log').read_text(errors='replace')
        require(bool(four_log.strip()), 'Empty four-point solver log')
        four_raw = parse_kv_text((four / 'four_summary.txt').read_text())
        small = partition._evaluate(4, [(0, 1, 1.), (2, 3, 1.)],
                    {'summary': four_raw, 'values': read_number_lines(four / 'four_primal_factor.txt'),
                     'rank_list': ranks(four / 'four_rank_list.txt')})
        require(small['discrete_cross_weight'] == 0 and float(four_raw['Primal Objective Value']) < -.5,
                'Four-point direction/cut check failed')
        result['four_point_stopping_metrics'] = stopping_metrics('partition', four_raw)
        result['four_point_check'] = 'pass'
        with (out / 'groups.csv').open(newline='') as f:
            rows = list(csv.DictReader(f))
        require(len(rows) == len(nodes) and len({int(x['local_id']) for x in rows}) == len(nodes),
                'Incomplete/duplicate partition output')
        groups = {int(x['local_id']): int(x['group']) for x in rows}
        require(set(groups) == set(range(len(nodes))) and set(groups.values()) == {0, 1}, 'Invalid groups')
        require(sum(groups.values()) == len(nodes) // 2, 'Unbalanced groups')
        require(all(str(row['original_id']) == str(nodes[int(row['local_id'])]['original_id']) for row in rows),
                'Original ID mapping differs')
        require(partition._cut([groups[i] for i in range(len(nodes))], edges) == result['discrete_cross_weight'],
                'Published groups cut differs from recomputed factor rounding')
        table_names = []
        model_name = 'partition.dat-s'
    require(sha(generated) == sha(solver / model_name), 'Raw model differs from frozen input/model generator')
    for filename, expected_rows in table_names:
        with (out / filename).open(newline='') as f:
            actual = list(csv.DictReader(f))
        expected = [{k: str(v) for k, v in row.items()} for row in expected_rows]
        require(actual == expected, 'Application output table differs: ' + filename)
    result['solver_stopping_metrics'] = stopping_metrics(app, raw)
    result['raw_solver_metrics'] = raw
    result['parameters_checked'] = True
    result['raw_model_matches_frozen_source'] = True
    result['numeric_pass'] = True
    # This auditor deliberately makes no vendor-kernel execution inference from a name or linked library.
    result['gpu_evidence_scope'] = 'Numeric audit only; consult platform-specific original device evidence.'
    result['device_log_first_line'] = log.splitlines()[0]
    result['files'] = {}
    for p in sorted(out.rglob('*')):
        require(not p.is_symlink(), 'Symlink in original evidence: ' + str(p.relative_to(run)))
        if p.is_file():
            result['files'][str(p.relative_to(out))] = sha(p)
    ledger = out / 'output_sha256.json'
    if ledger.is_file():
        for name, digest in json.loads(ledger.read_text()).items():
            file = out / name
            require(not Path(name).is_absolute() and '..' not in Path(name).parts,
                    'Unsafe raw ledger path')
            require(sha(file) == digest, 'Original output ledger mismatch: ' + name)
        result['original_hash_ledger_verified'] = True
    return result


def audit(platform, run, source):
    manifest = json.loads((ROOT / 'configs/tested_platform_versions.json').read_text())
    spec = manifest['platforms'][platform]
    for name, digest in manifest['common_numeric_criteria_files'].items():
        require(sha(ROOT / name) == digest, 'Shared checker changed: ' + name)
    commit = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    require(commit == spec['code_commit'], 'Source checkout is not the pinned tested commit')
    require(not subprocess.check_output(['git', '-C', str(source), 'status', '--porcelain', '--untracked-files=no']),
            'Source checkout has tracked modifications')
    for name, digest in manifest['input_sha256'].items():
        require(sha(source / name) == digest, 'Frozen source input differs: ' + name)
    result = {'platform': platform, 'input_model_source_commit': commit,
              'criteria_commit': manifest['common_numeric_criteria_commit'], 'new_solver_runs': 0,
              'execution_commit_provenance': 'Use original platform build/binary records; source checkout alone does not prove execution provenance.',
              'results': {}}
    with tempfile.TemporaryDirectory(prefix='existing-run-audit-') as tmp:
        for app in ('bandwidth', 'scheduling', 'partition'):
            try:
                result['results'][app] = evaluate_app(app, run, source, Path(tmp))
            except (FileNotFoundError, NotADirectoryError) as exc:
                result['results'][app] = {'numeric_pass': False, 'status': 'MISSING_EVIDENCE', 'error': str(exc)}
            except Exception as exc:
                result['results'][app] = {'numeric_pass': False, 'status': 'FAIL', 'error': str(exc)}
    result['numeric_pass'] = all(x['numeric_pass'] for x in result['results'].values())
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--platform', choices=['muxi', 'h100'], required=True)
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--report', type=Path, required=True)
    a = p.parse_args()
    run, report = a.run.resolve(), a.report.resolve()
    require(not report.is_relative_to(run), 'Report must be outside original run')
    require(not report.exists(), 'Refusing to replace existing audit report')
    result = audit(a.platform, run, a.source.resolve())
    report.parent.mkdir(parents=True, exist_ok=True)
    with report.open('x') as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')
    print(json.dumps({'numeric_pass': result['numeric_pass'], 'results':
          {k: {'numeric_pass': v['numeric_pass'], 'status': v.get('status', 'PASS'), 'error': v.get('error')}
           for k, v in result['results'].items()}}, ensure_ascii=False, indent=2))
    return 0 if result['numeric_pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
