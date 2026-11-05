"""Objective anonymity: labels, text and keys, views of node artifacts, and label-insensitive checks."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.policy_core import anonymity, write_json

TASKS = ['zaleplon_mpo', 'deco_hop']
NODE = 'n-' + 'a' * 12


class AnonymityTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.run_dir = Path(self.directory.name) / 'runs/TEST'
        self.labels = anonymity.labels(TASKS, held_out=['amlodipine_mpo'])
        seed = self.run_dir / 'nodes' / NODE / 'seed-0'
        write_json(seed / 'summary.json', {'tasks': [{'task': 'deco_hop', 'final_top1': 0.5}]})
        (seed / 'trajectories').mkdir(parents=True)
        (seed / 'trajectories/deco_hop.jsonl').write_text('{"smiles": "CC", "score": 0.1}\n')
        (seed / 'logs').mkdir()
        (seed / 'logs/deco_hop.log').write_bytes(b'\xff\xfe binary')

    def test_labels_follow_task_order_and_hide_held_out_names(self):
        self.assertEqual(self.labels, {'zaleplon_mpo': 'objective-A', 'deco_hop': 'objective-B',
                                       'amlodipine_mpo': anonymity.HELD_OUT_LABEL})

    def test_names_in_keys_and_text_are_labelled_at_word_boundaries(self):
        value = {'per_task_mean': {'deco_hop': 0.4, 'Zaleplon_MPO': 0.2},
                 'note': 'deco_hop stalled; see audit-seed-0-deco_hop.json; xdeco_hop is another word.'}
        self.assertEqual(anonymity.anonymize(value, self.labels), {
            'per_task_mean': {'objective-B': 0.4, 'objective-A': 0.2},
            'note': 'objective-B stalled; see audit-seed-0-objective-B.json; xdeco_hop is another word.'})

    def test_a_copy_matches_its_frozen_original_through_the_labels(self):
        frozen = {'question': 'Why does deco_hop stall?'}
        self.assertTrue(anonymity.same({'question': 'Why does objective-B stall?'}, frozen, self.labels))
        self.assertFalse(anonymity.same({'question': 'Why does objective-A stall?'}, frozen, self.labels))

    def test_node_artifacts_are_read_through_labelled_views(self):
        absolute = str(self.run_dir.resolve() / 'nodes' / NODE / 'seed-0')
        request = {'artifacts': {'evaluations': [absolute],
                                 'trajectory': f'nodes/{NODE}/seed-0/trajectories/deco_hop.jsonl',
                                 'ledger': 'policy/nodes/' + NODE + '.json',
                                 'elsewhere': f'/somewhere/else/nodes/{NODE}/seed-0/trajectories/deco_hop.jsonl'}}
        shown = anonymity.present(request, self.run_dir, self.labels)
        view = self.run_dir / 'policy/views' / NODE / 'seed-0'
        self.assertEqual(shown['artifacts']['evaluations'], [str(self.run_dir.resolve() / 'policy/views' / NODE / 'seed-0')])
        self.assertEqual(shown['artifacts']['trajectory'], f'policy/views/{NODE}/seed-0/trajectories/objective-B.jsonl')
        self.assertEqual(shown['artifacts']['ledger'], 'policy/nodes/' + NODE + '.json')
        # A path outside this run is not rewritten, though its names are labelled.
        self.assertEqual(shown['artifacts']['elsewhere'], f'/somewhere/else/nodes/{NODE}/seed-0/trajectories/objective-B.jsonl')
        self.assertNotIn('deco_hop', json.dumps(shown))
        # Small text is copied with names replaced; binary or large files are linked.
        summary = json.loads((view / 'summary.json').read_text())
        self.assertEqual(summary['tasks'][0]['task'], 'objective-B')
        self.assertEqual((view / 'trajectories/objective-B.jsonl').read_text(), '{"smiles": "CC", "score": 0.1}\n')
        log = view / 'logs/objective-B.log'
        self.assertEqual(log.stat().st_ino, (self.run_dir / 'nodes' / NODE / 'seed-0/logs/deco_hop.log').stat().st_ino)
        self.assertFalse(any('deco_hop' in path.name for path in view.rglob('*')))
        # Presenting again changes nothing.
        self.assertEqual(anonymity.present(request, self.run_dir, self.labels), shown)
        # A large text file is linked, not copied.
        big = self.run_dir / 'nodes' / NODE / 'seed-0/run.log'
        big.write_text('x' * 64)
        with mock.patch.object(anonymity, 'TEXT_LIMIT', 32):
            anonymity.present(absolute, self.run_dir, self.labels)
        self.assertEqual((view / 'run.log').stat().st_ino, big.stat().st_ino)

    def test_it_is_off_unless_the_campaign_sets_it(self):
        policy = self.run_dir / 'policy'
        self.assertFalse(anonymity.enabled(policy))
        write_json(policy / 'catalog/settings.json', {'anonymize_objectives': True})
        self.assertTrue(anonymity.enabled(policy))


if __name__ == '__main__':
    unittest.main()
