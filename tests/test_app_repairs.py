import tempfile
import unittest
from pathlib import Path
from cluster_opt.common import AppError, fresh_output, read_number_lines
from cluster_opt.partition import _evaluate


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


if __name__ == '__main__': unittest.main(verbosity=2)
