"""Discovery root comparisons never create an algorithm node or a synthetic score."""
import sys
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import paper_baseline, read_json, write_json
from tests import fixtures


class PaperBaselineTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.worktree = Path(directory.name)
        self.staging = self.worktree / 'runs/staging'
        self.staging.mkdir(parents=True)
        (self.staging / 'requirements.lock').write_text('same-environment')
        self.source = self.worktree / 'paper_baseline'
        self.url = 'https://example.org/paper-source'
        self.proposal = {'references': [{'kind': 'paper', 'citation': 'Original'},
                                        {'kind': 'repository', 'url': self.url}]}

    def freeze(self):
        return paper_baseline.freeze(self.worktree, self.proposal, {'oracle_budget_per_task': 300}, 0)

    def release(self):
        self.source.mkdir()
        (self.source / 'optimize.py').write_text('def run(): return 1')
        write_json(self.source / 'source.json', {'repository': self.url, 'revision': 'v1.2'})

    def test_absent_source_is_optional_and_stays_absent_after_sealing(self):
        self.assertEqual(self.freeze()['status'], 'unavailable')
        self.release()
        self.assertEqual(self.freeze()['status'], 'unavailable')
        self.assertNotIn('delta', paper_baseline.evidence(self.staging))

    def test_rejects_unregistered_reference_without_blocking_root(self):
        self.release()
        self.proposal['references'].pop()
        self.assertIn('repository', self.freeze()['reason'])
        self.assertNotIn('paper_score', paper_baseline.evidence(self.staging))

    def test_matched_evaluation_uses_frozen_release_and_preserves_root_score(self):
        self.release()
        self.assertEqual(self.freeze()['status'], 'ready')
        (self.source / 'optimize.py').write_text('different later')
        root_output = self.staging / 'seed-0'
        write_json(root_output / 'summary.json', fixtures.evaluator_summary(seed=0, macro=.45))
        paper_payload = self.worktree / 'fixture.json'
        write_json(paper_payload, fixtures.evaluator_summary(seed=0, macro=.55))
        stub = self.worktree / 'stub.py'
        stub.write_text("from pathlib import Path\nimport sys, shutil\n"
                        "def flag(name): return Path(sys.argv[sys.argv.index(name)+1])\n"
                        "assert flag('--candidate').read_text() == 'def run(): return 1'\n"
                        "assert flag('--budget').name == '300'\n"
                        "shutil.copyfile(sys.argv[1], flag('--output-dir') / 'summary.json')\n")
        command = [sys.executable, str(stub), str(paper_payload), '--candidate', 'root.py', '--seed', '0',
                   '--budget', '300', '--session-root', 'root-session', '--output-dir', str(root_output)]
        paper_baseline.evaluate(self.staging, command, 0)
        record = paper_baseline.evidence(self.staging)
        self.assertEqual(record['status'], 'ok', record)
        self.assertAlmostEqual(record['delta'], -.1)
        self.assertAlmostEqual(read_json(root_output / 'summary.json')['val_score'], .45)
        paper_baseline.evaluate(self.staging, [], 1)
        self.assertEqual(paper_baseline.evidence(self.staging), record)

    def test_failed_paper_evaluation_has_no_delta(self):
        self.release()
        self.freeze()
        write_json(self.staging / 'seed-0/summary.json', fixtures.evaluator_summary(seed=0))
        command = [sys.executable, '-c', 'raise SystemExit(8)', '--candidate', 'root.py',
                   '--session-root', 'root-session', '--output-dir', 'root-output']
        paper_baseline.evaluate(self.staging, command, 0)
        record = paper_baseline.evidence(self.staging)
        self.assertEqual(record['status'], 'failed')
        self.assertIn('8', record['reason'])
        self.assertNotIn('delta', record)
