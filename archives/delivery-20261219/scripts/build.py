#!/usr/bin/env python3
"""Build the retained solver implementations; save all commands and output."""
import argparse, datetime, json, os, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEL = ROOT / 'delivery'

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--platform', choices=['h100', 'muxi'], required=True)
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--only', choices=['lp', 'qp', 'sdp', 'all'], default='all')
    a = p.parse_args()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    logs = DEL / 'evidence' / ('build-' + a.platform + '-' + stamp)
    logs.mkdir(parents=True)
    env = os.environ.copy()
    cfg = json.loads((DEL / 'configs' / (a.platform + '.json')).read_text())
    cmake = os.environ.get('CMAKE', cfg['cmake'])
    arch = []
    if a.platform == 'h100':
        cuda = env.get('CUDA_HOME', cfg['cuda_home'])
        env.update(CUDA_HOME=cuda, CUDACXX=cuda + '/bin/nvcc')
        arch = ['-DCMAKE_CUDA_ARCHITECTURES=' + cfg['cuda_architectures']]
    else:
        maca = env.get('MACA_PATH', cfg['maca_home'])
        bridge = env.get('CUCC_PATH', cfg['bridge_home'])
        env.update(MACA_PATH=maca, CUCC_PATH=bridge, CUDA_PATH=bridge,
                   CUDA_HOME=bridge, CUCC_CMAKE_ENTRY='2',
                   MACA_CLANG_PATH=maca + '/mxgpu_llvm/bin')
        env['PATH'] = ':'.join([bridge+'/tools', bridge+'/bin', maca+'/bin',
                                maca+'/mxgpu_llvm/bin', env.get('PATH','')])
        env['LD_LIBRARY_PATH'] = ':'.join([maca+'/lib', maca+'/mxgpu_llvm/lib',
                                          maca+'/ompi/lib',env.get('LD_LIBRARY_PATH','')])
        env['CUDACXX'] = bridge + '/bin/cucc'
        if not Path(bridge + '/bin/cucc').is_file():
            (logs/'blocked.json').write_text(json.dumps({'status':'BLOCKED',
                'reason':'Missing MetaX cu-bridge compiler', 'required':bridge+'/bin/cucc'},indent=2))
            raise RuntimeError('MetaX cu-bridge unavailable: '+bridge+'/bin/cucc')
    if not shutil.which(cmake, path=env['PATH']):
        raise RuntimeError('CMake entry unavailable: '+cmake)
    buildroot = ROOT / 'build-delivery' / a.platform
    commands = []
    def run(cmd):
        cmd = list(map(str, cmd)); commands.append(cmd)
        (logs/'commands.json').write_text(json.dumps(commands,indent=2))
        print('Building:', ' '.join(cmd), flush=True)
        with (logs/'build.log').open('a') as f:
            f.write('\nCOMMAND '+json.dumps(cmd)+'\n'); f.flush()
            subprocess.run(cmd,env=env,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,check=True)
    common = ['-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5']
    if a.only in ['lp','all']:
        highs = buildroot/'highs-install'
        run([cmake,'-S',ROOT/'cuPDLP-C/ThirdParty/HiGHS','-B',buildroot/'highs',
             *common,'-DBUILD_SHARED_LIBS=ON','-DFAST_BUILD=ON','-DCMAKE_INSTALL_PREFIX='+str(highs)])
        run([cmake,'--build',buildroot/'highs','-j',a.jobs])
        run([cmake,'--install',buildroot/'highs'])
        env['HIGHS_HOME'] = str(highs)
        run([cmake,'-S',ROOT/'cuPDLP-C','-B',buildroot/'lp',*common,*arch,
             '-DBUILD_CUDA=ON','-DBUILD_PYTHON=OFF','-DBUILD_APPS=OFF','-DBUILD_TESTING=OFF'])
        run([cmake,'--build',buildroot/'lp','--target','plc','-j',a.jobs])
    if a.only in ['qp','all']:
        run([cmake,'-S',ROOT/'PDHCG','-B',buildroot/'qp',*common,*arch,
             '-DPDHCG_COMPILE_PREFOS=OFF','-DPDHCG_COMPILE_DISTRIBUTED=OFF',
             '-DPDHCG_BUILD_PYTHON=OFF','-DPDHCG_BUILD_SHARED_LIB=OFF','-DPDHCG_BUILD_TESTS=OFF'])
        run([cmake,'--build',buildroot/'qp','--target','PDHCG_cli','-j',a.jobs])
    if a.only in ['sdp','all']:
        run([cmake,'-S',ROOT/'CARDAL','-B',buildroot/'sdp',*common,*arch,
             '-DENABLE_MPI=OFF','-DENABLE_MATIO=OFF','-DCARDAL_BUILD_QUBO=OFF'])
        run([cmake,'--build',buildroot/'sdp','--target','cardal','-j',a.jobs])
    if a.platform == 'h100':
        run(['g++','-shared','-fPIC',DEL/'scripts/device_identity.cpp',
             '-I'+cuda+'/include','-L'+cuda+'/lib64','-Wl,-rpath,'+cuda+'/lib64',
             '-lcudart','-o',buildroot/'device_identity.so'])
    (logs/'success.json').write_text(json.dumps({'status':'BUILT','platform':a.platform,
                                               'commands':commands},indent=2))
    print('Build evidence:',logs)

if __name__ == '__main__':
    main()
