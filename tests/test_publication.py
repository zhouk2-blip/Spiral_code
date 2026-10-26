"""Publication and restoration use only temporary archives and local Git remotes."""
import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gitpush import publish_experiments as publisher, restore_experiments
from src.protocol.policy_core import ProtocolError, read_json, write_json
from src.protocol.policy_core import evidence, publication


class PublicationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'framework'
        self.repo.mkdir()
        publisher.git(self.repo, 'init', '-b', 'agent/root')
        publisher.git(self.repo, 'config', 'user.name', 'Test')
        publisher.git(self.repo, 'config', 'user.email', 'test@example.invalid')
        (self.repo / 'README.md').write_text('framework only\n')
        publisher.git(self.repo, 'add', 'README.md')
        publisher.git(self.repo, 'commit', '-m', 'framework')
        self.remote = Path(self.tmp.name) / 'remote.git'
        self.remote.mkdir()
        publisher.git(self.remote, 'init', '--bare')
        publisher.git(self.repo, 'remote', 'add', 'origin', str(self.remote))
        self.run = self.repo / 'runs/demo'
        write_json(self.run / 'policy/settings.json', {'search_seeds': [0, 1, 2]})
        write_json(self.run / 'policy/snapshot.json', {'sequence': 1, 'tickets': {}})
        self.work = self.repo / '.experiment-publish'
        self.args = argparse.Namespace(repo=self.repo, remote='origin', run_tag=None, workers=2,
                                       repository_url='https://example.invalid/project')

    def archive(self, source, parent=None, status='ok', seed=0):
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

    def test_inventory_keeps_failed_archives_and_excludes_pending_and_environments(self):
        nid, node = self.archive('def main():\n    return 1\n', status='buggy')
        for name in ['.venv', 'wheelhouse', 'downloads', '__pycache__']:
            (node / name).mkdir()
            (node / name / 'private').write_text('excluded')
        write_json(self.run / 'policy/snapshot.json', {'tickets': {'pending': {'ticket_id': 'pending', 'status': 'running'}}})
        run = publication.inventory(self.repo)['runs']['demo']
        self.assertEqual(len(run['nodes']), 1)
        self.assertEqual(run['nodes'][0]['status'], 'buggy')
        self.assertEqual(run['unpublished'][0]['ticket_id'], 'pending')
        self.assertIn('molecular.json', run['nodes'][0]['missing_optional'])
        self.assertEqual(len(run['nodes'][0]['excluded']), 4)
        (node / 'optimize.py').write_text('tampered = True\n')
        self.assertEqual(publication.inventory(self.repo)['runs']['demo']['nodes'], [])

    def test_final_module_constants_are_part_of_the_source_comparison(self):
        before = publication.source_model('EXCHANGE = True\ndef main():\n    return EXCHANGE\n')
        after = publication.source_model('EXCHANGE = False\ndef main():\n    return EXCHANGE\n')
        delta = publication.changed_symbols(after, before)
        self.assertEqual(delta['modified'], [])
        self.assertEqual(delta['module_changed'], ['EXCHANGE'])
        self.assertEqual(after['module_bindings']['EXCHANGE']['value'], 'False')

    def test_gzip_multipart_round_trip_and_corruption(self):
        original = self.repo / 'large.log'
        original.write_bytes(bytes(range(256)) * 50)
        export = self.repo / 'encoded'
        entry, _ = publication.copy_artifact(original, export, 'seed-0/run.log', compress_at=1, part_bytes=64)
        self.assertGreater(len(entry['stored']), 1)
        write_json(export / 'publication.json', {'node_id': 'test', 'files': [entry]})
        output = self.repo / 'restored'
        restore_experiments.restore(export, output, verify_only=True)
        self.assertFalse(output.exists())
        restore_experiments.restore(export, output)
        self.assertEqual((output / entry['path']).read_bytes(), original.read_bytes())
        restore_experiments.restore(export, output)
        (output / entry['path']).write_text('different')
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            restore_experiments.restore(export, output)
        (export / entry['stored'][0]['path']).write_text('damaged')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            restore_experiments.restore(export, self.repo / 'another')
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            restore_experiments.safe_path(output, '../escape')

    def test_raw_artifact_still_obeys_publication_file_limit(self):
        original = self.repo / 'result.json'
        original.write_text(json.dumps({'measurements': list(range(128))}))
        with patch.object(publication, 'MAX_FILE_BYTES', original.stat().st_size):
            with self.assertRaisesRegex(ProtocolError, 'explicit storage support'):
                publication.copy_artifact(original, self.repo / 'encoded', 'result.json', part_bytes=64)

    def test_incremental_build_push_retry_and_final_source_documentation(self):
        parent, _ = self.archive('def select(xs):\n    return xs[0]\ndef main(xs):\n    return select(xs)\n')
        child, original = self.archive('"""Old generic description."""\ndef select(xs):\n    return max(xs)\ndef main(xs):\n    return select(xs)\n', parent)
        (original / 'README.md').write_text('original node note\n')
        before = {p: publication.fingerprint(p) for p in self.run.rglob('*') if p.is_file()}
        report = publisher.build(self.args, self.work)
        export = Path(report['export_repository'])
        node = export / 'runs/demo/nodes' / child
        readme = (node / 'README.md').read_text()
        self.assertIn('return max(xs)', readme)
        self.assertIn('```mermaid', readme)
        self.assertIn('Registered expectations (not validated conclusions)', readme)
        self.assertNotRegex(readme, r'[\u4e00-\u9fff]')
        self.assertIn('Observed measurement failed.', readme)
        self.assertIn('`select`', readme)
        self.assertEqual((node / 'original-artifacts/README.md').read_text(), 'original node note\n')
        self.assertFalse(read_json(node / 'comparison.json')['paired_complete'])
        self.assertEqual(publisher.build(self.args, self.work)['head'], report['head'])
        self.assertEqual(publisher.verify(export, self.work, self.repo)['counts'], {'demo': 2})
        with patch.object(publisher, 'git', side_effect=ProtocolError('simulated transport failure')):
            with self.assertRaisesRegex(ProtocolError, 'transport'):
                publisher.push(export, self.work)
        pushed = publisher.push(export, self.work)
        self.assertEqual(pushed['remote_head'], report['head'])
        self.assertEqual(publisher.push(export, self.work)['pushes'], 0)
        self.assertEqual(publisher.git(self.remote, 'show', f'experiments:runs/demo/nodes/{child}/optimize.py'),
                         (original / 'optimize.py').read_text().strip())
        self.assertEqual(publisher.git(self.repo, 'ls-tree', '--name-only', 'HEAD'), 'README.md')
        self.assertEqual(before, {p: publication.fingerprint(p) for p in before})

    def test_interrupted_export_is_committed_on_resume_without_recompressing(self):
        nid, _ = self.archive('def main():\n    return 3\n')
        export = publisher.ensure_repo(self.repo, self.work, 'origin')
        row = publication.inventory(self.repo)['runs']['demo']['nodes'][0]
        publication.build_node(self.repo, row, export, self.work / 'cache')
        # The directory and cache are durable, but a crash preceded git add.
        with patch.object(publication, 'copy_artifact', side_effect=AssertionError('unnecessary recompression')):
            publisher.build(self.args, self.work)
            self.args.refresh_docs = True
            publisher.build(self.args, self.work)
        self.assertIn(f'runs/demo/nodes/{nid}/optimize.py', publisher.git(export, 'ls-tree', '-r', '--name-only', 'HEAD'))

    def test_large_single_node_is_split_into_retryable_push_commits(self):
        export = publisher.ensure_repo(self.repo, self.work, 'origin')
        node = export / 'runs/demo/nodes/n-large'
        node.mkdir(parents=True)
        for index in range(5):
            (node / f'log.part-{index}').write_bytes(bytes([index]) * 1024)
        with patch.object(publisher, 'LARGE_COMMIT_BYTES', 2048), \
             patch.object(publisher, 'COMMIT_BYTES', 2048), \
             patch.object(publisher, 'PUSH_BYTES', 2048):
            publisher.commit(export, ['runs/demo/nodes/n-large'], 'Large node', 5120)
            self.assertEqual(publisher.git(export, 'rev-list', '--count', 'HEAD'), '3')
            self.assertEqual(publisher.push(export, self.work)['pushes'], 3)
        self.assertEqual(len(publisher.git(self.remote, 'ls-tree', '-r', '--name-only', 'experiments').splitlines()), 5)


if __name__ == '__main__':
    unittest.main()
