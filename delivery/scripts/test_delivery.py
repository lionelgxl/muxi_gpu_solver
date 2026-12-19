#!/usr/bin/env python3
"""Check serialized models and reject corrupted real solver output."""
import contextlib, io, json, shutil, tempfile, unittest
from pathlib import Path
import numpy as np
from verify import verify
from run import trace_summary
import generate_cases

DEL=Path(__file__).resolve().parents[1]

def parse_mps(path):
    section=''; rows=[]; senses=[]; columns={};rhs={};q={};bounds={}
    for line in path.read_text().splitlines():
        tokens=line.split()
        if not tokens:continue
        if line[0]!=' ':section=tokens[0];continue
        if section=='ROWS' and tokens[0]!='N':senses.append(tokens[0]);rows.append(tokens[1])
        elif section=='COLUMNS':
            x=tokens[0];columns.setdefault(x,{})
            for i in range(1,len(tokens),2):columns[x][tokens[i]]=float(tokens[i+1])
        elif section=='RHS':
            for i in range(1,len(tokens),2):rhs[tokens[i]]=float(tokens[i+1])
        elif section=='BOUNDS':bounds.setdefault(tokens[2],{})[tokens[0]]=float(tokens[3])
        elif section=='QUADOBJ':q[(tokens[0],tokens[1])]=float(tokens[2])
    names=list(columns); A=np.array([[columns[x].get(r,0) for x in names] for r in rows]); c=np.array([columns[x].get('COST',0) for x in names]);Q=np.zeros((len(names),len(names)))
    for (x,y),value in q.items():i=names.index(x);j=names.index(y);Q[i,j]=value;Q[j,i]=value
    return A,np.array([rhs.get(r,0) for r in rows]),c,Q,senses,bounds

def passing(app):
    found=[]
    for p in (DEL/'evidence/runs').glob(f'h100-{app}-*/verification.json'):
        d=json.loads(p.read_text())
        if d.get('pass') and (p.parent/'device_identity.json').exists():found.append((d['timestamp_utc'],p.parent))
    if not found:raise unittest.SkipTest('Requires internally archived raw GPU output or a new local GPU run: '+app)
    return max(found)[1]

