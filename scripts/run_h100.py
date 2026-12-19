#!/usr/bin/env python3
"""Run all three canonical examples with isolated output and fresh binaries."""
import argparse, datetime, hashlib, json, os, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--gpu',type=int,choices=[0,3],required=True);p.add_argument('--run-id');a=p.parse_args()
    stamp=a.run_id or datetime.datetime.now().astimezone().strftime('%Y%m%d-%H%M%S-%f')
    if Path(stamp).name!=stamp or stamp in ('.','..'):p.error('run-id must be a directory name')
    run=ROOT/'runs/h100'/stamp;run.mkdir(parents=True,exist_ok=False)
    env=os.environ.copy()
    for name in ['PLC_BIN','PDHCG_BIN','CARDAL_BIN','SOLVER_INSTALL_ROOT','BANDWIDTH_BIN','SCHEDULING_BIN','PARTITION_BIN','CLUSTER_INSTALL_ROOT','LD_PRELOAD','CUDA_VISIBLE_DEVICES']:
        env.pop(name,None)
    if (ROOT/'cluster_opt.json').exists():raise RuntimeError('Clean validation requires no local cluster_opt.json')
    status={}
    for app in ['bandwidth','scheduling','partition']:
        cmd=[sys.executable,'-m','cluster_opt',app,'--platform','h100','--gpu',str(a.gpu),'--input',str(ROOT/'examples'/app),'--out',str(run/app)]
        with (run/(app+'.log')).open('w') as f:
            result=subprocess.run(cmd,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT)
        out=run/app
        hashes={str(p.relative_to(out)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.rglob('*')) if p.is_file()}
        (out/'output_sha256.json').write_text(json.dumps(hashes,indent=2)+'\n')
        status[app]={'exit_code':result.returncode,'out':str(out)}
        (run/'status.json').write_text(json.dumps(status,indent=2)+'\n')
        print(app,result.returncode,out,flush=True)
        if result.returncode:raise SystemExit(result.returncode)
    result=subprocess.run([sys.executable,str(ROOT/'scripts/verify_run.py'),'--run',str(run)],cwd=ROOT,env=env)
    print('RAW_ARCHIVE',run,flush=True);return result.returncode
if __name__=='__main__':raise SystemExit(main())
