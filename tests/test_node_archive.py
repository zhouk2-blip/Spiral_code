import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import node_archive
from scripts.policy_core import ProtocolError, read_json, write_json
from scripts.policy_core.evidence import compute_code_hash, node_id_for
from tests import test_publication as publication_tests


class NodeArchiveTest(unittest.TestCase):
    setUp = publication_tests.PublicationTest.setUp
    archive = publication_tests.PublicationTest.archive

    def test_child_inherits_final_source_without_historical_git_branch(self):
        _, parent = self.archive('def main():\n    return 42\n')
        child = self.repo / '.worktrees/child'
        node_archive.git(self.repo, 'worktree', 'add', '--detach', str(child), 'agent/root')
        node_archive.inherit(parent, child)
        self.assertEqual((parent / 'optimize.py').read_bytes(), (child / 'optimize.py').read_bytes())
        self.assertEqual((child / 'README.md').read_text(), 'framework only\n')
        self.assertEqual((child / 'runs/staging/requirements.lock').read_bytes(), b'lock')
        (parent / 'optimize.py').write_text('changed = True\n')
        with self.assertRaisesRegex(ProtocolError, 'code hash'):
            node_archive.inherit(parent, child)

    def test_replication_adds_seeds_and_keeps_first_archive(self):
        _, original = self.archive('def main():\n    return 42\n')
        first = read_json(original / 'result.json')
        first['ticket_id'] = 'first'
        write_json(original / 'result.json', first)
        staging = self.repo / 'staging'
        staging.mkdir()
        write_json(staging / 'result.json', {**first, 'ticket_id': 'replicate', 'seeds': [1, 2]})
        write_json(staging / 'analysis.json', {'report': 'new paired evaluation'})
        for seed in [1, 2]:
            write_json(staging / f'seed-{seed}/summary.json', {'seed': seed})
        (staging / '.venv').mkdir()
        (staging / '.venv/private').write_text('environment')
        result = node_archive.publish_local(staging, original, 'replicate')
        self.assertEqual(result, original / 'attempts/replicate/result.json')
        self.assertEqual(read_json(original / 'result.json'), first)
        self.assertTrue((original / 'seed-2/summary.json').exists())
        self.assertFalse((result.parent / '.venv').exists())
        self.assertEqual(node_archive.publish_local(staging, original, 'replicate'), result)
        write_json(staging / 'result.json', {**first, 'ticket_id': 'replicate', 'seeds': [3]})
        with self.assertRaisesRegex(ProtocolError, 'conflicting'):
            node_archive.publish_local(staging, original, 'replicate')

    def test_cleanup_crash_resumes_without_worktree_or_reassembling(self):
        wt = self.repo / '.worktrees/slot-0'
        node_archive.git(self.repo, 'worktree', 'add', '--detach', str(wt), 'agent/root')
        source = b'def main():\n    return 42\n'
        (wt / 'optimize.py').write_bytes(source)
        staging = wt / 'runs/staging'
        staging.mkdir(parents=True)
        (staging / 'requirements.lock').write_bytes(b'lock')
        code = compute_code_hash(source, b'lock')
        nid = node_id_for(code)
        ticket = {'ticket_id': 'ticket-1', 'status': 'running', 'node_id': None}
        write_json(self.repo / '.slots/slot-0.ticket.json', {'ticket': ticket})
        write_json(self.run / 'policy/snapshot.json', {'tickets': {'ticket-1': ticket}})
        result = {'ticket_id': 'ticket-1', 'code_hash': code}
        write_json(staging / 'result.json', result)
        assembled = {'ticket_id': 'ticket-1', 'node_id': nid}

        def record(paths, tid, path):
            self.assertEqual(read_json(path), result)
            write_json(paths.snapshot, {'tickets': {tid: {**ticket, 'node_id': nid, 'status': 'completed'}}})
            return {'node_id': nid}

        actual_git = node_archive.git

        def interrupted_git(repo, *args):
            if args[:2] == ('worktree', 'remove'):
                raise ProtocolError('simulated cleanup interruption')
            return actual_git(repo, *args)

        with patch.object(node_archive.graph_policy, 'assemble_command', return_value=assembled), \
             patch.object(node_archive.graph_policy, 'record_command', side_effect=record) as recorder, \
             patch.object(node_archive, 'git', side_effect=interrupted_git):
            with self.assertRaisesRegex(ProtocolError, 'cleanup interruption'):
                node_archive.finalize(self.repo, 'demo', 0)
            self.assertEqual(recorder.call_count, 1)
        archive = self.run / 'nodes' / nid
        ref = (archive / 'source.ref').read_text().strip()
        self.assertTrue(ref.startswith('refs/archive/demo/'))
        self.assertEqual(actual_git(self.repo, 'show', ref + ':optimize.py'), source.decode().strip())
        actual_git(self.repo, 'worktree', 'remove', '--force', str(wt))
        with patch.object(node_archive.graph_policy, 'assemble_command') as assembler, \
             patch.object(node_archive.graph_policy, 'record_command') as recorder, \
             patch.object(node_archive.publication_queue, 'launch', return_value={'launched': True}) as launched:
            self.assertTrue(node_archive.finalize(self.repo, 'demo', 0)['already_recorded'])
            assembler.assert_not_called()
            recorder.assert_not_called()
            launched.assert_called_once_with(self.repo)
        self.assertFalse((self.repo / '.slots/slot-0.finalized.json').exists())
        queued = read_json(self.repo / '.experiment-publish/queue/demo/ticket-1.json')
        self.assertEqual(queued['node_id'], nid)
        self.assertEqual(queued['status'], 'pending')
        self.assertEqual(queued['attempts'], 0)


if __name__ == '__main__':
    unittest.main()
