#!/usr/bin/env python3
"""CPU-only scheduling tests; these do not claim real GPU experiment success."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import signal
import tempfile
import unittest
from unittest import mock
import watch_gpu as watch


def device(index=0, busy=False):
    return {'index': index, 'name': 'NVIDIA H100 80GB HBM3', 'uuid': 'GPU-test-' + str(index),
            'total_mib': 81559, 'used_mib': 3000 if busy else 0,
            'utilization': 95 if busy else 0, 'compute_pids': [123] if busy else []}


def args(path, **extra):
    values = dict(state_dir=path, gpus=[0, 3], apps=['lp'], poll_seconds=1,
                  stable_samples=3, max_used_mib=1024, min_free_mib=4096,
                  max_utilization=5, max_attempts=2, retry_seconds=1)
    values.update(extra)
    return argparse.Namespace(**values)


@contextlib.contextmanager
def isolated_worker():
    handlers = {s: signal.getsignal(s) for s in [signal.SIGINT, signal.SIGTERM]}
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            yield
    finally:
        for s, handler in handlers.items():
            signal.signal(s, handler)


class WatchTests(unittest.TestCase):
    def test_idle_requires_no_process_memory_or_compute_activity(self):
        a = args(Path('/tmp/unused-watch-test'))
        self.assertTrue(watch.idle(device(), a))
        for changed in [{'compute_pids': [99]}, {'used_mib': 1025}, {'utilization': 6},
                        {'name': 'NVIDIA A100'}, {'total_mib': 3000}]:
            self.assertFalse(watch.idle({**device(), **changed}, a), changed)

    def test_driver_query_maps_processes_by_uuid(self):
        outputs = [mock.Mock(stdout='0, NVIDIA H100, GPU-aaa, 81559, 0, 0\n3, NVIDIA H100, GPU-bbb, 81559, 10, 0\n'),
                   mock.Mock(stdout='GPU-bbb, 1234\n')]
        with mock.patch.object(watch.subprocess, 'run', side_effect=outputs):
            result = watch.query_gpus()
        self.assertEqual(result[0]['compute_pids'], [])
        self.assertEqual(result[3]['compute_pids'], [1234])

    def test_unreadable_metrics_fail_closed(self):
        with mock.patch.object(watch.subprocess, 'run', return_value=mock.Mock(stdout='0,NVIDIA H100,GPU-a,81559,0,N/A\n')):
            with self.assertRaises(ValueError):
                watch.query_gpus()

    def test_cooperative_lock_prevents_duplicate_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'gpu.lock'
            one = watch.take_lock(path)
            self.assertIsNotNone(one)
            self.assertIsNone(watch.take_lock(path))
            one.close()
            two = watch.take_lock(path)
            self.assertIsNotNone(two)
            two.close()

    def fake_process(self, success):
        def popen(command, **kwargs):
            output = Path(command[command.index('--output-root') + 1]) / 'simulated-test-only'
            output.mkdir()
            app = command[command.index('--app') + 1]
            watch.write_json(output / 'verification.json', {'pass': success, 'application': app,
                'platform': 'h100', 'checks': {'actual_gpu_execution': success}})
            process = mock.Mock(pid=999999999, returncode=0 if success else 1)
            process.poll.return_value = process.returncode
            return process
        return popen

    def test_waits_for_stable_idle_then_executes_once(self):
        with tempfile.TemporaryDirectory() as tmp, isolated_worker():
            base = Path(tmp)
            a = args(base / 'queue')
            samples = [device(busy=True), device(), device(busy=True), device(), device(), device()]
            calls = []
            def query():
                calls.append(1)
                return {0: samples.pop(0) if samples else device()}
            with mock.patch.object(watch, 'BASE', base), mock.patch.object(watch, 'query_gpus', side_effect=query), \
                 mock.patch.object(watch.time, 'sleep'), mock.patch.object(watch.subprocess, 'Popen', side_effect=self.fake_process(True)) as launch:
                self.assertEqual(watch.worker(a), 0)
                self.assertEqual(launch.call_count, 1)
            state = watch.read_json(a.state_dir / 'state.json')
            self.assertEqual(state['state'], 'DONE')
            self.assertEqual(state['jobs']['lp']['state'], 'PASS')
            self.assertGreaterEqual(len(calls), 8)  # stable samples plus both race checks

    def test_failing_experiment_has_bounded_retries(self):
        with tempfile.TemporaryDirectory() as tmp, isolated_worker():
            base = Path(tmp); a = args(base / 'queue', stable_samples=1)
            with mock.patch.object(watch, 'BASE', base), mock.patch.object(watch, 'query_gpus', return_value={0: device()}), \
                 mock.patch.object(watch.time, 'sleep'), mock.patch.object(watch.subprocess, 'Popen', side_effect=self.fake_process(False)) as launch:
                self.assertEqual(watch.worker(a), 1)
                self.assertEqual(launch.call_count, 2)
            self.assertEqual(watch.read_json(a.state_dir / 'state.json')['state'], 'FAILED')

    def test_restart_does_not_repeat_completed_jobs(self):
        with tempfile.TemporaryDirectory() as tmp, isolated_worker():
            base = Path(tmp); a = args(base / 'queue', stable_samples=1)
            a.state_dir.mkdir()
            watch.write_json(a.state_dir / 'state.json', {'config': watch.config(a),
                'jobs': {'lp': {'state': 'PASS', 'attempts': 1, 'runs': []}}})
            with mock.patch.object(watch.subprocess, 'Popen') as launch:
                self.assertEqual(watch.worker(a), 0)
                launch.assert_not_called()

    def test_pending_evidence_is_not_experiment_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp); run = out / 'test-only'; run.mkdir()
            watch.write_json(run / 'verification.json', {'pass': False, 'application': 'lp',
                'platform': 'h100', 'checks': {'actual_gpu_execution': False}})
            self.assertFalse(watch.collect_result(out, 'lp')[0])


if __name__ == '__main__':
    unittest.main(verbosity=2)
