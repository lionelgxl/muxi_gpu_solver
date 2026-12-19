#!/usr/bin/env python3
"""Application entry point. Each invocation creates a new evidence directory."""
import argparse, datetime, hashlib, json, os, platform, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
from verify import verify, FILES

ROOT=Path(__file__).resolve().parents[2]; DEL=ROOT/'delivery'
EXT={'lp':'.mps','qp':'.qps','sdp':'.dat-s'}
BIN={'lp':'lp/bin/plc','qp':'qp/pdhcg','sdp':'sdp/cardal'}

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def capture(cmd,env=None):
    r=subprocess.run(list(map(str,cmd)),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,env=env)
    return {'command':list(map(str,cmd)),'exit_code':r.returncode,'output':r.stdout}

def source_snapshot():
    repos={}; hashes={}
    release_path=DEL/'evidence/release_source_snapshot.json'
    released=json.loads(release_path.read_text()) if release_path.is_file() else None
    for name in ['cuPDLP-C','PDHCG','CARDAL']:
        repo=ROOT/name
        if (repo/'.git').exists():
            repos[name]={'commit':capture(['git','-C',repo,'rev-parse','HEAD'])['output'].strip(),
                         'remote':capture(['git','-C',repo,'remote','get-url','origin'])['output'].strip(),
                         'status':capture(['git','-C',repo,'status','--short'])['output'],
                         'patch':capture(['git','-C',repo,'diff','--no-ext-diff'])['output']}
            listed=subprocess.check_output(['git','-C',repo,'ls-files','--cached','--others','--exclude-standard','-z']).decode().split('\0')
        elif (ROOT/'.git').exists():
            repos[name]={'commit':capture(['git','-C',ROOT,'rev-parse','HEAD'])['output'].strip(),
                         'remote':capture(['git','-C',ROOT,'remote','get-url','origin'])['output'].strip(),
                         'status':capture(['git','-C',ROOT,'status','--short','--',name])['output'],
                         'patch':capture(['git','-C',ROOT,'diff','--no-ext-diff','--',name])['output'],
                         'source_control':'component inside unified Git repository'}
            paths=subprocess.check_output(['git','-C',ROOT,'ls-files','--cached','--others','--exclude-standard','-z','--',name]).decode().split('\0')
            listed=[p[len(name)+1:] for p in paths if p.startswith(name+'/')]
        elif released:
            repos[name]={**released['repositories'][name],'source_control':'extracted release snapshot; no Git checkout'}
            listed=[p[len(name)+1:] for p in released['files'] if p.startswith(name+'/')]
        else:
            raise RuntimeError('Source version unavailable: neither component Git metadata nor release manifest exists')
        for f in listed:
            p=repo/f
            if f and p.is_file():hashes[str(p.relative_to(ROOT))]=sha(p)
    for folder in ['scripts','configs','cases']:
        for p in sorted((DEL/folder).rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts:hashes[str(p.relative_to(ROOT))]=sha(p)
    digest=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    return {'snapshot_id':digest,'repositories':repos,'files':hashes}

def trace_summary(db, identity):
    with sqlite3.connect(db) as c:
        rows=c.execute('select deviceId,count(*),sum(end-start) from CUPTI_ACTIVITY_KIND_KERNEL group by deviceId').fetchall()
        # CUPTI kernel deviceId is a CUDA-visible ordinal, while this version
        # of TARGET_INFO_GPU lists physical ordinals. Use the same solver
        # process's runtime UUID observation to map them explicitly.
        devices=list(c.execute('select id,name,uuid from TARGET_INFO_GPU'))
        matches=[r for r in devices if r[2].lower()==identity['uuid'].lower()]
        if len(matches)!=1:raise RuntimeError('Runtime GPU UUID is absent/ambiguous in the raw profiler inventory')
        physical,name,uuid=matches[0]
        pids=[r[0] for r in c.execute('select distinct p.pid from CUPTI_ACTIVITY_KIND_KERNEL k join PROCESSES p on k.globalPid=p.globalPid')]
        top=c.execute('select s.value,count(*) from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on k.shortName=s.id group by s.value order by count(*) desc limit 12').fetchall()
        return {'method':'Nsight Systems CUPTI GPU activity trace','kernel_count':sum(r[1] for r in rows),
                'identity_mapping':'runtime UUID observed inside the traced solver process; CUPTI visible ordinal matched to that process',
                'kernel_process_ids':pids,
                'devices':[{'trace_device_id':i,'physical_inventory_id':physical,'kernel_count':n,'summed_kernel_seconds':ns/1e9,'name':name,'uuid':uuid} for i,n,ns in rows],
                'top_kernels':[{'name':name,'count':n} for name,n in top]}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--platform',choices=['h100','muxi'],required=True)
    p.add_argument('--app',choices=['lp','qp','sdp','all'],default='all'); p.add_argument('--gpu',type=int,default=0)
    p.add_argument('--output-root',type=Path,default=DEL/'evidence/runs')
    a=p.parse_args()
    if a.platform=='h100' and a.gpu not in [0,3]:p.error('This delivery authorizes only physical GPU 0 and GPU 3')
    apps=list(FILES) if a.app=='all' else [a.app]; all_ok=True
    for app in apps:
        a.output_root.mkdir(parents=True,exist_ok=True)
        out=Path(tempfile.mkdtemp(prefix=f'{a.platform}-{app}-gpu{a.gpu}-',dir=a.output_root)).resolve()
        report={'application':app,'platform':a.platform,'gpu_index':a.gpu,'pass':False,'state':'STARTED',
                'run_directory':str(out),'run_relative_path':str(out.relative_to(ROOT)) if out.is_relative_to(ROOT) else str(out),
                'timestamp_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                'timestamp_shanghai':datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()}
        dump(out/'verification.json',report)
        try:
            env=os.environ.copy(); env.update(CUDA_VISIBLE_DEVICES=str(a.gpu),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
            if a.platform=='muxi':
                env['MACA_VISIBLE_DEVICES']=str(a.gpu)
                maca=env.get('MACA_PATH','/opt/maca'); bridge=env.get('CUCC_PATH',maca+'/tools/cu-bridge')
                env['LD_LIBRARY_PATH']=':'.join([maca+'/lib',maca+'/mxgpu_llvm/lib',bridge+'/lib64',env.get('LD_LIBRARY_PATH','')])
                smi=shutil.which('mx-smi')
                if not smi:raise RuntimeError('MetaX hardware/toolchain unavailable: mx-smi missing; no CPU/NVIDIA fallback permitted')
                inventory=capture([smi]); dump(out/'device_inventory.json',inventory)
                if inventory['exit_code']!=0:raise RuntimeError('mx-smi failed')
            else:
                inventory=capture(['nvidia-smi','-i',str(a.gpu),'--query-gpu=index,name,uuid,driver_version,pci.bus_id,memory.total','--format=csv,noheader,nounits'])
                dump(out/'device_inventory.json',inventory)
                if inventory['exit_code']!=0:raise RuntimeError('NVIDIA driver/device not accessible')
                fields=[x.strip() for x in inventory['output'].strip().split(',')]
                if len(fields)!=6 or 'H100' not in fields[1]:raise RuntimeError('Requested reference device is not H100')
                report['device_name']=fields[1];report['device_uuid']=fields[2]
                # A UUID is stable across CUDA ordinal reordering.
                env['CUDA_VISIBLE_DEVICES']=fields[2]
            snapshot=source_snapshot(); dump(out/'source_snapshot.json',snapshot); report['snapshot_id']=snapshot['snapshot_id']
            dump(out/'environment.json',{'host':platform.node(),'system':platform.platform(),'python':sys.version,
                'packages':capture([sys.executable,'-m','pip','freeze']),
                'cuda':capture([env.get('CUDA_HOME','/usr/local/cuda')+'/bin/nvcc','--version']) if a.platform=='h100' else capture([shutil.which('mxcc') or '/opt/maca/bin/mxcc','--version']),
                'gpu_visibility':{k:env.get(k) for k in ['CUDA_VISIBLE_DEVICES','MACA_VISIBLE_DEVICES']}})
            cases=out/'input'; cases.mkdir()
            base=FILES[app]
            for name in [base+EXT[app],base+'.json']:
                shutil.copy2(DEL/'cases'/name,cases/name)
            shutil.copy2(DEL/'configs/acceptance.json',out/'acceptance.json')
            rules=json.loads((out/'acceptance.json').read_text())
            hashes={p.name:sha(p) for p in cases.iterdir()}; dump(out/'input_hashes.json',hashes)
            binary=ROOT/'build-delivery'/a.platform/BIN[app]
            report['binary_sha256']=sha(binary); dump(out/'binary_dependencies.json',capture(['ldd',binary]))
            if app=='lp':cmd=[binary,'-fname',cases/'network.mps','-ifPre','0','-savesol','1','-out',out/'summary.json','-outSol',out/'solution.json',
                              '-dPrimalTol','1e-8','-dDualTol','1e-8','-dGapTol','1e-8','-nIterLim','200000','-dTimeLim','120']
            elif app=='qp':cmd=[binary,cases/'allocation.qps',out,'--eps_opt','1e-8','--eps_feas','1e-8','--time_limit','120','--iter_limit','200000','--eval_freq','20']
            else:cmd=[binary,'-f',cases/'partition.dat-s','-O',out,'-e','1e-8','-T','180','-v','2','--no-scaling']
            cmd=list(map(str,cmd)); dump(out/'solver_command.json',cmd)
            if a.platform=='h100':
                nsys=shutil.which('nsys') or '/usr/local/cuda/bin/nsys'
                observer=ROOT/'build-delivery/h100/device_identity.so'
                report['identity_observer_sha256']=sha(observer)
                launched=[nsys,'profile','--trace=cuda','--sample=none','--cpuctxsw=none','-o',str(out/'trace'),
                          'env','LD_PRELOAD='+str(observer),'DELIVERY_DEVICE_IDENTITY='+str(out/'device_identity.json'),*cmd]
            else:
                wrapper=env.get('METAX_PROFILE_WRAPPER')
                if wrapper:
                    launched=[wrapper,str(out),*cmd]
                else:
                    tracer=shutil.which('mcTracer')
                    if not tracer:raise RuntimeError('MetaX mcTracer is unavailable; install the matching vendor tracing tool before running')
                    launched=[tracer,'--odname',str(out/'metax_trace'),'--name','solver',*cmd]
            dump(out/'launch_command.json',launched); started=time.time(); tic=time.perf_counter()
            with (out/'solver.log').open('w') as f:
                proc=subprocess.run(launched,env=env,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,timeout=300)
            report['process_wall_seconds']=time.perf_counter()-tic; report['solver_exit_code']=proc.returncode
            if a.platform=='h100':
                exported=capture([nsys,'export','--type','sqlite','--output',out/'trace.sqlite',out/'trace.nsys-rep'],env)
                dump(out/'trace_export.json',exported)
                if exported['exit_code']!=0:raise RuntimeError('GPU trace export failed')
                identity=json.loads((out/'device_identity.json').read_text())
                gpu=trace_summary(out/'trace.sqlite',identity); dump(out/'gpu_execution.json',gpu)
                uuid=report['device_uuid'].removeprefix('GPU-').lower()
                actual=bool(gpu['kernel_count']>0 and len(gpu['devices'])==1
                    and identity['cuda_status']==0 and identity['visible_device_count']==1
                    and gpu['kernel_process_ids']==[identity['pid']]
                    and gpu['devices'][0]['trace_device_id']==identity['logical_device']
                    and gpu['devices'][0]['uuid'].lower()==uuid and 'H100' in identity['name'])
            else:
                # Vendor trace schemas and runtime/physical device bindings
                # cannot be validated on the present NVIDIA-only machine.
                # Collect the genuine raw trace and numerical results now;
                # never accept a wrapper's self-declared success as proof.
                traces=[str(p.relative_to(out)) for p in sorted((out/'metax_trace').glob('*.json')) if p.stat().st_mtime>=started-1]
                dump(out/'metax_trace_collection.json',{'raw_traces':traces,'wrapper':env.get('METAX_PROFILE_WRAPPER'),
                    'device_binding_validated':False,'state':'PENDING_TARGET_TRACE_SCHEMA_AND_DEVICE_BINDING_REVIEW'})
                actual=False
            checks={'solver_exit_zero':proc.returncode==0,'actual_gpu_execution':actual,
                    'input_hashes_match':all(sha(cases/n)==h and sha(DEL/'cases'/n)==h for n,h in hashes.items()),
                    'binary_unchanged':sha(binary)==report['binary_sha256']}
            result=verify(app,out,cases,rules); report.update(result)
            checks.update(result['checks']); report['checks']=checks
            # Fresh unique directory plus mtimes prevents reuse of old solutions.
            pattern={'lp':'solution.json','qp':'allocation_primal_solution.txt','sdp':'partition_primal_factor.txt'}[app]
            checks['fresh_solution']=(out/pattern).stat().st_mtime>=started-1
            report['pass']=all(checks.values()); report['state']='PASS' if report['pass'] else 'FAIL'
            if a.platform=='muxi' and report['numerical_pass'] and proc.returncode==0:
                report['state']='PENDING_EVIDENCE_REVIEW'
            dump(out/'application_output.json',report['application_output'])
            dump(out/'numerical_verification.json',result)
            dump(out/'output_hashes.json',{str(p.relative_to(out)):sha(p) for p in sorted(out.rglob('*'))
                if p.is_file() and p.name not in ['verification.json','output_hashes.json']})
        except Exception as e:
            report['state']='BLOCKED' if a.platform=='muxi' else 'ERROR'; report['error']=f'{type(e).__name__}: {e}'
        dump(out/'verification.json',report)
        print(json.dumps({'app':app,'state':report['state'],'pass':report['pass'],'run':str(out),'error':report.get('error')},ensure_ascii=False),flush=True)
        all_ok=all_ok and report['pass']
    return 0 if all_ok else 1

if __name__=='__main__':raise SystemExit(main())
