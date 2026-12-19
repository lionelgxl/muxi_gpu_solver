#!/usr/bin/env python3
"""Package tracked application sources/docs, excluding internal runtime history."""
import hashlib, io, json, subprocess, tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
    out=ROOT/'releases';out.mkdir(exist_ok=True)
    commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
    names=subprocess.check_output(['git','-C',str(ROOT),'ls-files','-z']).decode().split('\0')
    files=[n for n in names if n and not n.startswith(('archives/','releases/')) and 'validation' not in Path(n).parts and (ROOT/n).is_file() and not (ROOT/n).is_symlink()]
    target=out/'cluster-resource-communication-opt-h100-20261219.tar.gz'
    with tarfile.open(target,'w:gz') as archive:
        for n in files:archive.add(ROOT/n,arcname='cluster-resource-communication-opt/'+n,recursive=False)
        metadata=json.dumps({'commit':commit,'files':{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in files}},indent=2).encode()+b'\n'
        info=tarfile.TarInfo('cluster-resource-communication-opt/SOURCE_RELEASE.json');info.size=len(metadata);info.mode=0o644
        archive.addfile(info,io.BytesIO(metadata))
    h=hashlib.sha256(target.read_bytes()).hexdigest()
    (out/'RELEASE_SHA256SUMS').write_text(h+'  '+target.name+'\n')
    print(json.dumps({'path':str(target),'files':len(files),'sha256':h,'commit':commit},indent=2))
if __name__=='__main__':main()
