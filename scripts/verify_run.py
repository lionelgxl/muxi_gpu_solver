#!/usr/bin/env python3
"""Recompute application results and same-process GPU evidence from raw runs."""
import argparse, hashlib, json, math, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cluster_opt import bandwidth, scheduling, partition
from cluster_opt.common import parse_kv_text, read_number_lines
from cluster_opt.metrics import stopping_metrics
from cluster_opt.solvers import trace_summary, sha

def verify_app(out):
    app=out.name;s=json.loads((out/'summary.json').read_text());solver=out/'solver'
    assert s['check']=='pass' and s['status']=='OPTIMAL', 'Application did not pass'
    assert s['binary_unchanged'] and Path(s['command'][0]).name=='cluster-'+app
    assert sha(Path(s['command'][0]))==s['binary_sha256'], 'Binary changed since execution'
    frozen=json.loads((Path(__file__).resolve().parents[1]/'configs/acceptance.json').read_text())
    for name,h in json.loads((out/'input_sha256.json').read_text()).items():
        assert sha(out/'input'/name)==h
        assert frozen['input_sha256']['examples/'+app+'/'+name]==h, 'Canonical case mismatch'
    identity=json.loads((solver/'device_identity.json').read_text())
    proof=trace_summary(solver/'trace.sqlite',identity)
    assert proof==json.loads((solver/'gpu_execution.json').read_text())
    inventory=json.loads((solver/'device_inventory.json').read_text())
    assert proof['uuid'].lower()==inventory['uuid'].removeprefix('GPU-').lower()
    assert inventory['index'] in ('0','3') and 'H100' in proof['device_name']
    if app=='bandwidth':
        case,edges=bandwidth.load_case(out/'input');model=bandwidth.build_model(case,edges)
        raw=json.loads((solver/'summary.json').read_text())
        result=bandwidth.recover(case,edges,model,json.loads((solver/'solution.json').read_text())['col_value'],raw,(solver/'solver.log').read_text())
        assert math.isclose(result['throughput'],s['throughput'],rel_tol=0,abs_tol=1e-12)
        assert result['capacity_violation']==s['capacity_violation']
        assert result['constraint_error']==s['constraint_error']
    elif app=='scheduling':
        data=scheduling.load_case(out/'input');model=scheduling.build_model(data)
        raw=parse_kv_text((solver/'schedule_summary.txt').read_text())
        result=scheduling.recover(data,model,read_number_lines(solver/'schedule_primal_solution.txt'),raw)
        for k in ['application_objective','qps_objective','objective_gap','constraint_error','task_sum_error','fraction_bound_violation','capacity_violation','utilization_bound_violation','load_balance_error']:
            assert result[k]==s[k], 'Recomputed scheduling metric differs: '+k
    else:
        nodes,edges=partition.load_graph(out/'input')
        raw=parse_kv_text((solver/'partition_summary.txt').read_text())
        solved={'summary':raw,'values':read_number_lines(solver/'partition_primal_factor.txt'),'rank_list':[int(v) for v in read_number_lines(solver/'partition_rank_list.txt')]}
        result=partition._evaluate(len(nodes),edges,solved)
        for k in ['factor_length','expected_factor_length','rank','constraint_error','objective_gap','relaxation_objective','discrete_cross_weight']:
            assert result[k]==s[k], 'Recomputed partition metric differs: '+k
        import csv
        rows=list(csv.DictReader((out/'groups.csv').open()))
        assert len(rows)==len(nodes) and len({x['local_id'] for x in rows})==len(nodes)
        groups={int(x['local_id']):int(x['group']) for x in rows}
        assert sum(groups.values())==len(nodes)//2
        assert partition._cut([groups[i] for i in range(len(nodes))],edges)==s['discrete_cross_weight']
        four=out/'model_check'
        four_raw=parse_kv_text((four/'four_summary.txt').read_text())
        check=partition._evaluate(4,[(0,1,1.),(2,3,1.)],{'summary':four_raw,'values':read_number_lines(four/'four_primal_factor.txt'),'rank_list':[int(v) for v in read_number_lines(four/'four_rank_list.txt')]})
        assert check['discrete_cross_weight']==0
        trace_summary(four/'trace.sqlite',json.loads((four/'device_identity.json').read_text()))
    assert stopping_metrics(app,raw)==s['solver_stopping_metrics']
    for name,h in json.loads((out/'output_sha256.json').read_text()).items():
        assert sha(out/name)==h, 'Raw output changed: '+name
    return {'application':app,'pass':True,'raw_solution_recomputed':True,'raw_gpu_trace_recomputed':True,'binary_sha256':s['binary_sha256'],'build_commit':s['build_commit'],'kernel_count':proof['kernel_count']}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);a=p.parse_args()
    result={'pass':True,'results':[]}
    for app in ['bandwidth','scheduling','partition']:
        try:result['results'].append(verify_app(a.run/app))
        except Exception as exc:result['results'].append({'application':app,'pass':False,'error':str(exc)})
    result['pass']=all(r['pass'] for r in result['results'])
    print(json.dumps(result,ensure_ascii=False,indent=2))
    (a.run/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return 0 if result['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
