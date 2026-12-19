import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from cluster_opt.common import AppError, fresh_output, read_number_lines
from cluster_opt.partition import _evaluate
from cluster_opt import scheduling, bandwidth
from cluster_opt.metrics import stopping_metrics
from cluster_opt.solvers import locate_solver


class RepairTests(unittest.TestCase):
    def test_rank_list_rejects_whole_column_truncation(self):
        # Previous code inferred nine columns and silently lost two columns.
        solved = {'values': [0.] * (32 * 9), 'rank_list': [11], 'summary': {}}
        with self.assertRaisesRegex(AppError, '截断'):
            _evaluate(32, [(0, 1, 1.)], solved)

    def test_full_factor_and_summary_rank_must_agree(self):
        solved = {'values': [1., 1., -1., -1.], 'rank_list': [1],
                  'summary': {'Termination Reason': 'OPTIMAL',
                              'Primal Objective Value': '-1', 'Burer-Monteiro Rank': '1'}}
        result = _evaluate(4, [(0, 1, 1.), (2, 3, 1.)], solved)
        self.assertEqual(result['factor_length'], 4)
        self.assertEqual(result['constraint_error'], 0)
        self.assertEqual(result['discrete_cross_weight'], 0)
        solved['summary']['Burer-Monteiro Rank'] = '2'
        with self.assertRaisesRegex(AppError, '摘要'):
            _evaluate(4, [(0, 1, 1.)], solved)

    def test_preserves_existing_output_and_input(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / 'input'; source.mkdir()
            out = Path(td) / 'out'; out.mkdir()
            sentinel = out / 'raw_solution'; sentinel.write_text('keep')
            with self.assertRaises(AppError): fresh_output(out, source)
            with self.assertRaises(AppError): fresh_output(source, source)
            self.assertEqual(sentinel.read_text(), 'keep')
            link = Path(td) / 'link'; link.symlink_to(out, target_is_directory=True)
            with self.assertRaises(AppError): fresh_output(link, source)

    def test_rejects_nonfinite_solution(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'factor'; p.write_text('1\nnan\n')
            with self.assertRaises(AppError): read_number_lines(p)

    def test_relative_gap_is_independent_of_absolute_gap(self):
        raw={'dRelPrimalFeas':1e-8,'dRelDualFeas':1e-9,'dRelDualityGap':1e-9,'dDualityGap':4e-8}
        self.assertTrue(stopping_metrics('bandwidth',raw)['dRelDualityGap']['pass'])
        raw['dRelDualityGap']=2e-8
        with self.assertRaises(AppError):stopping_metrics('bandwidth',raw)

    def test_qp_reports_task_error_even_with_exact_load_balance(self):
        # The old summary only exposed load balance and omitted task sum error.
        data={'lambda':1.,'nodes':[{'id':0,'capacity':10.}],
              'tasks':[{'id':0,'demand':1.}], 'costs':{(0,0):1.},'allowed':None}
        model=scheduling.build_model(data)
        delta=5e-6
        result=scheduling.recover(data,model,[1.-delta,(1.-delta)/10.],{})
        self.assertAlmostEqual(result['task_sum_error'],delta)
        self.assertAlmostEqual(result['load_balance_error'],0.)
        self.assertAlmostEqual(result['constraint_error'],delta)

    def test_no_fallback_when_explicit_application_binary_missing(self):
        with patch.dict('os.environ',{'BANDWIDTH_BIN':'/missing/cluster-bandwidth','PLC_BIN':'/bin/true'}):
            with self.assertRaisesRegex(AppError,'不回退'):
                locate_solver('bandwidth')

    def test_every_frozen_input_still_matches(self):
        import hashlib,json
        root=Path(__file__).resolve().parents[1]
        inputs=json.loads((root/'configs/acceptance.json').read_text())['input_sha256']
        self.assertEqual(len(inputs),9)
        for name,h in inputs.items():self.assertEqual(hashlib.sha256((root/name).read_bytes()).hexdigest(),h)

    def test_installed_help_does_not_initialize_gpu(self):
        import os, subprocess
        root=Path(__file__).resolve().parents[1]
        bins=[root/'install/h100/bin'/('cluster-'+a) for a in ['bandwidth','scheduling','partition']]
        if not all(p.is_file() for p in bins):self.skipTest('Build/install the H100 applications before checking native help')
        env=os.environ.copy();env['CUDA_VISIBLE_DEVICES']=''
        for binary in bins:
            proc=subprocess.run([str(binary),'-h'],env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
            self.assertEqual(proc.returncode,0,proc.stdout[-500:])
            self.assertIn(binary.name,proc.stdout)


class MainlineCompatibilityTests(unittest.TestCase):
    def test_mainline_factor_length_api(self):
        from cluster_opt.partition import require_factor_length
        self.assertEqual(require_factor_length(32,[0.]*352,[11]),11)
        with self.assertRaises(AppError):require_factor_length(32,[0.]*288,[11])

    def test_metax_bus_parser_preserved(self):
        from cluster_opt.muxi_runtime import describe_selected_gpu
        sample='| 1 Mars X201 | 0000:09:00.0 |\n| 0 / 65536 MiB |'
        with patch('cluster_opt.muxi_runtime.shutil.which',return_value='/opt/hpcc/bin/ht-smi'), patch('cluster_opt.muxi_runtime.subprocess.check_output',return_value=sample):
            self.assertIn('index=1 name=Mars X201 bus=0000:09:00.0',describe_selected_gpu('1'))

    def test_metax_never_falls_back_to_h100_without_vendor_device(self):
        from cluster_opt.muxi_runtime import run_solver
        with patch('cluster_opt.muxi_runtime.solver_env',return_value={'CUDA_VISIBLE_DEVICES':'1'}), patch('cluster_opt.muxi_runtime.shutil.which',return_value=None):
            with self.assertRaisesRegex(AppError,'不回退'):run_solver(['/no/cluster-partition'],Path('/tmp/not-created-metaX.log'))


if __name__ == '__main__': unittest.main(verbosity=2)
