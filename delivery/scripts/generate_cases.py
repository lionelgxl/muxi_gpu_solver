#!/usr/bin/env python3
"""Deterministic synthetic application instances and independent certificates."""
import hashlib, json
from pathlib import Path
import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_flow

DEL = Path(__file__).resolve().parents[1]
SEED = 20261217

def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+'\n')

def mps(path, name, A, b, senses, c, upper=None, Q=None):
    lines = ['NAME          '+name, 'ROWS', ' N  COST']
    lines += [f' {s}  R{i}' for i,s in enumerate(senses)]
    lines += ['COLUMNS']
    for j in range(len(c)):
        entries = [('COST', c[j])] + [(f'R{i}',A[i,j]) for i in range(len(b)) if A[i,j] != 0]
        for r,v in entries:
            lines.append(f'    X{j:<7}  {r:<8}  {v:.17g}')
    lines += ['RHS'] + [f'    RHS1      R{i:<7}  {v:.17g}' for i,v in enumerate(b)]
    lines += ['BOUNDS']
    for j in range(len(c)):
        lines.append(f' LO BND1      X{j:<7}  0')
        if upper is not None:
            lines.append(f' UP BND1      X{j:<7}  {upper[j]:.17g}')
    if Q is not None:
        lines.append('QUADOBJ')
        for j in range(len(c)):
            for k in range(j+1):
                if Q[j,k] != 0:
                    lines.append(f'    X{j:<7}  X{k:<7}  {Q[j,k]:.17g}')
    path.write_text('\n'.join(lines+['ENDATA'])+'\n')

def main():
    dest = DEL/'cases'; dest.mkdir(exist_ok=True)
    rng = np.random.default_rng(SEED)
    width, layers = 6,4
    n = 2 + width*layers; sink=n-1
    edges=[]
    for j in range(width): edges.append([0,1+j,int(rng.integers(8,20))])
    for layer in range(layers-1):
        for i in range(width):
            for j in range(width):
                edges.append([1+layer*width+i,1+(layer+1)*width+j,int(rng.integers(2,9))])
    for j in range(width): edges.append([1+(layers-1)*width+j,sink,int(rng.integers(7,18))])
    A=np.zeros((n-2,len(edges))); c=np.zeros(len(edges))
    for k,(i,j,cap) in enumerate(edges):
        if i==0:c[k]=-1
        if 0<i<sink:A[i-1,k]-=1
        if 0<j<sink:A[j-1,k]+=1
    caps=np.array([e[2] for e in edges],dtype=float)
    ref=linprog(c,A_eq=A,b_eq=np.zeros(n-2),bounds=list(zip(np.zeros(len(edges)),caps)),method='highs')
    assert ref.success
    capmat=np.zeros((n,n),dtype=np.int64)
    for i,j,v in edges:capmat[i,j]=v
    mf=maximum_flow(csr_matrix(capmat),0,sink)
    assert abs(-ref.fun-mf.flow_value)<1e-9
    mps(dest/'network.mps','NETWORK',A,np.zeros(n-2),['E']*(n-2),c,caps)
    dump(dest/'network.json',{'case_id':'network-layered-26-v1','seed':SEED,'source':'synthetic layered directed network; capacity unit Gbit/s',
        'n':n,'source_node':0,'sink_node':sink,'edges':edges,'A':A.tolist(),'c':c.tolist(),
        'reference_throughput':int(mf.flow_value),'reference_method':'SciPy HiGHS LP + integer maximum flow',
        'reference_row_dual':ref.eqlin.marginals.tolist(),'reference_lower_dual':ref.lower.marginals.tolist(),
        'reference_upper_dual':ref.upper.marginals.tolist()})

    tasks,nodes=12,4; work=rng.integers(1,5,size=tasks).astype(float)
    capacity=np.array([12.,16.,20.,24.])
    xstar=rng.dirichlet(capacity/4,size=tasks)
    B=np.zeros((nodes,tasks*nodes)); E=np.zeros((tasks,tasks*nodes))
    for t in range(tasks):
        for j in range(nodes):B[j,t*nodes+j]=work[t]; E[t,t*nodes+j]=1
    Q=B.T@np.diag(1/capacity**2)@B+.2*np.eye(tasks*nodes)
    c=-Q@xstar.ravel()
    assert np.max(B@xstar.ravel()/capacity)<1
    mps(dest/'allocation.qps','ALLOCATION',np.vstack([E,B]),np.r_[np.ones(tasks),capacity],['E']*tasks+['L']*nodes,c,np.ones(tasks*nodes),Q)
    dump(dest/'allocation.json',{'case_id':'allocation-12x4-v1','seed':SEED,'source':'synthetic divisible workload; work/capacity in normalized work units',
        'tasks':tasks,'nodes':nodes,'work':work.tolist(),'capacity':capacity.tolist(),
        'Q':Q.tolist(),'c':c.tolist(),'reference_x':xstar.tolist(),
        'reference_objective':float(-.5*xstar.ravel()@Q@xstar.ravel()),
        'reference_method':'Q positive definite (Q >= 0.2 I), c=-Q x*, feasible interior x*; exact convex optimum certificate'})

    n=24; edges=[]; L=np.zeros((n,n))
    for step,w in [(1,4.),(2,1.)]:
        for i in range(n):
            j=(i+step)%n; edges.append([i,j,w]); L[i,i]+=w; L[j,j]+=w; L[i,j]-=w; L[j,i]-=w
    eig=np.linalg.eigvalsh(L); lam=float(eig[1]); theta=np.arange(n)*2*np.pi/n
    V=np.column_stack([np.cos(theta),np.sin(theta)])
    assert abs(float(np.sum((L/4)*(V@V.T)))-n*lam/4)<1e-10
    S=L/4-lam/4*np.eye(n)+lam/(4*n)*np.ones((n,n))
    assert np.linalg.eigvalsh(S).min()>-1e-10
    # CARDAL SDPA parser negates matrix 0; constraints retain their sign.
    lines=[str(n+1),'1',str(n),' '.join(['1']*n+['0'])]
    for i in range(n):
        for j in range(i+1):
            if L[i,j]!=0:lines.append(f'0 1 {i+1} {j+1} {-L[i,j]/4:.17g}')
    for i in range(n):lines.append(f'{i+1} 1 {i+1} {i+1} 1')
    for i in range(n):
        for j in range(i+1):lines.append(f'{n+1} 1 {i+1} {j+1} {1/n:.17g}')
    (dest/'partition.dat-s').write_text('\n'.join(lines)+'\n')
    dump(dest/'partition.json',{'case_id':'partition-ring24-v1','seed':SEED,
        'source':'synthetic undirected communication ring, nearest-neighbor weight 4 and next-nearest 1; weights are relative communication volume, not measured latency',
        'n':n,'edges':edges,'L':L.tolist(),'reference_objective':n*lam/4,
        'lambda2':lam,'reference_factor':V.tolist(),
        'reference_method':'circulant spectral certificate: C-lambda2/4 I+lambda2/(4n) J >= 0; feasible Fourier factor reaches n*lambda2/4',
        'rounding_seed':SEED,'rounding_trials':128})
    paths=sorted(p for p in dest.iterdir() if p.is_file() and p.name!='SHA256SUMS')
    (dest/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in paths))
    print('Generated',len(paths),'files in',dest)

if __name__=='__main__':main()
