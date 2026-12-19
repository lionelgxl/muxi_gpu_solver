#!/usr/bin/env python3
"""Record raw output hashes after direct CLI runs; never replace changed history."""
import argparse, hashlib, json
from pathlib import Path
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);a=p.parse_args()
    pending=[]
    for app in ['bandwidth','scheduling','partition']:
        out=a.run/app
        if not (out/'summary.json').is_file():raise RuntimeError('Missing application result: '+str(out))
        hashes={str(p.relative_to(out)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.rglob('*')) if p.is_file() and p.name!='output_sha256.json'}
        target=out/'output_sha256.json'
        if target.exists():
            if json.loads(target.read_text())!=hashes:raise RuntimeError('Archived output changed; refusing to replace hashes: '+app)
        else:pending.append((target,hashes))
    for target,hashes in pending:target.write_text(json.dumps(hashes,indent=2)+'\n')
    print('Raw output hashes recorded/verified for three applications')
if __name__=='__main__':main()
