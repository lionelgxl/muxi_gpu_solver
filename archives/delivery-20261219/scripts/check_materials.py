#!/usr/bin/env python3
"""Check public material integrity; this does not reverify omitted raw traces."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[2];DEL=ROOT/'delivery'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    count=0
    for line in (DEL/'PUBLIC_MANIFEST.sha256').read_text().splitlines():
        h,name=line.split('  ',1);p=ROOT/name
        if not p.is_file() or sha(p)!=h:raise RuntimeError('Public material missing/changed: '+name)
        count+=1
    for line in (DEL/'cases/SHA256SUMS').read_text().splitlines():
        h,name=line.split('  ',1)
        if sha(DEL/'cases'/name)!=h:raise RuntimeError('Case changed: '+name)
    tested=json.loads((DEL/'evidence/published/tested_component_files.json').read_text())
    for name,h in tested['files'].items():
        if sha(ROOT/name)!=h:raise RuntimeError('Component source changed: '+name)
    for app in ['lp','qp','sdp']:
        d=json.loads((DEL/f'evidence/published/{app}.json').read_text())
        if not (d['application']==app and d['status']=='OPTIMAL' and d['pass']
                and all(d['checks'].values()) and d['gpu_kernel_count']>0
                and d['raw_evidence_audited_before_publication']):
            raise RuntimeError('Published H100 summary inconsistent: '+app)
        for name,h in d['input_sha256'].items():
            if sha(DEL/'cases'/name)!=h:raise RuntimeError('Published result/input mismatch: '+name)
    words=list((DEL/'docs').glob('*.docx'))
    if len(words)!=9:raise RuntimeError('Expected nine editable Word documents')
    for p in words:
        with zipfile.ZipFile(p) as z:
            if z.testzip() or 'word/document.xml' not in z.namelist():raise RuntimeError('Invalid Word file: '+p.name)
    for line in (DEL/'packages/SHA256SUMS').read_text().splitlines():
        h,name=line.split('  ',1)
        if sha(DEL/'packages'/name)!=h:raise RuntimeError('Public archive changed: '+name)
    print(json.dumps({'public_material_integrity_pass':True,'files':count,'word_documents':9,
        'audited_h100_summaries':3,'component_files_checked':len(tested['files']),
        'raw_trace_reverified_by_this_command':False,'same_case_dual_platform_complete':False},ensure_ascii=False,indent=2))
    return 0

if __name__=='__main__':raise SystemExit(main())
