#!/usr/bin/env python3
"""Recheck selected evidence from raw files; never infer platform completion."""
import argparse, hashlib, json, sqlite3
from pathlib import Path
from verify import verify
from run import trace_summary

ROOT=Path(__file__).resolve().parents[2]; DEL=ROOT/'delivery'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def audit_run(out):
    r=json.loads((out/'verification.json').read_text()); errors=[]
    if not r.get('pass'):return {'run':str(out),'pass':False,'errors':['run is not recorded as passing']}
    def require(condition,message):
        if not condition:errors.append(message)
    for name,h in json.loads((out/'output_hashes.json').read_text()).items():
        p=out/name; require(p.is_file() and sha(p)==h,'Output missing or changed: '+name)
    for name,h in json.loads((out/'input_hashes.json').read_text()).items():
        require(sha(out/'input'/name)==h,'Archived input hash: '+name)
        require(sha(DEL/'cases'/name)==h,'Frozen input mismatch: '+name)
    rules=json.loads((out/'acceptance.json').read_text())
    require(rules==json.loads((DEL/'configs/acceptance.json').read_text()),'Acceptance rules differ')
    actual=verify(r['application'],out,out/'input',rules)
    require(actual['numerical_pass'],'Raw solution fails current numerical verification')
    require(actual['application_output']==json.loads((out/'application_output.json').read_text()),'Application output does not reproduce')
    require(r.get('solver_exit_code')==0 and r.get('status')=='OPTIMAL','Exit or termination invalid')
    if r['platform']=='h100':
        identity=json.loads((out/'device_identity.json').read_text())
        gpu=trace_summary(out/'trace.sqlite',identity)
        require(gpu==json.loads((out/'gpu_execution.json').read_text()),'GPU summary differs from raw SQLite trace')
        require(gpu['kernel_count']>0 and len(gpu['devices'])==1,'GPU kernel activity missing or multiple devices')
        require(identity['cuda_status']==0 and identity['visible_device_count']==1,'Runtime device observation invalid')
        require(gpu['kernel_process_ids']==[identity['pid']],'Kernel PID does not match runtime observer')
        require(gpu['devices'][0]['trace_device_id']==identity['logical_device'],'CUDA logical device mismatch')
        require(identity['uuid'].lower()==r['device_uuid'].removeprefix('GPU-').lower(),'GPU UUID mismatch')
        require('H100' in identity['name'],'Target is not H100')
    else:
        # MetaX acceptance remains unavailable until a vendor-specific raw
        # trace parser and physical-device mapping are implemented/validated.
        require(False,'MetaX raw trace parser/device binding has not been validated')
    snapshot=json.loads((out/'source_snapshot.json').read_text())
    require(hashlib.sha256(json.dumps(snapshot['files'],sort_keys=True).encode()).hexdigest()==r['snapshot_id'],'Source snapshot digest mismatch')
    # Source snapshots from before later documentation additions can coexist;
    # numerical solver source must match the delivered current files.
    for name,h in snapshot['files'].items():
        if name.split('/')[0] in ['cuPDLP-C','PDHCG','CARDAL']:
            p=ROOT/name;require(p.is_file() and sha(p)==h,'Delivered solver source differs: '+name)
    return {'run':str(out.relative_to(ROOT)),'pass':not errors,'errors':errors,
            'raw_solution_reverified':actual['numerical_pass']}

def main():
    p=argparse.ArgumentParser();p.add_argument('--run',type=Path);a=p.parse_args()
    if a.run:results=[audit_run(a.run)]
    else:
        selection=json.loads((DEL/'evidence/selected_runs.json').read_text())
        missing=[v for v in selection.values() if v and not (ROOT/v/'verification.json').is_file()]
        if missing:
            raise SystemExit('Raw GPU traces are retained internally. Use check_materials.py for published material integrity; use --run with a new local result or restore the internal archive for raw-evidence audit.')
        results=[audit_run(ROOT/v) for v in selection.values() if v]
    summary={'selected_runs_audited':len(results),'evidence_integrity_pass':bool(results) and all(r['pass'] for r in results),
             'dual_platform_complete':False,'results':results,
             'note':'Missing MetaX hardware and validated vendor trace/device parser; three MetaX rows remain unverified.'}
    if not a.run:(DEL/'evidence/delivery_audit.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(summary,ensure_ascii=False,indent=2));return 0 if summary['evidence_integrity_pass'] else 1

if __name__=='__main__':raise SystemExit(main())