class DeliveryTests(unittest.TestCase):
    def test_serialized_lp_model(self):
        d=json.loads((DEL/'cases/network.json').read_text());A,b,c,Q,s,bd=parse_mps(DEL/'cases/network.mps')
        np.testing.assert_allclose(A,d['A']);np.testing.assert_allclose(c,d['c']);self.assertTrue(np.all(b==0));self.assertEqual(s,['E']*24)
        self.assertEqual([bd['X'+str(i)]['UP'] for i in range(120)],[e[2] for e in d['edges']])
    def test_serialized_qp_model_and_certificate(self):
        d=json.loads((DEL/'cases/allocation.json').read_text());A,b,c,Q,s,bd=parse_mps(DEL/'cases/allocation.qps')
        np.testing.assert_allclose(c,d['c']);np.testing.assert_allclose(Q,d['Q']);self.assertGreaterEqual(np.linalg.eigvalsh(Q).min(),.2-1e-12)
        x=np.array(d['reference_x']).ravel();np.testing.assert_allclose(Q@x+c,0,atol=1e-14)
        np.testing.assert_allclose(A[:12]@x,1);self.assertTrue(np.all(A[12:]@x<b[12:]));np.testing.assert_allclose(b[12:],d['capacity'])
        self.assertEqual(s,['E']*12+['L']*4)
    def test_serialized_sdp_model_and_certificate(self):
        d=json.loads((DEL/'cases/partition.json').read_text());n=d['n'];lines=(DEL/'cases/partition.dat-s').read_text().splitlines()
        mats=np.zeros((n+2,n,n))
        for line in lines[4:]:
            k,blk,i,j,v=line.split();k=int(k);i=int(i)-1;j=int(j)-1;mats[k,i,j]=float(v);mats[k,j,i]=float(v)
        np.testing.assert_allclose(-mats[0],np.array(d['L'])/4)
        X=np.array(d['reference_factor'])@np.array(d['reference_factor']).T
        np.testing.assert_allclose(np.einsum('kij,ij->k',mats[1:],X),np.r_[np.ones(n),0],atol=1e-13)
        self.assertAlmostEqual(float(np.sum(-mats[0]*X)),d['reference_objective'],places=11)
        S=-mats[0]-d['lambda2']/4*np.eye(n)+d['lambda2']/(4*n)*np.ones((n,n));self.assertGreater(np.linalg.eigvalsh(S).min(),-1e-12)
    def test_generation_is_reproducible(self):
        old=generate_cases.DEL
        try:
            with tempfile.TemporaryDirectory() as tmp:
                generate_cases.DEL=Path(tmp)
                with contextlib.redirect_stdout(io.StringIO()):generate_cases.main()
                for p in (DEL/'cases').iterdir():self.assertEqual(p.read_bytes(),(Path(tmp)/'cases'/p.name).read_bytes(),p.name)
        finally:generate_cases.DEL=old
    def test_real_gpu_outputs_pass(self):
        for app in ['lp','qp','sdp']:
            out=passing(app);self.assertTrue(verify(app,out,out/'input',json.loads((out/'acceptance.json').read_text()))['numerical_pass'])
    def test_corrupt_lp_output_is_rejected(self):
        out=passing('lp')
        with tempfile.TemporaryDirectory() as tmp:
            t=Path(tmp)
            for name in ['solution.json','summary.json']:shutil.copy2(out/name,t/name)
            d=json.loads((t/'solution.json').read_text());d['col_value'][0]=-100.;(t/'solution.json').write_text(json.dumps(d))
            self.assertFalse(verify('lp',t)['numerical_pass'])
            d['col_value'][0]=float('nan');(t/'solution.json').write_text(json.dumps(d))
            self.assertFalse(verify('lp',t)['numerical_pass'])
    def test_nonoptimal_exit_is_rejected(self):
        out=passing('qp')
        with tempfile.TemporaryDirectory() as tmp:
            t=Path(tmp)
            shutil.copy2(out/'allocation_primal_solution.txt',t/'allocation_primal_solution.txt')
            (t/'allocation_summary.txt').write_text((out/'allocation_summary.txt').read_text().replace('OPTIMAL','TIME_LIMIT'))
            self.assertFalse(verify('qp',t)['numerical_pass'])
    def test_sdp_bad_factor_and_wrong_dual_sign_rejected(self):
        out=passing('sdp')
        with tempfile.TemporaryDirectory() as tmp:
            t=Path(tmp)
            for p in out.glob('partition_*.txt'):shutil.copy2(p,t/p.name)
            p=t/'partition_dual_solution.txt';y=np.loadtxt(p);np.savetxt(p,-y)
            self.assertFalse(verify('sdp',t)['numerical_pass'])
            np.savetxt(p,y);p=t/'partition_primal_factor.txt';v=np.loadtxt(p);np.savetxt(p,2*v)
            self.assertFalse(verify('sdp',t)['numerical_pass'])
    def test_raw_trace_process_and_device_mapping(self):
        out=passing('lp');identity=json.loads((out/'device_identity.json').read_text());r=trace_summary(out/'trace.sqlite',identity)
        self.assertGreater(r['kernel_count'],0);self.assertEqual(r['kernel_process_ids'],[identity['pid']]);self.assertEqual(r['devices'][0]['trace_device_id'],identity['logical_device'])
        identity['uuid']='00000000-0000-0000-0000-000000000000'
        with self.assertRaises(RuntimeError):trace_summary(out/'trace.sqlite',identity)

if __name__=='__main__':
    stream=io.StringIO();result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(DeliveryTests))
    text=stream.getvalue();print(text)
    (DEL/'evidence/checker_tests.txt').write_text(text)
    (DEL/'evidence/checker_tests.json').write_text(json.dumps({'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'pass':result.wasSuccessful()},indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
