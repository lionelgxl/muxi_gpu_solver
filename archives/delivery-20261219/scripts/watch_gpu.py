#!/usr/bin/env python3
"""Wait for an authorized idle H100 and use it for real application runs.

No artificial memory reservation or busy-loop kernel is used. Locks coordinate
other copies of this launcher; they cannot reserve against unrelated users.
"""
import argparse
import csv
import datetime as dt
import fcntl
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'delivery/evidence/gpu_queue'
APPS = ('lp', 'qp', 'sdp')


def now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat()


def write_json(path, value):
    temp = path.with_name(path.name + '.tmp-' + str(os.getpid()))
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    os.replace(temp, path)


def read_json(path):
    return json.loads(path.read_text())


def process_token(pid):
    try:
        # starttime (field 22), with process names allowed to contain spaces.
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        if fields[0] == 'Z':
            return None
        return fields[19]
    except (FileNotFoundError, PermissionError, IndexError):
        return None


def query_gpus():
    cmd = ['nvidia-smi', '--query-gpu=index,name,uuid,memory.total,memory.used,utilization.gpu',
           '--format=csv,noheader,nounits']
    result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=15)
    gpus = {}
    for row in csv.reader(io.StringIO(result.stdout)):
        if len(row) != 6:
            raise RuntimeError('Unexpected nvidia-smi device schema')
        index, name, uuid, total, used, util = [x.strip() for x in row]
        gpus[int(index)] = dict(index=int(index), name=name, uuid=uuid,
                                total_mib=int(total), used_mib=int(used), utilization=int(util),
                                compute_pids=[])
    result = subprocess.run(['nvidia-smi', '--query-compute-apps=gpu_uuid,pid',
                             '--format=csv,noheader,nounits'], check=True,
                            capture_output=True, text=True, timeout=15)
    by_uuid = {g['uuid']: g for g in gpus.values()}
    for row in csv.reader(io.StringIO(result.stdout)):
        if not row:
            continue
        if len(row) != 2:
            raise RuntimeError('Unexpected nvidia-smi compute-process schema')
        uuid, pid = [x.strip() for x in row]
        if uuid in by_uuid:
            by_uuid[uuid]['compute_pids'].append(int(pid))
    return gpus


def idle(gpu, args):
    return bool('H100' in gpu['name'] and not gpu['compute_pids']
                and gpu['used_mib'] <= args.max_used_mib
                and gpu['total_mib'] - gpu['used_mib'] >= args.min_free_mib
                and gpu['utilization'] <= args.max_utilization)


def take_lock(path):
    handle = path.open('a+')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def run_command(args, app, output):
    return [sys.executable, str(ROOT / 'delivery/scripts/run.py'), '--platform', 'h100',
            '--app', app, '--gpu', str(args._gpu), '--output-root', str(output)]


def collect_result(output, app):
    reports = list(output.glob('*/verification.json'))
    if len(reports) != 1:
        return False, None, 'Expected exactly one fresh application result'
    report = read_json(reports[0])
    success = (report.get('pass') is True and report.get('application') == app
               and report.get('platform') == 'h100'
               and report.get('checks', {}).get('actual_gpu_execution') is True)
    return success, str(reports[0]), report.get('error')


