"""A temporary framework repository holding finalized node archives."""
import tempfile
from pathlib import Path

from gitpush import node_archive
from src.protocol.policy_core import evidence, write_json


class ArchiveFixture:
    """Mix into a TestCase: `self.repo` is a Git checkout on agent/root, `self.run` its campaign."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'framework'
        self.repo.mkdir()
        node_archive.git(self.repo, 'init', '-b', 'agent/root')
        node_archive.git(self.repo, 'config', 'user.name', 'Test')
        node_archive.git(self.repo, 'config', 'user.email', 'test@example.invalid')
        (self.repo / 'README.md').write_text('framework only\n')
        node_archive.git(self.repo, 'add', 'README.md')
        node_archive.git(self.repo, 'commit', '-m', 'framework')
        self.run = self.repo / 'runs/demo'
        write_json(self.run / 'policy/settings.json', {'search_seeds': [0, 1, 2]})
        write_json(self.run / 'policy/snapshot.json', {'sequence': 1, 'tickets': {}})

    def archive(self, source, parent=None, status='ok', seed=0):
        """Write one finalized node archive with its ledger record; return its id and directory."""
        code_hash = evidence.compute_code_hash(source.encode(), b'lock')
        nid = evidence.node_id_for(code_hash)
        node = self.run / 'nodes' / nid
        node.mkdir(parents=True)
        (node / 'optimize.py').write_text(source)
        (node / 'requirements.lock').write_text('lock')
        (node / 'source.ref').write_text('node/deleted/old-branch\n')
        (node / 'source.sha').write_text('a' * 40 + '\n')
        intent = {'mechanism': 'Registered expectation, not measured success.', 'falsifier': 'No activation.',
                  'expected_score_effect': {'minimum_mean_effect': 0.01}}
        write_json(node / 'result.json', {'code_hash': code_hash, 'research_intent': intent})
        write_json(node / 'assembled.json', {'node_id': nid})
        write_json(node / 'analysis.json', {'mechanism_result': 'knowledge_only', 'falsifier_status': 'triggered',
            'finding_summary': {'headline': 'Score rose but activation failed.', 'results': 'Observed measurement failed.'}})
        write_json(node / f'seed-{seed}/summary.json', {'status': status, 'val_score': 0.5})
        (node / f'seed-{seed}/run.log').write_text('actual log\n' * 500)
        (node / 'smoke').mkdir()
        (node / 'smoke/run.log').write_text('smoke\n')
        write_json(self.run / 'policy/nodes' / (nid + '.json'), {'node_id': nid, 'code_hash': code_hash,
            'parent_id': parent, 'lineage_id': 'L01', 'execution_status': status, 'research_intent': intent})
        write_json(self.run / f'policy/replicas/{nid}/seed-{seed}.json',
                   {'execution_status': status, 'macro_score': 0.5, 'seed': seed})
        return nid, node
