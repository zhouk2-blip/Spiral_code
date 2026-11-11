"""Objective anonymity: labels, text and keys, views of node artifacts, and label-insensitive checks."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.protocol.policy_core import anonymity, write_json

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
        """Each Objective also answers to its own name written differently."""
        self.assertEqual(self.labels, {
            'zaleplon_mpo': 'objective-A', 'zaleplon-mpo': 'objective-A',
            'zaleplonmpo': 'objective-A', 'zaleplon mpo': 'objective-A',
            'deco_hop': 'objective-B', 'deco-hop': 'objective-B',
            'decohop': 'objective-B', 'deco hop': 'objective-B',
            'amlodipine_mpo': anonymity.HELD_OUT_LABEL, 'amlodipine-mpo': anonymity.HELD_OUT_LABEL,
            'amlodipinempo': anonymity.HELD_OUT_LABEL, 'amlodipine mpo': anonymity.HELD_OUT_LABEL})

    def test_a_separator_is_not_a_disguise(self):
        labels = anonymity.labels(['median_2', 'drd2_docking'])
        for written in ('median_2', 'median-2', 'median2', 'median 2'):
            with self.subTest(written=written):
                self.assertEqual(anonymity.text(f'cell {written} fell', labels), 'cell objective-A fell')
        self.assertEqual(anonymity.text('drd2-docking seed 1', labels), 'objective-B seed 1')

    def test_a_part_of_a_slug_is_labelled_only_where_the_benchmark_says_so(self):
        """``median`` is a statistic and ``hop`` is a chemical move; ``drd2`` is an Objective.

        Only a person can tell those apart, so the distinction is declared in
        the benchmark description rather than guessed from the slug.
        """
        plain = anonymity.labels(['median_2', 'drd2_docking', 'deco_hop'])
        declared = anonymity.labels(['median_2', 'drd2_docking', 'deco_hop'],
                                    aliases={'drd2_docking': ['drd2', 'docking']})
        for prose in ('the median of the paired deltas is 0.0041',
                      'median percentile 0.8164, quartiles 0.75/0.83',
                      'scaffold hop and ring-size hop',
                      'a decoy-rich pool'):
            with self.subTest(prose=prose):
                self.assertEqual(anonymity.text(prose, plain), prose)
                self.assertEqual(anonymity.text(prose, declared), prose)
        # What the leak actually looked like: a bare stem beside a labelled slug.
        measured = 'objective-B seed 0 (-0.24) and drd2 seed 1 (+0.15)'
        self.assertEqual(anonymity.text(measured, plain), measured)
        self.assertEqual(anonymity.text(measured, declared),
                         'objective-B seed 0 (-0.24) and objective-B seed 1 (+0.15)')

    def test_an_excerpt_that_cut_through_a_name_still_hides_it(self):
        """``excerpt`` cuts at a character count, which can land inside a slug."""
        from src.protocol.policy_core.catalog import excerpt
        cut = excerpt('3 exactly zero (deco_hop' + 'x' * 1200, limit=24)
        self.assertTrue(cut.endswith(anonymity.TRUNCATION_MARK))
        self.assertEqual(anonymity.text(cut, self.labels),
                         '3 exactly zero (objective-B' + anonymity.TRUNCATION_MARK)
        # A whole word before the marker is not a name and is left alone.
        intact = 'the paired delta' + anonymity.TRUNCATION_MARK
        self.assertEqual(anonymity.text(intact, self.labels), intact)

    def test_the_audit_names_what_survived(self):
        self.assertEqual(anonymity.audit({'note': 'deco_hop and Zaleplon-MPO'}, self.labels),
                         ['deco_hop', 'zaleplon-mpo'])
        self.assertEqual(anonymity.audit({'note': 'objective-A and objective-B'}, self.labels), [])
        self.assertEqual(anonymity.audit(anonymity.anonymize(
            {'note': 'deco_hop and Zaleplon-MPO'}, self.labels), self.labels), [])

    def test_structured_evidence_is_anonymized_whatever_its_size_and_then_cached(self):
        """A run log stays linked; a catalog does not, because the names are what it holds."""
        store = self.run_dir / 'policy/catalog/versions/v-1/catalog.json'
        store.parent.mkdir(parents=True)
        store.write_text(json.dumps({'evidence': [{'task': 'deco_hop'}] * 60000}))
        self.assertGreater(store.stat().st_size, anonymity.TEXT_LIMIT)

        relative = anonymity.file_view(self.run_dir, store.relative_to(self.run_dir), self.labels)
        target = self.run_dir / relative
        self.assertEqual(relative, 'policy/views/_store/policy/catalog/versions/v-1/catalog.json')
        self.assertNotIn('deco_hop', target.read_text())
        self.assertEqual(json.loads(target.read_text())['evidence'][0], {'task': 'objective-B'})
        # It is a copy, not a link to the original.
        self.assertNotEqual(target.stat().st_ino, store.stat().st_ino)
        # A second pass over an unchanged source rewrites nothing.
        before = target.stat().st_mtime_ns
        anonymity.file_view(self.run_dir, store.relative_to(self.run_dir), self.labels)
        self.assertEqual(target.stat().st_mtime_ns, before)
        # A republished source is read again, and an identical one is not: the
        # freshness check decides whether to look, the copy whether to write.
        os.utime(store, (store.stat().st_atime, store.stat().st_mtime + 10))
        anonymity.file_view(self.run_dir, store.relative_to(self.run_dir), self.labels)
        self.assertEqual(target.stat().st_mtime_ns, before, 'rewrote identical content')
        store.write_text(json.dumps({'evidence': [{'task': 'zaleplon_mpo'}] * 60000}))
        anonymity.file_view(self.run_dir, store.relative_to(self.run_dir), self.labels)
        self.assertEqual(json.loads(target.read_text())['evidence'][0], {'task': 'objective-A'})

    def test_a_leaked_name_stops_the_request_being_written(self):
        """The audit is a refusal, not a warning: a stopped round beats a task-aware optimizer."""
        from src.protocol import graph_policy as gp
        from src.protocol.policy_core import ProtocolError
        with self.assertRaisesRegex(ProtocolError, "still names \\['deco_hop'\\]"):
            gp._refuse_leaked_objectives({'note': 'deco_hop stalled'}, self.labels, 'the test brief')
        gp._refuse_leaked_objectives({'note': 'objective-B stalled'}, self.labels, 'the test brief')

    def test_the_benchmark_files_declare_the_aliases(self):
        repo = Path(self.directory.name)
        write_json(repo / 'data/benchmark_tasks.json', {'tasks': [
            {'slug': 'drd2_docking', 'aliases': ['drd2', 'docking']}, {'slug': 'median_2'}]})
        write_json(repo / 'data/heldout_tasks.json', {'tasks': [
            {'slug': 'amlodipine_mpo', 'aliases': ['amlodipine']}]})
        mapping = anonymity.for_campaign(
            repo / 'runs/TEST/policy', {'settings': {'task_ids': ['drd2_docking', 'median_2']}})
        self.assertEqual(mapping['drd2'], 'objective-A')
        self.assertEqual(mapping['docking'], 'objective-A')
        self.assertEqual(mapping['amlodipine'], anonymity.HELD_OUT_LABEL)
        self.assertNotIn('median', mapping)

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
