"""Resolve application engines and retain same-process GPU execution evidence."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time
from cluster_opt.common import AppError, repo_root, write_json

APPLICATIONS = ('bandwidth', 'scheduling', 'partition')

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def locate_solver(name: str) -> Path:
    if os.environ.get('CLUSTER_PLATFORM', 'h100') == 'muxi':
        from cluster_opt.muxi_runtime import locate_solver as locate_muxi
        return locate_muxi(name)
    if name not in APPLICATIONS:
        raise AppError(f'未知应用引擎：{name}')
    root = repo_root()
    platform = os.environ.get('CLUSTER_PLATFORM', 'h100')
    prefix = Path(os.environ.get('CLUSTER_INSTALL_ROOT', root / 'install' / platform)).resolve()
    config_path = root / 'cluster_opt.json'
    config = {}
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text())
        except (ValueError, OSError) as exc:
            raise AppError(f'应用配置无效：{exc}') from exc
        if not isinstance(config, dict): raise AppError('应用配置必须为JSON对象')
    candidate = os.environ.get(name.upper() + '_BIN') or config.get(name) or prefix / 'bin' / ('cluster-' + name)
    candidate = Path(os.path.expanduser(str(candidate)))
    if not candidate.is_absolute(): candidate = root / candidate
    candidate = candidate.resolve()
    if candidate.name != 'cluster-' + name or not candidate.is_file() or not os.access(candidate, os.X_OK):
        raise AppError(f'找不到新构建的应用程序：{candidate}；请执行 scripts/build.py --platform {platform}。不回退到旧路径。')
    manifest_path = candidate.parent.parent / 'build_manifest.json'
    if not manifest_path.is_file(): raise AppError(f'缺少构建来源清单：{manifest_path}')
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('platform') != platform or manifest.get('binary_sha256', {}).get(name) != sha(candidate):
        raise AppError('程序平台或SHA-256与构建清单不一致')
    return candidate

def solver_env() -> dict[str, str]:
    env = os.environ.copy()
    platform = env.get('CLUSTER_PLATFORM', 'h100')
    gpu = env.get('CLUSTER_GPU', '0')
    env['CLUSTER_GPU'] = gpu
    if platform == 'h100' and gpu not in ('0', '3'):
        raise AppError('H100实验仅授权物理GPU0和GPU3')
    env['CUDA_VISIBLE_DEVICES'] = gpu
    if platform == 'muxi': env['MACA_VISIBLE_DEVICES'] = gpu
    prefix = Path(env.get('CLUSTER_INSTALL_ROOT', repo_root() / 'install' / platform)).resolve()
    libs = [str(prefix / 'lib'), str(prefix / 'lib64')]
    if platform == 'muxi':
        sdk = env.get('MACA_PATH') or env.get('HPCC_PATH')
        if not sdk: raise AppError('沐曦运行需要真实MACA_PATH或HPCC_PATH，不能回退到NVIDIA库')
        libs.extend([sdk + '/lib', sdk + '/htgpu_llvm/lib', sdk + '/mxgpu_llvm/lib'])
    env['LD_LIBRARY_PATH'] = ':'.join(libs + [env.get('LD_LIBRARY_PATH', '')])
    env.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')
    return env

def trace_summary(db: Path, identity: dict) -> dict:
    with sqlite3.connect(db) as c:
        rows = c.execute('select deviceId,count(*),sum(end-start) from CUPTI_ACTIVITY_KIND_KERNEL group by deviceId').fetchall()
        devices = c.execute('select id,name,uuid from TARGET_INFO_GPU').fetchall()
        matches = [r for r in devices if r[2].lower() == identity['uuid'].lower()]
        if len(matches) != 1: raise AppError('原始跟踪无法唯一关联进程观察到的设备UUID')
        physical, name, uuid = matches[0]
        pids = [r[0] for r in c.execute('select distinct p.pid from CUPTI_ACTIVITY_KIND_KERNEL k join PROCESSES p on k.globalPid=p.globalPid')]
        if identity['cuda_status'] != 0 or identity['visible_device_count'] != 1 or pids != [identity['pid']]:
            raise AppError('内核记录与求解进程设备身份无法关联')
        if len(rows) != 1 or rows[0][0] != identity['logical_device'] or rows[0][1] <= 0:
            raise AppError('缺少同一求解进程的单卡内核活动')
        top = c.execute('select s.value,count(*) from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on k.shortName=s.id group by s.value order by count(*) desc limit 8').fetchall()
        return {'kernel_count':rows[0][1], 'kernel_process_ids':pids, 'device_name':name,
                'physical_inventory_index':physical, 'uuid':uuid,
                'top_kernels':[{'name':n,'count':k} for n,k in top],
                'method':'Nsight CUPTI raw SQLite + same-process CUDA runtime UUID/PID'}

def run_solver(cmd: list[str], log_path: Path, cwd: Path | None = None) -> tuple[str, dict]:
    if os.environ.get('CLUSTER_PLATFORM', 'h100') == 'muxi':
        from cluster_opt.muxi_runtime import run_solver as run_muxi
        return run_muxi(cmd, log_path, cwd)
    env = solver_env()
    binary = Path(cmd[0]).resolve()
    platform = env.get('CLUSTER_PLATFORM', 'h100')
    prefix = binary.parent.parent
    manifest = json.loads((prefix / 'build_manifest.json').read_text())
    before = sha(binary)
    invoked = list(map(str, cmd))
    identity_path = log_path.parent / 'device_identity.json'
    trace_prefix = log_path.parent / 'trace'
    inventory = None
    if platform == 'h100':
        try:
            raw = subprocess.check_output(['nvidia-smi', '-i', env['CLUSTER_GPU'], '--query-gpu=index,name,uuid,driver_version,memory.free', '--format=csv,noheader,nounits'], text=True, timeout=30).strip()
        except (OSError, subprocess.SubprocessError) as exc:
            raise AppError('无法查询真实H100设备，停止运行') from exc
        fields = [v.strip() for v in raw.split(',')]
        inventory = dict(zip(['index','name','uuid','driver','free_mib'], fields))
        if 'H100' not in inventory['name'] or float(inventory['free_mib']) < 4096:
            raise AppError('目标不是H100或空闲显存不足4GiB')
        env['CUDA_VISIBLE_DEVICES'] = inventory['uuid']
        observer = prefix / 'lib' / 'cluster_device_identity.so'
        nsys = shutil.which('nsys')
        if not observer.is_file() or not nsys: raise AppError('缺少Nsight Systems或同进程设备身份观察库')
        invoked = [nsys,'profile','--trace=cuda','--sample=none','--cpuctxsw=none','--force-overwrite=false','--output',str(trace_prefix),
                   'env','LD_PRELOAD='+str(observer),'DELIVERY_DEVICE_IDENTITY='+str(identity_path), *invoked]
        write_json(log_path.parent / 'device_inventory.json', inventory)
    started = time.time()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open('w') as handle:
        proc = subprocess.run(invoked, stdout=handle, stderr=subprocess.STDOUT, env=env, cwd=cwd)
    text = log_path.read_text(errors='replace')
    meta = {'returncode':proc.returncode, 'command':cmd, 'invoked_command':invoked, 'log':str(log_path),
            'platform':platform,'cuda_visible_devices':env['CUDA_VISIBLE_DEVICES'],
            'physical_gpu_index':env.get('CLUSTER_GPU'), 'binary_sha256':before,
            'binary_unchanged':sha(binary)==before,'build_commit':manifest['commit'],
            'build_source_sha256':manifest['source_sha256'], 'process_wall_seconds':time.time()-started}
    write_json(log_path.parent / 'execution.json', meta)
    if proc.returncode != 0: raise AppError(f'应用引擎退出码{proc.returncode}，见{log_path}', **meta)
    if not meta['binary_unchanged']: raise AppError('求解期间可执行文件变化')
    if platform == 'h100':
        db = trace_prefix.with_suffix('.sqlite')
        with (log_path.parent / 'trace_export.log').open('w') as handle:
            subprocess.run([nsys,'export','--type','sqlite','--output',str(db),str(trace_prefix)+'.nsys-rep'], env=env,stdout=handle,stderr=subprocess.STDOUT,check=True)
        identity = json.loads(identity_path.read_text())
        evidence = trace_summary(db, identity)
        if evidence['uuid'].lower() != inventory['uuid'].removeprefix('GPU-').lower(): raise AppError('实际运行设备与指定物理GPU不一致')
        write_json(log_path.parent / 'gpu_execution.json', evidence)
        meta.update(gpu_kernel_executed=True, device_name=evidence['device_name'], gpu_kernel_count=evidence['kernel_count'])
        write_json(log_path.parent / 'execution.json', meta)
    else:
        meta.update(gpu_kernel_executed=False, gpu_evidence_status='PENDING_VENDOR_TRACE_REVIEW')
    return text, meta

def command_record(meta: dict) -> dict:
    return dict(meta, solver_argv=meta['command'])

def dump_failure(out: Path, summary: dict) -> None:
    write_json(out / 'summary.json', summary)
