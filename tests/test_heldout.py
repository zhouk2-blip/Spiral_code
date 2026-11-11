"""The held-out suite: its Objectives, what counts as a result, and how a running seed is seen."""
from __future__ import annotations

import fcntl
import tempfile
import unittest
from pathlib import Path

from src.evaluator import evaluate
from src.evaluator import evaluation_contract as contract
from src.protocol.policy_core import heldout, write_json

REPO = Path(__file__).resolve().parents[1]


def summary(status='ok', **scores):
    return {'status': status, 'tasks': [
        {'task': task, 'status': 'ok' if score is not None else 'failed', 'final_top1': score}
        for task, score in scores.items()]}


class HeldoutSuiteTest(unittest.TestCase):
    def setUp(self):
        handle = tempfile.TemporaryDirectory(prefix='haco-heldout-')
        self.addCleanup(handle.cleanup)
        self.node = Path(handle.name) / 'n-0'

    def write(self, seed, payload):
        write_json(self.node / f'seed-{seed}' / 'summary.json', payload)

    def test_the_suite_is_a_valid_config_disjoint_from_the_benchmark(self):
        config = evaluate.load_config(REPO / heldout.CONFIG)
        self.assertEqual(config['suite'], contract.HELDOUT_SUITE)
        self.assertEqual(heldout.tasks(REPO), contract.HELDOUT_OBJECTIVES)
        self.assertEqual(contract.HELDOUT_OBJECTIVES, ('osimetrinib_mpo', 'amlodipine_mpo'))
        self.assertFalse(set(contract.HELDOUT_OBJECTIVES) & set(contract.BENCHMARK_OBJECTIVES))
        bench = evaluate.load_config(REPO / 'data' / 'benchmark_tasks.json')
        self.assertEqual(tuple(task['slug'] for task in bench['tasks']), contract.BENCHMARK_OBJECTIVES)
        reordered = {**config, 'tasks': config['tasks'][::-1]}
        write_json(self.node / 'bad.json', reordered)
        with self.assertRaisesRegex(ValueError, 'must be exactly'):
            evaluate.load_config(self.node / 'bad.json')

    def test_results_failures_and_a_grown_suite(self):
        suite = ('a', 'b')
        self.assertEqual(heldout.pending(self.node, suite), list(heldout.SEEDS))
        self.write(0, summary(a=0.5, b=0.7))
        self.write(1, summary('failed', a=0.6, b=None))
        self.write(2, {'status': 'failed', 'val_score': None, 'exit_code': 124})
        self.write(3, summary(a=0.4))
        self.assertEqual(heldout.pending(self.node, suite), [3, 4, 5, 6, 7],
                         'a failure is a result; a run without every task of the suite is not')
        self.assertTrue(heldout.seed_complete(self.node, 0, suite))
        self.assertFalse(heldout.seed_complete(self.node, 1, suite))
        self.assertFalse(heldout.seed_complete(self.node, 3, suite))
        self.assertTrue(heldout.seed_complete(self.node, 3, ('a',)))
        record = heldout.record(self.node, suite)
        self.assertEqual((sorted(record['seeds']), record['failed_seeds'], record['complete']), ([0, 1, 2], [1, 2], False))
        self.assertEqual((record['tasks']['a']['n'], record['tasks']['a']['mean']), (2, 0.55))
        self.assertEqual((record['tasks']['b']['n'], record['overall']['n'], record['overall']['mean']), (1, 1, 0.6))
        for seed in range(3, 8):
            self.write(seed, summary(a=0.5, b=0.5))
        self.assertTrue(heldout.record(self.node, suite)['complete'])
        self.assertEqual(heldout.pending(self.node, suite), [])

    def test_a_seed_runs_while_its_lock_is_held(self):
        self.node.mkdir(parents=True)
        self.assertFalse(heldout.running(self.node, 0))
        lock = self.node / 'seed-0.lock'
        with lock.open('w') as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            self.assertTrue(heldout.running(self.node, 0))
            self.assertFalse(heldout.running(self.node, 1))
        self.assertFalse(heldout.running(self.node, 0))


class OracleModelPathTest(unittest.TestCase):
    def test_the_scoring_library_finds_the_tracked_drd2_model(self):
        """TDC opens `oracle/drd2_current.pkl` relative to the repository root.

        Without that path it downloads its own copy there, which is unpinned and
        leaves the tree dirty, so the next bootstrap refuses to start.
        """
        expected = REPO / 'data' / 'oracle' / 'drd2_current.pkl'
        self.assertTrue(expected.is_file())
        self.assertEqual((REPO / 'oracle' / 'drd2_current.pkl').resolve(), expected.resolve())


if __name__ == '__main__':
    unittest.main()
