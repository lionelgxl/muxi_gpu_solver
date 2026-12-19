#!/usr/bin/env python3
"""Package curated public materials; raw runtime evidence stays internal."""
import hashlib, json, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; DEL=ROOT/'delivery'

def public_files():
    files=[]
    for folder in ['docs','cases','configs','scripts','evidence/published']:
        files.extend(p for p in (DEL/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    for name in ['README.md','requirements.lock','GPU自动排队运行说明.md','交付范围与双平台对齐说明.md','evidence/experiment_summary.csv','evidence/experiment_summary.json','evidence/selected_runs.json','evidence/publication_status.json']:
        p=DEL/name
        if p.is_file():files.append(p)
    return sorted(set(files))

def main():
    files=public_files()
    manifest={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (DEL/'PUBLIC_MANIFEST.sha256').write_text(''.join(h+'  '+name+'\n' for name,h in manifest.items()))
    out=DEL/'packages';out.mkdir(exist_ok=True)
    target=out/'项目交付材料_20261219.zip'
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in files:z.write(p,str(p.relative_to(ROOT)))
        z.write(DEL/'PUBLIC_MANIFEST.sha256','PUBLIC_MANIFEST.sha256')
    with zipfile.ZipFile(target) as z:
        if z.testzip():raise RuntimeError('Corrupt material archive')
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    (out/'SHA256SUMS').write_text(digest+'  '+target.name+'\n')
    status={'file':target.name,'bytes':target.stat().st_size,'sha256':digest,'files':len(files),'branch':'delivery/h100-materials-20261219','h100_passed':3,'same_case_dual_platform_complete':False,'raw_runtime_evidence_bundled':False}
    (out/'package_manifest.json').write_text(json.dumps(status,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(status,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
