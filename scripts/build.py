#!/usr/bin/env python3
"""Build/install the retained application engines without old binary fallbacks."""
import argparse, datetime, hashlib, json, os, platform, sys
from pathlib import Path
import shutil, subprocess

ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def source_sha():
    if (ROOT/'.git').exists():
        names=subprocess.check_output(['git','-C',str(ROOT),'ls-files','-z','--','engines','cluster_opt','scripts','configs']).decode().split('\0')
    else:
        released=json.loads((ROOT/'SOURCE_RELEASE.json').read_text())
        for name,h in released['files'].items():
            if not (ROOT/name).is_file() or sha(ROOT/name)!=h:raise RuntimeError('Extracted source changed: '+name)
        names=[n for n in released['files'] if n.split('/')[0] in ['engines','cluster_opt','scripts','configs']]
    files={n:sha(ROOT/n) for n in names if n and (ROOT/n).is_file()}
    return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest(),files

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--platform',required=True,choices=['h100','muxi'])
    p.add_argument('--jobs',type=int,default=4)
    p.add_argument('--only',choices=['all','bandwidth','scheduling','partition'],default='all')
    a=p.parse_args();env=os.environ.copy()
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    logs=ROOT/'artifacts'/('build-'+a.platform+'-'+stamp);logs.mkdir(parents=True)
    build=ROOT/'build'/a.platform;prefix=ROOT/'install'/a.platform
    cmake=env.get('CMAKE','cmake');arch='90'
    if a.platform=='h100':
        cuda=env.get('CUDA_HOME','/usr/local/cuda')
        env.update(CUDA_HOME=cuda,CUDACXX=cuda+'/bin/nvcc')
    else:
        bridge=env.get('CUCC_PATH')
        if not bridge or not Path(bridge,'bin/cucc').is_file(): raise RuntimeError('Set CUCC_PATH to the real MetaX SDK; no emulated toolchain')
        env.update(CUDA_HOME=bridge,CUDA_PATH=bridge,CUDACXX=bridge+'/bin/cucc',CUCC_CMAKE_ENTRY='2')
        arch=env.get('CLUSTER_MUXI_ARCH','80')
    commands=[]
    def run(cmd):
        cmd=list(map(str,cmd));commands.append(cmd)
        (logs/'commands.json').write_text(json.dumps(commands,indent=2)+'\n')
        print(' '.join(cmd),flush=True)
        with (logs/'build.log').open('a') as f:
            f.write('\n'+json.dumps(cmd)+'\n');f.flush()
            subprocess.run(cmd,env=env,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,check=True)
    common=['-DCMAKE_BUILD_TYPE=Release','-DCMAKE_POLICY_VERSION_MINIMUM=3.5','-DCMAKE_INSTALL_PREFIX='+str(prefix),'-DCMAKE_INSTALL_LIBDIR=lib','-DCMAKE_INSTALL_RPATH=$ORIGIN/../lib;$ORIGIN']
    if a.only in ['all','bandwidth']:
        run([cmake,'-S',ROOT/'engines/bandwidth/ThirdParty/HiGHS','-B',build/'highs',*common,'-DBUILD_SHARED_LIBS=ON','-DFAST_BUILD=ON'])
        run([cmake,'--build',build/'highs','-j',a.jobs]);run([cmake,'--install',build/'highs'])
        env['HIGHS_HOME']=str(prefix)
        run([cmake,'-S',ROOT/'engines/bandwidth','-B',build/'bandwidth',*common,'-DCMAKE_CUDA_ARCHITECTURES='+arch,'-DBUILD_CUDA=ON','-DBUILD_PYTHON=OFF','-DBUILD_APPS=OFF','-DBUILD_TESTING=OFF'])
        run([cmake,'--build',build/'bandwidth','--target','plc','wrapper_lp','-j',a.jobs]);run([cmake,'--install',build/'bandwidth'])
    if a.only in ['all','scheduling']:
        run([cmake,'-S',ROOT/'engines/scheduling','-B',build/'scheduling',*common,'-DCMAKE_CUDA_ARCHITECTURES='+arch,'-DPDHCG_COMPILE_PREFOS=OFF','-DPDHCG_COMPILE_DISTRIBUTED=OFF','-DPDHCG_BUILD_PYTHON=OFF','-DPDHCG_BUILD_SHARED_LIB=OFF','-DPDHCG_BUILD_TESTS=OFF'])
        run([cmake,'--build',build/'scheduling','--target','PDHCG_cli','-j',a.jobs]);run([cmake,'--install',build/'scheduling'])
    if a.only in ['all','partition']:
        run([cmake,'-S',ROOT/'engines/partition','-B',build/'partition',*common,'-DCMAKE_CUDA_ARCHITECTURES='+arch,'-DENABLE_MPI=OFF','-DENABLE_MATIO=OFF','-DCARDAL_BUILD_QUBO=OFF'])
        run([cmake,'--build',build/'partition','--target','cardal','-j',a.jobs]);run([cmake,'--install',build/'partition'])
    if a.platform=='h100':
        (prefix/'lib').mkdir(parents=True,exist_ok=True)
        run(['g++','-shared','-fPIC',ROOT/'scripts/device_identity.cpp','-I'+cuda+'/include','-L'+cuda+'/lib64','-Wl,-rpath,'+cuda+'/lib64','-lcudart','-o',prefix/'lib/cluster_device_identity.so'])
    digest,files=source_sha()
    commit=(subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip() if (ROOT/'.git').exists() else json.loads((ROOT/'SOURCE_RELEASE.json').read_text())['commit'])
    manifest={'platform':a.platform,'commit':commit,
      'source_sha256':digest,'source_files':files,'binary_sha256':{n:sha(prefix/'bin'/('cluster-'+n)) for n in ['bandwidth','scheduling','partition'] if (prefix/'bin'/('cluster-'+n)).is_file()},
      'build_type':'Release','architecture':arch,'cuda_compiler':env['CUDACXX'],'commands':commands,
      'environment':{'python':sys.version,'system':platform.platform(),
        'cmake':subprocess.check_output([cmake,'--version'],text=True).splitlines()[0],
        'gcc':subprocess.check_output(['gcc','--version'],text=True).splitlines()[0],
        'cuda':subprocess.check_output([env['CUDACXX'],'--version'],text=True)}}
    (prefix/'build_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (logs/'success.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('Installed:',prefix)
if __name__=='__main__':main()