def worker(args):
    args.state_dir.mkdir(parents=True, exist_ok=True)
    guard = take_lock(args.state_dir / 'watcher.lock')
    if guard is None:
        raise RuntimeError('A watcher already owns this queue; use --status')
    state_path = args.state_dir / 'state.json'
    jobs = {app: {'state': 'PENDING', 'attempts': 0, 'runs': []} for app in args.apps}
    if state_path.exists():
        old = read_json(state_path)
        if old.get('config') != config(args):
            raise RuntimeError('Queue config changed; use a different --state-dir')
        jobs = old['jobs']
        for job in jobs.values():
            # A prior process may have completed immediately before its
            # supervisor stopped. Recover from real reports before retrying.
            if job['state'] == 'RUNNING':
                run = job['runs'][-1]
                pid = run.get('child_pid')
                if pid and process_token(pid) == run.get('child_token'):
                    raise RuntimeError('Prior experiment is still alive; refusing a duplicate launch')
                ok, report, error = collect_result(Path(run['output']), run['application'])
                run.update(pass_=ok, report=report, error=error, recovered=True)
                job['state'] = 'PASS' if ok else 'PENDING'
    state = {'state': 'WAITING', 'pid': os.getpid(), 'process_token': process_token(os.getpid()),
             'started_at': now(), 'updated_at': now(), 'config': config(args), 'jobs': jobs,
             'note': 'This queue runs H100 experiments only; MetaX results remain unverified.'}
    child = None
    stopped = False

    def log(event, **fields):
        print(json.dumps({'time': now(), 'event': event, **fields}, ensure_ascii=False), flush=True)

    def save():
        state['updated_at'] = now()
        write_json(state_path, state)

    def stop_handler(signum, _):
        nonlocal stopped
        stopped = True
        log('stop_requested', signal=signum)
        if child and child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)
    stable = {index: 0 for index in args.gpus}
    save()
    log('watcher_started', pid=os.getpid(), config=config(args))
    try:
        while not stopped:
            pending = [app for app in args.apps if jobs[app]['state'] != 'PASS'
                       and jobs[app]['attempts'] < args.max_attempts]
            if not pending:
                state['state'] = 'DONE' if all(j['state'] == 'PASS' for j in jobs.values()) else 'FAILED'
                save()
                log('queue_finished', state=state['state'])
                return 0 if state['state'] == 'DONE' else 1
            try:
                devices = query_gpus()
                state['devices'] = {str(i): devices.get(i) for i in args.gpus}
                state.pop('poll_error', None)
            except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
                stable = {i: 0 for i in args.gpus}
                state.update(state='WAITING', poll_error=str(error))
                save()
                log('gpu_query_failed', error=str(error))
                time.sleep(args.poll_seconds)
                continue
            chosen = None
            lease = None
            for index in args.gpus:
                gpu = devices.get(index)
                stable[index] = stable[index] + 1 if gpu and idle(gpu, args) else 0
                if stable[index] < args.stable_samples:
                    continue
                BASE.mkdir(parents=True, exist_ok=True)
                lease = take_lock(BASE / ('gpu-' + gpu['uuid'] + '.lock'))
                if lease is None:
                    continue
                # Recheck after obtaining our cooperative lease, as another
                # user can start work between samples.
                try:
                    current = query_gpus().get(index)
                except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
                    log('gpu_recheck_failed', error=str(error))
                    current = None
                if current and current['uuid'] == gpu['uuid'] and idle(current, args):
                    chosen = current
                    break
                lease.close()
                lease = None
                stable[index] = 0
            state['stable_samples'] = {str(i): n for i, n in stable.items()}
            if chosen is None:
                state['state'] = 'WAITING'
                save()
                time.sleep(args.poll_seconds)
                continue
            try:
                args._gpu = chosen['index']
                state.update(state='RUNNING', active_gpu=chosen)
                save()
                log('gpu_selected', gpu=chosen)
                for app in pending:
                    if stopped:
                        break
                    # Do not continue if an unrelated workload has arrived.
                    try:
                        current = query_gpus().get(args._gpu)
                    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
                        log('gpu_recheck_failed', error=str(error))
                        current = None
                    if not current or current['uuid'] != chosen['uuid'] or not idle(current, args):
                        log('gpu_became_busy_before_launch', gpu=args._gpu)
                        break
                    job = jobs[app]
                    job['attempts'] += 1
                    output = args.state_dir / 'runs' / f'{app}-attempt-{job["attempts"]}'
                    output.mkdir(parents=True, exist_ok=False)
                    command = run_command(args, app, output)
                    attempt = {'application': app, 'gpu_index': args._gpu, 'gpu_uuid': chosen['uuid'],
                               'command': command, 'output': str(output), 'started_at': now()}
                    job['runs'].append(attempt)
                    job['state'] = 'RUNNING'
                    state['active_application'] = app
                    # Persist before starting the process, then persist its
                    # real PID/start token immediately after Popen.
                    save()
                    log('experiment_starting', application=app, command=command)
                    with (output / 'launcher.log').open('a') as f:
                        child = subprocess.Popen(command, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT,
                                                 start_new_session=True)
                        attempt.update(child_pid=child.pid, child_token=process_token(child.pid))
                        save()
                        while child.poll() is None:
                            if stopped:
                                try:
                                    child.wait(timeout=10)
                                except subprocess.TimeoutExpired:
                                    os.killpg(child.pid, signal.SIGKILL)
                            else:
                                time.sleep(1)
                        rc = child.returncode
                    ok, report, error = collect_result(output, app)
                    attempt.update(exit_code=rc, finished_at=now(), pass_=ok and rc == 0,
                                   report=report, error=error)
                    job['state'] = 'PASS' if ok and rc == 0 else 'PENDING'
                    child = None
                    save()
                    log('experiment_finished', application=app, state=job['state'], report=report)
            finally:
                if lease:
                    lease.close()
                state.pop('active_gpu', None)
                state.pop('active_application', None)
                stable = {i: 0 for i in args.gpus}
            if any(j['state'] != 'PASS' for j in jobs.values()) and not stopped:
                state['state'] = 'WAITING'
                save()
                time.sleep(args.retry_seconds)
        state['state'] = 'STOPPED'
        save()
        return 0
    except Exception as error:
        state.update(state='ERROR', error=f'{type(error).__name__}: {error}')
        save()
        log('watcher_error', error=state['error'])
        raise
    finally:
        guard.close()


