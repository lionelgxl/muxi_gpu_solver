#!/usr/bin/env python3
"""CPU independent checks from the nine frozen CSV/JSON inputs (SciPy optional)."""
import csv, hashlib, json
from pathlib import Path
import numpy as np
from scipy.optimize import minimize, LinearConstraint, Bounds
ROOT=Path(__file__).resolve().parents[1]
def rows(app,file):return list(csv.DictReader((ROOT/'examples'/app/file).open()))
def main():
    # Independent residual-network maximum flow; no solver model or output used.
    links=rows('bandwidth','links.csv');case=json.loads((ROOT/'examples/bandwidth/case.json').read_text())
    residual={}
    for e in links:
        i,j=int(e['src']),int(e['dst']);residual.setdefault(i,{});residual.setdefault(j,{})
        residual[i][j]=residual[i].get(j,0.)+float(e['capacity']);residual[j].setdefault(i,0.)
    value=0.;source=int(case['source']);sink=int(case['sink'])
    while True:
        prev={source:None};queue=[source]
        for i in queue:
            for j,v in residual[i].items():
                if v>1e-12 and j not in prev:prev[j]=i;queue.append(j)
        if sink not in prev:break
        j=sink;amount=float('inf')
        while prev[j] is not None:amount=min(amount,residual[prev[j]][j]);j=prev[j]
        j=sink
        while prev[j] is not None:
            i=prev[j];residual[i][j]-=amount;residual[j][i]=residual[j].get(i,0.)+amount;j=i
        value+=amount
    # Eliminate utilization variables, optimize the convex objective directly in x.
    ns=rows('scheduling','nodes.csv');ts=rows('scheduling','tasks.csv');cs=rows('scheduling','costs.csv')
    m,n=len(ns),len(ts);capacity=np.array([float(v['capacity']) for v in ns]);demand=np.array([float(v['demand']) for v in ts])
    costmap={(v['node'],v['task']):float(v['cost']) for v in cs}
    costs=np.array([[costmap[(i['id'],j['id'])] for j in ts] for i in ns]);cmax=max(1.,float(np.max(abs(costs))))
    lam=json.loads((ROOT/'examples/scheduling/case.json').read_text())['lambda'];ubar=sum(demand)/sum(capacity)
    def objective(x):
        x=x.reshape(m,n);u=(x@demand)/capacity
        return float(np.sum(costs*x)/(n*cmax)+lam*np.mean((u-ubar)**2))
    def gradient(x):
        x=x.reshape(m,n);u=(x@demand)/capacity
        return (costs/(n*cmax)+(2*lam/m*(u-ubar)/capacity)[:,None]*demand[None,:]).ravel()
    task=np.tile(np.eye(n),(1,m));load=np.kron(np.eye(m),demand[None,:])
    result=minimize(objective,np.full(m*n,1/m),jac=gradient,method='SLSQP',bounds=Bounds(0.,1.),constraints=[LinearConstraint(task,1.,1.),LinearConstraint(load,0.,capacity)],options={'ftol':1e-13,'maxiter':3000})
    if not result.success:raise RuntimeError(result.message)
    # Positive edge weights imply a nonnegative cut. A balanced union of connected
    # components gives a zero cut and a feasible PSD matrix ss^T with zero SDP cost.
    nodes=rows('partition','nodes.csv');es=rows('partition','edges.csv');adj={int(v['local_id']):set() for v in nodes}
    for e in es:
        i,j=int(e['src']),int(e['dst']);assert float(e['weight'])>=0;adj[i].add(j);adj[j].add(i)
    remaining=set(adj);components=[]
    while remaining:
        stack=[min(remaining)];remaining.remove(stack[0]);group=[]
        while stack:
            i=stack.pop();group.append(i)
            for j in adj[i]:
                if j in remaining:remaining.remove(j);stack.append(j)
        components.append(sorted(group))
    subsets={0:[]}
    for group in components:
        for size,chosen in list(subsets.items()):subsets.setdefault(size+len(group),chosen+group)
    half=len(nodes)//2;assert half in subsets
    chosen=set(subsets[half]);cross=sum(float(e['weight']) for e in es if (int(e['src']) in chosen)!=(int(e['dst']) in chosen));assert cross==0
    data={'bandwidth':{'max_flow':value},'scheduling':{'application_objective':result.fun,'iterations':result.nit,'success':True,'task_sum_error':float(np.max(abs(task@result.x-1))),'capacity_violation':max(0.,float(np.max(load@result.x-capacity))),'method':'SciPy SLSQP; utilization eliminated; analytic objective gradient'},
          'partition':{'component_sizes':sorted([len(g) for g in components],reverse=True),'group0':sorted(chosen),'group1':sorted(set(adj)-chosen),'cross_weight':cross,'sdp_feasible_zero_objective':True,'certificate':'Balanced signs s: X=ss^T, diag=1, X1=0; all positive edges within components'},
          'input_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'examples').glob('*/*')) if p.is_file() and p.suffix in ('.csv','.json')}}
    out=ROOT/'artifacts/cpu_reference.json';out.parent.mkdir(exist_ok=True);out.write_text(json.dumps(data,indent=2)+'\n');print(json.dumps(data,indent=2))
if __name__=='__main__':main()
