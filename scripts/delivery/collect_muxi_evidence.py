#!/usr/bin/env python3
"""Archive existing Muxi evidence and deployment metadata; no solver execution."""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

EXPECTED_COMMIT = '0ab2e6b6518e227c492b0bbfea4863baca139b91'
BINARIES = {'bandwidth': 'engines/bandwidth/build-mx/bin/cluster-bandwidth',
            'scheduling': 'engines/scheduling/build-mx/cluster-scheduling',
            'partition': 'engines/partition/build/cluster-partition'}
REQUIRED = {
    'bandwidth': ['summary.json', 'bandwidth.csv', 'variable_map.json', 'solver/solver.log',
                  'solver/bandwidth.mps', 'solver/summary.json', 'solver/solution.json'],
    'scheduling': ['summary.json', 'allocation.csv', 'node_utilization.csv', 'variable_map.json',
                   'solver/solver.log', 'solver/schedule.qps', 'solver/schedule_summary.txt',
                   'solver/schedule_primal_solution.txt'],
    'partition': ['summary.json', 'groups.csv', 'id_map.csv', 'solver/solver.log',
                  'solver/partition.dat-s', 'solver/partition_summary.txt',
                  'solver/partition_rank_list.txt', 'solver/partition_primal_factor.txt',
                  'model_check/solver.log', 'model_check/four.dat-s', 'model_check/four_summary.txt',
                  'model_check/four_rank_list.txt', 'model_check/four_primal_factor.txt']}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def command(argv):
    try:
        p = subprocess.run(argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        return {'argv': argv, 'returncode': p.returncode, 'output': p.stdout}
    except (OSError, subprocess.SubprocessError) as e:
        return {'argv': argv, 'error': str(e)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True, help='Original target-machine project root')
    p.add_argument('--run', type=Path, required=True, help='Existing run, normally runs/muxi/20261218-202652')
    p.add_argument('--archive', type=Path, required=True, help='New internal .tar.gz path outside raw run')
    a = p.parse_args()
    source, run, archive = a.source.resolve(), a.run.resolve(), a.archive.resolve()
    if not run.is_dir() or archive.is_relative_to(run) or archive.exists():
        p.error('Existing raw run required; archive must be new and outside original run')
    sidecar = archive.with_name(archive.name + '.sha256')
    if sidecar.exists():
        p.error('Checksum sidecar already exists')
    originals = {}
    for f in sorted(run.rglob('*')):
        if f.is_symlink():
            p.error('Evidence symlink requires manual review: ' + str(f))
        if f.is_file():
            originals[f] = 'run/' + str(f.relative_to(run))
    before = {name: sha(f) for f, name in originals.items()}
    missing = [app + '/' + name for app, names in REQUIRED.items()
               for name in names if not (run / app / name).is_file()]
    # These commands query versions/inventory only. No solver executable is invoked.
    commands = [command([tool, '--version']) for tool in ('python3', 'gcc', 'g++', 'cmake')]
    commands.append(command(['ht-smi']))
    cuda = Path(os.environ['CUDA_HOME']) if os.environ.get('CUDA_HOME') else None
    hpcc = Path(os.environ['HPCC_PATH']) if os.environ.get('HPCC_PATH') else None
    if cuda:
        commands.append(command([str(cuda / 'bin/nvcc'), '--version']))
    metadata = {
        'recorded_at': datetime.datetime.now().astimezone().isoformat(),
        'declared_experiment_code_commit': EXPECTED_COMMIT,
        'collection_checkout': command(['git', '-C', str(source), 'rev-parse', 'HEAD']),
        'collection_worktree_status': command(['git', '-C', str(source), 'status', '--porcelain']),
        'no_new_solver_runs': True, 'original_run_path': str(run),
        'required_raw_files_missing': missing, 'raw_hashes': before,
        'environment': {k: os.environ.get(k, '') for k in
                        ('HPCC_PATH', 'CUDA_HOME', 'CUDA_PATH', 'CUCC_TARGETS', 'HIGHS_HOME',
                         'LD_LIBRARY_PATH', 'CMAKE', 'CC', 'CXX')},
        'version_and_device_queries': commands, 'binaries': {}, 'toolkit_layout': {},
        'sdk_files_are_metadata_only_not_redistributed': True,
        'note': 'Collection-time environment is not proof of historical build flags. Original CMake caches/logs are archived separately when present.'}
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='muxi-collection-') as temp:
        stage = Path(temp)
        additions = {}
        for app, relative in BINARIES.items():
            binary = source / relative
            entry = {'path': relative, 'present': binary.is_file()}
            if binary.is_file():
                entry.update(sha256=sha(binary), ldd=command(['ldd', str(binary)]))
                additions[binary] = 'binaries/' + app + '/' + binary.name
            metadata['binaries'][app] = entry
            for name in ('CMakeCache.txt', 'CMakeFiles/CMakeOutput.log', 'CMakeFiles/CMakeError.log',
                         'CMakeFiles/rules.ninja', 'compile_commands.json'):
                f = binary.parent / name
                # bandwidth binary lives in bin/, while its CMake cache is one directory above.
                if app == 'bandwidth':
                    f = binary.parent.parent / name
                if f.is_file():
                    additions[f] = 'build/' + app + '/' + name
        for pfx_name, prefix in [('cuda_home', cuda), ('hpcc', hpcc),
                                  ('highs', Path(os.environ['HIGHS_HOME']) if os.environ.get('HIGHS_HOME') else
                                   source / 'engines/bandwidth/.coinor-deps/highs')]:
            if not prefix or not prefix.is_dir():
                metadata['toolkit_layout'][pfx_name] = {'present': False}
                continue
            layout = {'present': True, 'prefix': str(prefix), 'entries': []}
            for sub in ('bin', 'lib', 'lib64', 'include', 'htgpu_llvm/bin', 'htgpu_llvm/lib',
                        'tools/cu-bridge', 'tools/cu-bridge/bin'):
                directory = prefix / sub
                if directory.is_dir():
                    for f in sorted(directory.iterdir()):
                        entry = {'path': str(f.relative_to(prefix)), 'symlink': f.is_symlink(),
                                 'resolved': str(f.resolve()), 'is_file': f.is_file()}
                        if f.is_file():
                            entry['sha256'] = sha(f)
                        layout['entries'].append(entry)
            metadata['toolkit_layout'][pfx_name] = layout
        if cuda and (cuda / 'bin/nvcc').is_file():
            wrapper = cuda / 'bin/nvcc'
            # Save an original text wrapper, never substitute a guessed wrapper or proprietary ELF.
            if wrapper.stat().st_size < 1024 * 1024 and wrapper.read_bytes().startswith(b'#!'):
                copied = stage / 'original-nvcc-wrapper'
                shutil.copyfile(wrapper, copied)
                additions[copied] = 'environment/original-nvcc-wrapper'
                metadata['original_nvcc_wrapper_text_saved'] = True
            else:
                metadata['original_nvcc_wrapper_text_saved'] = False
        meta_file = stage / 'collection.json'
        meta_file.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n')
        additions[meta_file] = 'collection.json'
        # Dereference known build binaries for a self-contained internal archive; raw symlinks were rejected.
        with archive.open('xb') as output:
            with tarfile.open(fileobj=output, mode='w:gz', dereference=True) as t:
                for f, name in {**originals, **additions}.items():
                    t.add(f, arcname=name, recursive=False)
        with tarfile.open(archive) as t:
            for f, name in originals.items():
                h = hashlib.sha256(t.extractfile(name).read()).hexdigest()
                if h != before[name] or sha(f) != before[name]:
                    raise RuntimeError('Raw evidence changed during collection: ' + name)
    digest = sha(archive)
    with sidecar.open('x') as f:
        f.write(digest + '  ' + archive.name + '\n')
    print(json.dumps({'archive': str(archive), 'sha256': digest,
                      'original_files_byte_verified': len(before), 'missing_required_raw_files': missing,
                      'new_solver_runs': 0, 'numeric_audit': 'NOT_RUN_USE_audit_existing_run.py'},
                     ensure_ascii=False, indent=2))
    return 1 if missing else 0


if __name__ == '__main__':
    raise SystemExit(main())
