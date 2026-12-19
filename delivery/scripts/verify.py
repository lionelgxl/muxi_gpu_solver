#!/usr/bin/env python3
"""Independent application-level verification of a single fresh solver output."""
import argparse, json
from pathlib import Path
import numpy as np

DEL=Path(__file__).resolve().parents[1]
FILES={'lp':'network','qp':'allocation','sdp':'partition'}

def read_summary(path):
    return dict(line.split(': ',1) for line in path.read_text().splitlines() if ': ' in line)

def verify(app, out, cases=DEL/'cases', rules=None):
    rules=rules or json.loads((DEL/'configs/acceptance.json').read_text())
    case=json.loads((cases/(FILES[app]+'.json')).read_text()); t=rules[app]
    metrics={}; checks={}; output={}
    def check(name,value,limit):
        value=float(value); metrics[name]={'value':value,'limit':limit}
        checks[name]=bool(np.isfinite(value) and value<=limit)
    def finite(name,arr):checks[name]=bool(np.isfinite(arr).all())
    if app=='lp':
        s=json.loads((out/'summary.json').read_text()); sol=json.loads((out/'solution.json').read_text())
        x=np.asarray(sol['col_value']); y=np.asarray(sol['row_dual']); z=np.asarray(sol['col_dual'])
        A=np.asarray(case['A']); c=np.asarray(case['c']); cap=np.asarray(case['edges'])[:,2]
        assert x.shape==c.shape and y.shape==(A.shape[0],) and z.shape==x.shape
        finite('finite_solution',np.r_[x,y,z]); obj=float(c@x)
        check('absolute_feasibility',max(np.abs(A@x).max(),np.maximum(-x,0).max(),np.maximum(x-cap,0).max()),t['absolute_feasibility'])
        check('relative_objective_error',abs(-obj-case['reference_throughput'])/(1+abs(case['reference_throughput'])),t['relative_objective_error'])
        check('stationarity_inf',np.abs(c-A.T@y-z).max(),t['stationarity_inf'])
        dual=float(cap@np.minimum(z,0))
        check('relative_certificate_gap',abs(obj-dual)/(1+abs(obj)+abs(dual)),t['relative_certificate_gap'])
        dr=s['dRelDualFeas']; gap=s['dRelDualityGap']; status=s['terminationCode']; secs=s['dSolvingTime']
        output={'throughput_gbit_s':-obj,'link_flows':[{'from':i,'to':j,'capacity_gbit_s':v,'flow_gbit_s':float(f)} for (i,j,v),f in zip(case['edges'],x)],'dual_objective':dual}
    elif app=='qp':
        s=read_summary(out/'allocation_summary.txt'); x=np.loadtxt(out/'allocation_primal_solution.txt',ndmin=1)
        Q=np.asarray(case['Q']); c=np.asarray(case['c']); n=case['nodes']; k=case['tasks']
        assert x.shape==(k*n,); finite('finite_solution',x)
        share=x.reshape(k,n); loads=np.asarray(case['work'])@share; cap=np.asarray(case['capacity'])
        obj=float(.5*x@Q@x+c@x)
        check('absolute_feasibility',max(np.abs(share.sum(axis=1)-1).max(),np.maximum(-x,0).max(),np.maximum(x-1,0).max(),np.maximum(loads-cap,0).max()),t['absolute_feasibility'])
        check('relative_objective_error',abs(obj-case['reference_objective'])/(1+abs(case['reference_objective'])),t['relative_objective_error'])
        check('stationarity_inf',np.abs(Q@x+c).max(),t['stationarity_inf'])
        output={'allocation_fractions':share.tolist(),'node_loads':loads.tolist(),'node_utilizations':(loads/cap).tolist(),'objective':obj}
        dr=s['Relative Dual Residual']; gap=s['Relative Objective Gap']; status=s['Termination Reason']; secs=s['Runtime (sec)']
    else:
        s=read_summary(out/'partition_summary.txt'); n=case['n']; L=np.asarray(case['L']); C=L/4
        ranks=np.loadtxt(out/'partition_rank_list.txt',dtype=int,ndmin=1)
        assert ranks.shape==(1,) and 0<ranks[0]<=n
        factor=np.loadtxt(out/'partition_primal_factor.txt',ndmin=1); assert factor.size==n*ranks[0]
        V=factor.reshape(n,int(ranks[0]),order='F'); X=V@V.T
        # CARDAL stores ALM multipliers lambda in L=<C,X>+lambda'(A(X)-b).
        # The standard maximization dual uses y=-lambda, slack C-A*(y).
        y=-np.loadtxt(out/'partition_dual_solution.txt',ndmin=1); assert y.shape==(n+1,)
        finite('finite_solution',np.r_[factor,y]); obj=float(np.sum(C*X))
        check('diagonal_error',np.abs(np.diag(X)-1).max(),t['diagonal_error'])
        check('balance_error',abs(X.sum()/n),t['balance_error'])
        check('psd_violation',max(0,-np.linalg.eigvalsh(X).min()),t['psd_violation'])
        check('relative_objective_error',abs(obj-case['reference_objective'])/(1+abs(case['reference_objective'])),t['relative_objective_error'])
        slack=C-np.diag(y[:n])-y[n]*np.ones((n,n))/n
        check('dual_psd_violation',max(0,-np.linalg.eigvalsh(slack).min()),t['dual_psd_violation'])
        dual=float(y[:n].sum())
        check('relative_certificate_gap',abs(obj-dual)/(1+abs(obj)+abs(dual)),t['relative_certificate_gap'])
        rng=np.random.default_rng(case['rounding_seed']); best=None
        for _ in range(case['rounding_trials']):
            order=np.argsort(V@rng.normal(size=V.shape[1]),kind='stable'); labels=np.zeros(n,dtype=int); labels[order[n//2:]]=1
            cost=sum(w for i,j,w in case['edges'] if labels[i]!=labels[j])
            if best is None or cost<best[0]:best=(cost,labels.copy())
        cost,labels=best; groups=[np.where(labels==i)[0].tolist() for i in [0,1]]
        checks['partition_coverage']=sorted(groups[0]+groups[1])==list(range(n)) and len(set(groups[0])&set(groups[1]))==0
        checks['balanced_groups']=all(len(g)==n//2 for g in groups)
        output={'relaxation_objective':obj,'groups':groups,'cross_group_communication_weight':cost,'rounding_seed':case['rounding_seed'],
                'rounding_trials':case['rounding_trials'],'rank':int(ranks[0]),'dual_objective':dual,
                'dual_convention':'standard dual y is minus the native CARDAL ALM multiplier',
                'note':'candidate grouping; no global optimality claim for the discrete solution'}
        dr=s['Relative Dual Residual']; gap=s['Relative Objective Gap']; status=s['Termination Reason']; secs=s['Runtime (sec)']
    check('reported_relative_dual_residual',abs(float(dr)),t['reported_relative_dual_residual'])
    check('reported_relative_gap',abs(float(gap)),t['reported_relative_gap'])
    checks['optimal_termination']=status=='OPTIMAL'
    checks['nonnegative_finite_solver_seconds']=bool(np.isfinite(float(secs)) and float(secs)>=0)
    return {'application':app,'case_id':case['case_id'],'status':status,'objective':obj,'solver_seconds':float(secs),
            'metrics':metrics,'checks':checks,'application_output':output,'numerical_pass':all(checks.values())}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--app',choices=list(FILES),required=True); p.add_argument('--run',type=Path,required=True)
    a=p.parse_args(); result=verify(a.app,a.run)
    (a.run/'application_output.json').write_text(json.dumps(result['application_output'],ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    (a.run/'numerical_verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)); return 0 if result['numerical_pass'] else 1

if __name__=='__main__':raise SystemExit(main())
