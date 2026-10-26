"""Complete node branches are tested against local bare remotes, never an oracle."""
import json
import os
import subprocess
import unittest
from unittest.mock import patch

from gitpush import publish_experiments as publisher, restore_experiments
from src.protocol.policy_core import ProtocolError, read_json, write_json
from src.protocol.policy_core import publication, publication_branches as branches, publication_queue as queue
from tests import test_publication


class ExperimentBranchesTest(unittest.TestCase):
    setUp = test_publication.PublicationTest.setUp
    archive = test_publication.PublicationTest.archive

    def mapped_archive(self, tid='r0001-00-draft-L01', source='def main():\n    return 1\n', parent=None):
        nid, node = self.archive(source, parent)
        (node / 'source.ref').write_text(f'node/demo/{tid}\n')
        result = read_json(node / 'result.json')
        result.update(ticket_id=tid, role='root' if 'draft' in tid else 'improve', seeds=[0], parent_node_id=parent)
        write_json(node / 'result.json', result)
        write_json(node / 'assembled.json', {'node_id': nid, 'ticket_id': tid})
        return nid, node

    def mapping(self):
        return branches.inventory(self.repo, publication.inventory(self.repo))

    def ready(self):
        self.args.replace = False
        self.args.node_id = None
        self.args.ticket = None
        mapping = self.mapping()
        publisher.build(self.args, self.work)
        prepared = publisher.prepare_branches(self.args, self.work, mapping)
        self.assertEqual(prepared['errors'], [])
        publisher.push(self.work / 'repository', self.work)
        return mapping, prepared['prepared']

    def test_mapping_preserves_original_and_replication_and_rejects_conflicting_events(self):
        nid, node = self.mapped_archive()
        first = read_json(node / 'result.json')
        replica = 'r0002-00-replication-L01'
        # Historical publishers overwrote root reports but left source.ref.
        write_json(node / 'result.json', {**first, 'ticket_id': replica, 'role': 'replication', 'seeds': [1, 2]})
        write_json(node / 'assembled.json', {'node_id': nid, 'ticket_id': replica})
        event = {'event': 'ticket_recorded', 'detail': {'ticket_id': replica, 'node_id': nid}}
        (self.run / 'policy/events.jsonl').write_text(json.dumps(event) + '\n' + json.dumps(event) + '\n')
        mapped = self.mapping()['runs']['demo']
        self.assertEqual(mapped['branches'], 2)
        self.assertEqual(mapped['mapped_nodes'], 1)
        original = next(e for e in mapped['entries'] if e['ticket_id'] != replica)
        self.assertTrue(original['limitations'])
        self.assertIsNone(original['ticket_result_path'])
        rep = next(e for e in mapped['entries'] if e['ticket_id'] == replica)
        self.assertEqual(rep['kind'], 'replication')
        self.assertEqual(rep['source_ticket_id'], original['ticket_id'])
        self.assertEqual(rep['ticket_result_path'], 'result.json')
        event['detail']['node_id'] = 'n-another'
        with (self.run / 'policy/events.jsonl').open('a') as stream:
            stream.write(json.dumps(event) + '\n')
        self.assertTrue(any('conflicting' in e['reason'] for e in self.mapping()['runs']['demo']['unresolved']))

    def test_flat_branch_overwrite_idempotence_parent_links_and_independent_remote_verification(self):
        parent, _ = self.mapped_archive()
        child, node = self.mapped_archive('r0002-00-improve-L01', 'def main():\n    return 2\n', parent)
        analysis = read_json(node / 'analysis.json')
        analysis['finding_summary']['insights'] = 'The charged motif [NH+](C) is text, not a Markdown link.'
        write_json(node / 'analysis.json', analysis)
        publisher.git(self.repo, 'push', 'origin', 'HEAD:refs/heads/node/demo/r0002-00-improve-L01')
        publisher.git(self.repo, 'push', 'origin', 'HEAD:refs/heads/agent/root')
        original = {p: publication.digest(p) for p in self.run.rglob('*') if p.is_file()}
        mapping, prepared = self.ready()
        export = self.work / 'repository'
        pushed = publisher.push_branches(export, self.work, prepared)
        self.assertFalse(pushed['failed'])
        self.assertEqual(len(pushed['published']), 2)
        branch = 'node/demo/r0002-00-improve-L01'
        readme = publisher.git(self.remote, 'show', branch + ':README.md')
        self.assertIn('/tree/node/demo/r0001-00-draft-L01', readme)
        self.assertIn('/tree/experiments/runs/demo/README.md', readme)
        self.assertIn('python3 restore_archives.py .', readme)
        self.assertNotIn('../../README.md', readme)
        self.assertIn('0.500000', readme)
        paths = publisher.git(self.remote, 'ls-tree', '-r', '--name-only', branch).splitlines()
        self.assertIn('seed-0/summary.json', paths)
        self.assertIn('smoke/run.log', paths)
        self.assertIn('source-map.json', paths)
        self.assertFalse(any(p.startswith('runs/') for p in paths))
        self.assertEqual(publisher.git(self.remote, 'show', branch + ':source.ref'), (node / 'source.ref').read_text().strip())
        again = publisher.prepare_branches(self.args, self.work, mapping)['prepared']
        self.assertEqual([p['commit'] for p in again], [p['commit'] for p in prepared])
        self.assertTrue(all(r['action'] == 'unchanged' for r in publisher.push_branches(export, self.work, again)['published']))
        publisher.update_branch_indexes(self.args, self.work, mapping, pushed)
        publisher.push(export, self.work)
        publisher.git(self.remote, 'config', 'uploadpack.allowFilter', 'true')
        publisher.git(self.remote, 'config', 'uploadpack.allowAnySHA1InWant', 'true')
        verified = branches.verify_remote(export, self.work, 'origin', self.repo)
        self.assertEqual(verified['verified_branches'], 2)
        self.assertFalse(verified['framework_has_runs'])
        self.assertEqual(original, {p: publication.digest(p) for p in original})

    def test_failed_push_keeps_lease_and_rejects_concurrent_remote_change(self):
        self.mapped_archive()
        _, prepared = self.ready()
        export = self.work / 'repository'
        actual_git = publisher.git

        def unavailable(root, *args, **kwargs):
            if args[0] == 'push':
                raise ProtocolError('network unavailable')
            return actual_git(root, *args, **kwargs)

        with patch.object(publisher, 'git', side_effect=unavailable):
            self.assertEqual(len(publisher.push_branches(export, self.work, prepared)['failed']), 1)
        branch = prepared[0]['branch']
        # An unrelated writer must not be overwritten on retry with a new lease.
        actual_git(self.repo, 'push', 'origin', 'HEAD:refs/heads/' + branch)
        refused = publisher.push_branches(export, self.work, prepared)
        self.assertIn('saved lease', refused['failed'][0]['reason'])
        # Restore the expected absent ref, then retry the exact prepared content.
        actual_git(self.remote, 'update-ref', '-d', 'refs/heads/' + branch)
        self.assertEqual(len(publisher.push_branches(export, self.work, prepared)['published']), 1)

    def test_json_report_above_compressed_part_size_publishes_and_restores(self):
        _, node = self.mapped_archive()
        result = read_json(node / 'result.json')
        result['audit_payload'] = list(range(4096))
        write_json(node / 'result.json', result)
        original = (node / 'result.json').read_bytes()
        copy_artifact = publication.copy_artifact

        def small_parts(source, root, relative):
            return copy_artifact(source, root, relative, part_bytes=4096)

        with patch.object(publication, 'copy_artifact', side_effect=small_parts):
            _, prepared = self.ready()
        export = self.work / 'repository'
        pushed = publisher.push_branches(export, self.work, prepared)
        self.assertEqual(pushed['failed'], [])
        branch = prepared[0]['branch']
        published = publisher.git(self.remote, 'show', branch + ':result.json')
        self.assertEqual(json.loads(published), result)
        archive = export / 'runs/demo/nodes' / prepared[0]['node_id']
        restored = self.repo / 'restored-json-report'
        restore_experiments.restore(archive, restored)
        self.assertEqual((restored / 'result.json').read_bytes(), original)
        self.assertEqual((node / 'result.json').read_bytes(), original)

    def test_large_branch_uses_uploaded_transport_ancestor_under_receive_pack_limit(self):
        _, node = self.mapped_archive()
        # Incompressible payload represents a large already-compressed log.
        (node / 'payload.bin').write_bytes(os.urandom(256 * 1024))
        _, prepared = self.ready()
        state = prepared[0]
        export = self.work / 'repository'
        self.assertEqual(publisher.git(export, 'rev-parse', state['commit'] + '^'), state['transport_base'])
        publisher.git(self.remote, 'config', 'receive.maxInputSize', '65536')
        # The original orphan layout resends the payload and exceeds this
        # limit; the prepared transport ancestry sends only small new objects.
        orphan = branches._git(export, 'commit-tree', state['tree'], data=b'Old orphan layout\n')
        rejected = publisher.git(export, 'push', 'origin', orphan + ':refs/heads/orphan', check=False)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('pack exceeds maximum allowed size', rejected.stderr)
        result = publisher.push_branches(export, self.work, prepared)
        self.assertEqual(result['failed'], [])
        self.assertEqual(len(result['published']), 1)

    def test_append_replica_updates_both_ticket_branches_without_changing_first_result(self):
        nid, node = self.mapped_archive()
        original_ticket = read_json(node / 'result.json')['ticket_id']
        original_response = self.run / 'policy/responses' / (original_ticket + '-analyze.json')
        write_json(original_response, {'finding': 'Original ticket analysis.'})
        self.args.replace = False; self.args.node_id = None; self.args.ticket = None
        publisher.publish_complete(self.args, self.work)
        first_publication = publisher.git(self.work / 'repository', 'rev-parse', 'HEAD')
        repeated = publisher.publish_complete(self.args, self.work)
        self.assertEqual(repeated['unchanged'], 1)
        self.assertEqual(publisher.git(self.work / 'repository', 'rev-parse', 'HEAD'), first_publication)
        first = (node / 'result.json').read_bytes()
        replica = 'r0002-00-replication-L01'
        attempt = node / 'attempts' / replica
        write_json(attempt / 'result.json', {**read_json(node / 'result.json'), 'ticket_id': replica,
                                           'role': 'replication', 'seeds': [1]})
        write_json(attempt / 'assembled.json', {'ticket_id': replica, 'node_id': nid})
        write_json(self.run / 'policy/responses' / (replica + '-analyze.json'),
                   {'finding': 'Additional seed analysis, not a new algorithm.'})
        write_json(node / 'seed-1/summary.json', {'status': 'ok', 'val_score': 0.6})
        write_json(self.run / f'policy/replicas/{nid}/seed-1.json', {'execution_status': 'ok', 'macro_score': 0.6, 'seed': 1})
        self.args.node_id = [nid]
        result = publisher.publish_complete(self.args, self.work)
        self.assertEqual(result['pushed'], 2)
        for tid in ['r0001-00-draft-L01', replica]:
            branch = f'node/demo/{tid}'
            self.assertIn('seed-1/summary.json', publisher.git(self.remote, 'ls-tree', '-r', '--name-only', branch))
            self.assertIn('0.550000', publisher.git(self.remote, 'show', branch + ':README.md'))
            self.assertIn('Original ticket analysis.', publisher.git(self.remote, 'show',
                branch + f':ticket-history/{original_ticket}/analyze.json'))
            self.assertIn('Additional seed analysis', publisher.git(self.remote, 'show',
                branch + f':ticket-history/{replica}/analyze.json'))
        readme = publisher.git(self.remote, 'show', f'node/demo/{replica}:README.md')
        self.assertIn('Additional evaluation of the same Algorithm Node', readme)
        self.assertEqual((node / 'result.json').read_bytes(), first)

    def test_queue_survives_failure_and_interruption_without_evaluation(self):
        nid, node = self.mapped_archive()
        tid = read_json(node / 'result.json')['ticket_id']
        first = queue.enqueue(self.repo, 'demo', tid, nid, node / 'result.json')
        self.assertEqual(queue.enqueue(self.repo, 'demo', tid, nid, node / 'result.json'), first)
        with patch.object(publisher, 'publish_complete', side_effect=ProtocolError('SSH unavailable')):
            failed = queue.retry(self.repo, self.work, self.args)
        self.assertEqual(failed['pending'], 1)
        self.assertEqual(failed['jobs'][0]['attempts'], 1)
        path = self.work / 'queue/demo' / (tid + '.json')
        interrupted = read_json(path); interrupted['status'] = 'publishing'; write_json(path, interrupted)
        with patch.object(publisher, 'publish_complete', return_value={}) as publish:
            retried = queue.retry(self.repo, self.work, self.args)
        self.assertEqual(retried['pending'], 0)
        self.assertEqual(retried['jobs'][0]['attempts'], 2)
        self.assertEqual(publish.call_args.args[0].node_id, [nid])
        self.assertEqual(queue.retry(self.repo, self.work, self.args)['jobs'], [])

    def test_automatic_worker_is_awaited_in_its_own_directory(self):
        script = self.repo / 'gitpush/publish_experiments.py'
        script.parent.mkdir()
        script.write_text('# test worker\n')
        self.work.mkdir()
        with patch.object(queue.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)) as run:
            outcome = queue.launch(self.repo)
        self.assertTrue(outcome['launched'])
        self.assertEqual(outcome['exit_code'], 1)
        self.assertEqual(run.call_args.kwargs['cwd'], self.work)
        self.assertEqual(run.call_args.args[0][-1], 'retry')


if __name__ == '__main__':
    unittest.main()