def config(args):
    return {key: getattr(args, key) for key in ['gpus', 'apps', 'poll_seconds', 'stable_samples',
            'max_used_mib', 'min_free_mib', 'max_utilization', 'max_attempts', 'retry_seconds']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--start', action='store_true', help='Detach a background watcher')
    mode.add_argument('--status', action='store_true')
    mode.add_argument('--stop', action='store_true')
    p.add_argument('--state-dir', type=Path, default=BASE / 'h100-recheck-20261219')
    p.add_argument('--gpus', nargs='+', type=int, default=[0, 3], choices=[0, 3])
    p.add_argument('--apps', nargs='+', choices=APPS, default=list(APPS))
    p.add_argument('--poll-seconds', type=float, default=10)
    p.add_argument('--stable-samples', type=int, default=3)
    p.add_argument('--max-used-mib', type=int, default=1024)
    p.add_argument('--min-free-mib', type=int, default=4096)
    p.add_argument('--max-utilization', type=int, default=5)
    p.add_argument('--max-attempts', type=int, default=2)
    p.add_argument('--retry-seconds', type=float, default=60)
    args = p.parse_args()
    args.state_dir = args.state_dir.resolve()
    if (args.poll_seconds < 1 or args.stable_samples < 1 or args.max_attempts < 1
            or args.retry_seconds < 1 or args.max_used_mib < 0 or args.min_free_mib < 1
            or not 0 <= args.max_utilization <= 100):
        p.error('Invalid polling, threshold or retry parameters')
    args.gpus = list(dict.fromkeys(args.gpus))
    args.apps = list(dict.fromkeys(args.apps))
    state_path = args.state_dir / 'state.json'
    if args.status or args.stop:
        if not state_path.exists():
            print(json.dumps({'state': 'NOT_STARTED', 'state_path': str(state_path)}))
            return 1
        state = read_json(state_path)
        live = process_token(state['pid']) == state.get('process_token') and state.get('process_token') is not None
        if args.stop and live:
            os.kill(state['pid'], signal.SIGTERM)
        print(json.dumps({**state, 'process_alive': live, 'stop_requested': args.stop and live}, ensure_ascii=False, indent=2))
        return 0
    if args.start:
        args.state_dir.mkdir(parents=True, exist_ok=True)
        start_guard = take_lock(args.state_dir / 'start.lock')
        if start_guard is None:
            raise RuntimeError('Another start request is in progress')
        guard = take_lock(args.state_dir / 'watcher.lock')
        if guard is None:
            print(json.dumps({'state': 'ALREADY_RUNNING', 'state_path': str(state_path)}))
            return 0
        guard.close()
        # Use an argument array: no shell interpretation of paths/commands.
        forwarded = [x for x in sys.argv[1:] if x != '--start']
        with (args.state_dir / 'watcher.log').open('a') as f:
            proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *forwarded],
                                    cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        for _ in range(50):
            if proc.poll() is not None:
                raise RuntimeError('Watcher exited at startup; inspect '+str(args.state_dir / 'watcher.log'))
            if state_path.exists() and read_json(state_path).get('pid') == proc.pid:
                print(json.dumps({'state': 'STARTED', 'pid': proc.pid, 'state_path': str(state_path),
                                  'log': str(args.state_dir / 'watcher.log')}, ensure_ascii=False))
                return 0
            time.sleep(.1)
        raise RuntimeError('Watcher startup timed out; inspect the existing PID/log before retrying')
    return worker(args)


if __name__ == '__main__':
    raise SystemExit(main())
