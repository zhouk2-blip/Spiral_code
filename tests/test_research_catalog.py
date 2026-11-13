"""Catalog public boundaries: immutable releases and conditional evidence."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.protocol.policy_core import ProtocolError, write_json
from src.protocol.policy_core.catalog import CatalogStore, answered_contribution, contribution_status, check_revisit


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'policy'
        self.snapshot = {'round': 3, 'stage': 'discovery',
                         'campaign_status': 'awaiting_human_selection', 'tickets': {},
                         'settings': {'search_seeds': [0, 1, 2], 'task_ids': ['a'],
                                      'minimum_mean_effect_by_stage': {'discovery': .002, 'research_in_depth': .002}},
                         'lineages': {}}
        write_json(self.root / 'snapshot.json', self.snapshot)
        self.node('n-aaaaaaaaaaaa', None, [0], .5)
        self.node('n-bbbbbbbbbbbb', 'n-aaaaaaaaaaaa', [0, 1, 2], .6)
        self.store = CatalogStore(self.root)

    def node(self, nid, parent, seeds, score):
        n = {'node_id': nid, 'parent_id': parent, 'lineage_id': 'L01',
             'stage': 'discovery', 'code_hash': nid, 'created_at': '2026-01-01',
             'research_intent': {'mechanism': 'test principle', 'mechanism_signature': 'alias',
                                 'activation_observables': [], 'falsifier': 'no change'},
             'activation_evidence': {}, 'mechanism_result': 'confirmed',
             'anchor_eligibility': 'candidate', 'execution_status': 'ok'}
        write_json(self.root / 'nodes' / (nid + '.json'), n)
        for seed in seeds:
            write_json(self.root / 'replicas' / nid / f'seed-{seed}.json', {
                'seed': seed, 'execution_status': 'ok', 'macro_score': score,
                'per_task_scores': {'a': score}, 'oracle_receipt': {
                    'suggestion_batch_size': 10, 'budget_per_task': 300, 'total_calls': 300},
                'resource_receipt': {'task_timeout_seconds': 3600, 'node_timeout_seconds': 4500}})

    def test_complete_child_is_not_a_complete_parent_comparison(self):
        before = (self.root / 'nodes/n-bbbbbbbbbbbb.json').read_bytes()
        release = self.store.build()
        entry = release['entries']['n-bbbbbbbbbbbb']
        self.assertTrue(entry['score']['child_complete'])
        self.assertFalse(entry['score']['paired_complete'])
        self.assertEqual(entry['score']['matched_seeds'], [0])
        self.assertEqual(entry['claims']['contribution']['status'], 'undetermined')
        version = self.store.stage(release)
        self.store.publish(version)
        self.assertEqual(version, self.store.stage(self.store.build()))
        self.assertEqual(before, (self.root / 'nodes/n-bbbbbbbbbbbb.json').read_bytes())
        self.assertEqual(len(self.store.current()['entries']), 2)
        # Identical natural-language names stay ambiguous until reviewed; the
        # alias preserves lookup without merging their independent identities.
        self.assertEqual(self.store.resolve('test principle'), ['m-aaaaaaaaaaaa', 'm-bbbbbbbbbbbb'])

    def test_unchanged_sources_keep_their_digest_and_publication_reads_none(self):
        """Only a source modified since the last scan is read again; the rest keep their digest."""
        import time
        from src.protocol.policy_core import catalog as catalog_module
        first = self.store.stage(self.store.build())
        self.store.publish(first)
        marker_path = self.root / 'catalog/versions' / first / 'COMPLETE.json'
        marker = json.loads(marker_path.read_text())
        self.assertIn('sources_scanned_at_ns', marker)
        # Every fixture file predates a scan an hour from now: nothing counts as modified.
        marker['sources_scanned_at_ns'] = time.time_ns() + 3600 * 10**9
        write_json(marker_path, marker)
        ledger = {str(path) for path in self.root.rglob('*.json') if 'catalog' not in path.parts}
        with mock.patch.object(catalog_module, 'file_sha256', wraps=catalog_module.file_sha256) as read:
            release = self.store.build()
        # The ledger is still checked for concurrent change; no manifest source is re-read.
        self.assertLessEqual({str(call.args[0]) for call in read.call_args_list}, ledger)
        self.assertEqual(release['source_manifest'], self.store.load(first)['source_manifest'])
        version = self.store.stage(release)
        marker_path = self.root / 'catalog/versions' / version / 'COMPLETE.json'
        marker = json.loads(marker_path.read_text())
        marker['sources_scanned_at_ns'] = time.time_ns() + 3600 * 10**9
        write_json(marker_path, marker)
        with mock.patch.object(catalog_module, 'file_sha256', wraps=catalog_module.file_sha256) as read:
            self.store.publish(version)
        self.assertEqual(read.call_count, 0)

    def test_a_source_changed_after_its_scan_stops_publication(self):
        version = self.store.stage(self.store.build())
        write_json(self.root / 'nodes/n-bbbbbbbbbbbb.json', {'changed': True})
        with self.assertRaisesRegex(ProtocolError, 'changed after build'):
            self.store.publish(version)

    def test_source_digests_keep_their_kind_and_large_new_files_are_not_read(self):
        from src.protocol.policy_core import catalog as catalog_module
        small, large = Path(self.tmp.name) / 'small.txt', Path(self.tmp.name) / 'large.log'
        small.write_text('ab')
        large.write_text('x' * 64)
        with mock.patch.object(catalog_module, 'CONTENT_LIMIT', 16):
            self.assertEqual(catalog_module.source_digest(small), catalog_module.file_sha256(small))
            with mock.patch.object(catalog_module, 'file_sha256') as read:
                fingerprint = catalog_module.source_digest(large)
            read.assert_not_called()
            self.assertTrue(fingerprint.startswith('stat:64:'))
            # Not modified since the scan: the recorded digest stands, whatever it was.
            self.assertEqual(catalog_module.source_digest(large, 'recorded', large.stat().st_mtime_ns + 1), 'recorded')
            # Modified: a source once recorded by content is compared by content.
            self.assertEqual(catalog_module.source_digest(large, 'f' * 64, 0), catalog_module.file_sha256(large))
            large.write_text('y' * 65)
            self.assertNotEqual(catalog_module.source_digest(large, fingerprint, 0), fingerprint)

    def test_a_release_built_before_scan_records_is_bounded_by_its_build_time(self):
        from src.protocol.policy_core import catalog as catalog_module
        version = self.store.stage(self.store.build())
        write_json(self.root / 'catalog/versions' / version / 'COMPLETE.json',
                   {'sha256': json.loads((self.root / 'catalog/versions' / version / 'COMPLETE.json').read_text())['sha256'],
                    'built_at': '2026-11-01T21:45:12+00:00'})
        import datetime as dt
        built = dt.datetime(2026, 11, 1, 21, 45, 12, tzinfo=dt.timezone.utc)
        expected = int(built.timestamp()) * 10**9 - catalog_module.CLOCK_MARGIN_NS
        self.assertEqual(CatalogStore(self.root).scanned_since(version), expected)

    def reviewed(self, direction='remove', conclusion='negative'):
        self.node('n-aaaaaaaaaaaa', None, [0, 1, 2], .5)
        return {'reason': 'Read intent and paired intervention results.',
            'mechanisms': [{'mechanism_id': 'm-target', 'name': 'component',
                'aliases': ['old-component'], 'source_nodes': ['n-bbbbbbbbbbbb'],
                'family_ids': [], 'reason': 'Explicit component identity.'}],
            'assignments': {'n-bbbbbbbbbbbb': ['m-target']},
            'interpretations': {'n-bbbbbbbbbbbb': {'direction': direction,
                'claims': {layer: {'status': 'supported', 'prediction': 'Registered intervention.',
                    'observed': 'Fixture execution and paired comparison.', 'baseline_type': 'code_parent',
                    'sources': ['policy/nodes/n-bbbbbbbbbbbb.json'], 'reason': 'Read the intervention receipt.'}
                    for layer in ('execution', 'contribution')},
                'interpretation_status': 'reviewed', 'contribution': {
                    'conclusion': conclusion, 'target_mechanism_ids': ['m-target'],
                    'reason': 'Removal improves paired scores under these conditions.',
                    'required_conditions': [], 'composition': ['m-target']}}},
            'retained_compositions': {'n-aaaaaaaaaaaa': ['m-target']}}

    def test_a_contribution_target_may_be_any_reference_the_release_resolves(self):
        """A registered alias is a mechanism reference; only an unresolvable one is unknown."""
        review = self.reviewed()
        interpretation = review['interpretations']['n-bbbbbbbbbbbb']
        interpretation['contribution']['target_mechanism_ids'] = ['old-component']
        release = self.store.build(review)
        contribution = release['entries']['n-bbbbbbbbbbbb']['contribution']
        self.assertEqual(contribution['target_mechanism_ids'], ['old-component'])
        self.assertEqual(contribution['resolved_target_mechanism_ids'], ['m-target'])
        self.assertFalse(contribution['target_identity_unresolved'])
        self.assertFalse(contribution_status(release, 'm-target', 'n-aaaaaaaaaaaa')['needs_evidence'])
        interpretation['contribution']['target_mechanism_ids'] = ['no-such-reference']
        with self.assertRaisesRegex(ProtocolError, 'unknown contribution target'):
            self.store.build(review)

    def test_alias_removal_direction_and_unrelated_ablation(self):
        release = self.store.build(self.reviewed())
        self.store.publish(self.store.stage(release))
        self.assertEqual(self.store.resolve('old-component'), ['m-target'])
        result = contribution_status(release, 'm-target', 'n-aaaaaaaaaaaa')
        self.assertFalse(result['needs_evidence'])
        self.assertFalse(contribution_status(release, 'old-component', 'n-aaaaaaaaaaaa')['needs_evidence'])
        self.assertEqual(result['evidence'][0]['conclusion'], 'negative')
        self.assertEqual(result['evidence'][0]['direction'], 'remove')
        self.assertTrue(contribution_status(release, 'unrelated', 'n-aaaaaaaaaaaa')['needs_evidence'])
        self.assertEqual(release['statistics']['interventions_by_direction']['remove'], 1)
        self.assertEqual(release['statistics']['actual_anchor_changes'], 0)

    def test_an_ablation_is_redundant_only_when_every_target_is_already_answered(self):
        release = self.store.build(self.reviewed())
        self.assertEqual(answered_contribution(release, 'n-aaaaaaaaaaaa', ['m-target']), ['n-bbbbbbbbbbbb'])
        # One target without applicable evidence keeps the whole question open.
        self.assertEqual(answered_contribution(release, 'n-aaaaaaaaaaaa', ['m-target', 'unrelated']), [])
        # On another Parent the composition differs, so the answer does not apply there.
        self.assertEqual(answered_contribution(release, 'n-bbbbbbbbbbbb', ['m-target']), [])
        # An unresolved contribution stays undetermined, never answered.
        release = self.store.build(self.reviewed(conclusion='unresolved'))
        self.assertEqual(answered_contribution(release, 'n-aaaaaaaaaaaa', ['m-target']), [])

    def test_addition_and_incompatible_receipts_are_distinct_evidence(self):
        release = self.store.build(self.reviewed(direction='add', conclusion='positive'))
        self.assertEqual(contribution_status(release, 'm-target', 'n-aaaaaaaaaaaa')['evidence'][0]['direction'], 'add')
        path = self.root / 'replicas/n-bbbbbbbbbbbb/seed-1.json'
        replica = json.loads(path.read_text()); replica['oracle_receipt']['suggestion_batch_size'] = 1
        write_json(path, replica)
        compared = self.store.build()['entries']['n-bbbbbbbbbbbb']['score']
        self.assertEqual(compared['profile_mismatched_seeds'], [1])
        self.assertFalse(compared['paired_complete'])

    def test_scientific_sources_accept_search_replica_records(self):
        review = self.reviewed()
        sources = [f'policy/replicas/n-bbbbbbbbbbbb/seed-{seed}.json'
                   for seed in self.snapshot['settings']['search_seeds']]
        review['interpretations']['n-bbbbbbbbbbbb']['claims']['execution']['sources'] = sources
        release = self.store.build(review)
        for source in sources:
            self.assertIn(source, release['source_manifest'])

    def test_scientific_sources_keep_search_directories_and_exclude_other_seeds(self):
        for source, seed, accepted in (
            ('nodes/n-bbbbbbbbbbbb/seed-0/summary.json', 0, True),
            ('nodes/n-bbbbbbbbbbbb/seed-99/summary.json', 99, False),
            ('policy/replicas/n-bbbbbbbbbbbb/seed-99.json', 99, False),
        ):
            with self.subTest(source=source):
                review = self.reviewed()
                write_json(self.root.parent / source, {'seed': seed})
                review['interpretations']['n-bbbbbbbbbbbb']['claims']['execution']['sources'] = [source]
                if accepted:
                    self.assertIn(source, self.store.build(review)['source_manifest'])
                else:
                    with self.assertRaisesRegex(ProtocolError, 'confirmation evidence is excluded'):
                        self.store.build(review)

    def test_search_task_audits_are_hashed_without_rewriting_frozen_analysis(self):
        review = self.reviewed()
        sources = [f'policy/scratch/ticket/seed-{seed}-task.json'
                   for seed in self.snapshot['settings']['search_seeds']]
        for seed, source in enumerate(sources):
            write_json(self.root.parent / source, {'seed': seed, 'task': 'a'})
        # Reproduce round 50: Curate preserves the archived Analyze claims.
        node_path = self.root / 'nodes/n-bbbbbbbbbbbb.json'
        node = json.loads(node_path.read_text())
        interpretation = review['interpretations'].pop('n-bbbbbbbbbbbb')
        interpretation['claims']['execution']['sources'] = [s + '#measurements' for s in sources]
        node['activation_evidence']['evidence_interpretation'] = interpretation
        write_json(node_path, node)
        before = node_path.read_bytes()
        release = self.store.build(review)
        for source in sources:
            self.assertIn(source, release['source_manifest'])
        self.store.publish(self.store.stage(release))
        self.assertEqual(self.store.build()['version'], release['version'])
        self.assertEqual(node_path.read_bytes(), before)

    def test_task_audit_exception_preserves_seed_and_location_boundaries(self):
        for source in (
            'policy/scratch/ticket/seed-99-task.json',
            'policy/scratch/ticket/seed-20-task.json',
            'policy/scratch/seed-99/seed-0-task.json',
            'policy/scratch/ticket/seed-0-task.txt',
            'nodes/n-bbbbbbbbbbbb/seed-0-task.json',
        ):
            with self.subTest(source=source):
                write_json(self.root.parent / source, {})
                review = self.reviewed()
                review['interpretations']['n-bbbbbbbbbbbb']['claims']['execution']['sources'] = [source]
                with self.assertRaisesRegex(ProtocolError, 'confirmation evidence is excluded'):
                    self.store.build(review)
        # A friendly scratch alias must not hide a non-Search seed target.
        target = self.root.parent / 'nodes/n-bbbbbbbbbbbb/seed-99/summary.json'
        write_json(target, {})
        alias = self.root / 'scratch/ticket/seed-0-alias.json'
        alias.symlink_to(target)
        review['interpretations']['n-bbbbbbbbbbbb']['claims']['execution']['sources'] = [
            'policy/scratch/ticket/seed-0-alias.json']
        with self.assertRaisesRegex(ProtocolError, 'confirmation evidence is excluded'):
            self.store.build(review)

    def test_unexecuted_and_joint_interventions_do_not_establish_component_contribution(self):
        release = self.store.build(self.reviewed())
        entry = release['entries']['n-bbbbbbbbbbbb']
        entry['claims']['execution']['status'] = 'counterexample'
        result = contribution_status(release, 'm-target', 'n-aaaaaaaaaaaa')
        self.assertTrue(result['needs_evidence'])
        self.assertTrue(any('execution' in r for r in result['evidence'][0]['mismatches']))
        entry['claims']['execution']['status'] = 'supported'
        entry['contribution']['conclusion'] = 'interaction'
        entry['contribution']['target_mechanism_ids'] = ['m-target', 'm-aaaaaaaaaaaa']
        result = contribution_status(release, 'm-target', 'n-aaaaaaaaaaaa')
        self.assertTrue(result['needs_evidence'])
        self.assertTrue(any('joint' in r for r in result['evidence'][0]['mismatches']))

    def test_finished_tickets_are_not_a_boundary_before_round_closure(self):
        version = self.store.stage(self.store.build())
        self.snapshot['active_plan'] = {'round': self.snapshot['round'] + 1}
        self.snapshot['tickets'] = {'t1': {'status': 'completed'}}
        write_json(self.root / 'snapshot.json', self.snapshot)
        with self.assertRaisesRegex(ProtocolError, 'safe round'):
            self.store.publish(version)

    def test_incomplete_profile_and_condition_mismatch_cannot_settle_contribution(self):
        review = self.reviewed()
        (self.root / 'replicas/n-aaaaaaaaaaaa/seed-2.json').unlink()
        with self.assertRaisesRegex(ProtocolError, 'incomplete'):
            self.store.build(review)
        self.node('n-aaaaaaaaaaaa', None, [0, 1, 2], .5)
        release = self.store.build(review)
        mismatched = {'batch': 1}
        self.assertTrue(contribution_status(release, 'm-target', 'n-aaaaaaaaaaaa', mismatched)['needs_evidence'])
        release['entries']['n-bbbbbbbbbbbb']['contribution']['required_conditions'] = ['unchanged generator']
        result = contribution_status(release, 'm-target', 'n-aaaaaaaaaaaa')
        self.assertIn('required applicability conditions are not established on Anchor', result['evidence'][0]['mismatches'])

    def test_composition_controls_reuse_not_anchor_name_or_catalog_age(self):
        release = self.store.build(self.reviewed())
        release['entries']['n-new'] = {**release['entries']['n-aaaaaaaaaaaa'], 'node_id': 'n-new'}
        self.assertTrue(contribution_status(release, 'm-target', 'n-new')['needs_evidence'])
        release['retained_compositions']['n-new'] = ['m-target']
        self.assertFalse(contribution_status(release, 'm-target', 'n-new')['needs_evidence'])
        release['retained_compositions']['n-new'].append('m-interaction')
        self.assertTrue(contribution_status(release, 'm-target', 'n-new')['needs_evidence'])

    def test_failed_publication_keeps_complete_version_and_split_references(self):
        release = self.store.build(self.reviewed())
        first = self.store.stage(release); self.store.publish(first)
        split = {'reason': 'Two different principles in the legacy identity.',
            'mechanisms': [{'mechanism_id': m, 'name': m, 'aliases': [],
                'source_nodes': ['n-bbbbbbbbbbbb'], 'family_ids': [], 'reason': 'Source review.'}
                for m in ['m-one', 'm-two']],
            'assignments': {'n-bbbbbbbbbbbb': ['m-one', 'm-two']},
            'mappings': {'m-target': ['m-one', 'm-two'], 'old-component': ['m-one', 'm-two']}}
        version = self.store.stage(self.store.build(split))
        self.snapshot['tickets'] = {'busy': {'status': 'running'}}
        write_json(self.root / 'snapshot.json', self.snapshot)
        with self.assertRaisesRegex(ProtocolError, 'safe round'):
            self.store.publish(version)
        self.assertEqual(self.store.current()['version'], first)
        self.snapshot['tickets'] = {}; write_json(self.root / 'snapshot.json', self.snapshot)
        self.store.publish(version)
        self.assertEqual(self.store.resolve('m-target'), ['m-one', 'm-two'])
        self.assertEqual(self.store.resolve('n-bbbbbbbbbbbb'), ['m-one', 'm-two'])
        self.assertEqual(self.store.resolve('old-component', first), ['m-target'])
        self.assertEqual(self.store.stage(self.store.build(split)), version)
        self.store.publish(first, rollback=True)
        self.assertEqual(self.store.current()['version'], first)

    def test_revisit_is_specific_and_does_not_refute_a_family(self):
        release = self.store.build(self.reviewed())
        release['entries']['n-bbbbbbbbbbbb']['claims']['direct_behavior']['status'] = 'counterexample'
        ticket = {'parent_node_id': 'n-aaaaaaaaaaaa', 'mechanism_ids': ['unrelated']}
        check_revisit(release, ticket, {})
        ticket['mechanism_ids'] = ['m-target']
        with self.assertRaisesRegex(ProtocolError, 'specific mechanism'):
            check_revisit(release, ticket, {})
        check_revisit(release, ticket, {'revisit_rationale': 'Changed the condition implicated by the counterexample.'})

    def test_later_replica_marks_interpretation_stale_without_rewriting_it(self):
        first = self.store.build(self.reviewed()); self.store.publish(self.store.stage(first))
        original_claim = first['entries']['n-bbbbbbbbbbbb']['contribution']
        # A revised Parent replica changes the comparison, not the old agent's words.
        self.node('n-aaaaaaaaaaaa', None, [0, 1, 2], .7)
        rebuilt = self.store.build()
        self.assertTrue(rebuilt['entries']['n-bbbbbbbbbbbb']['interpretation_stale'])
        self.assertEqual(rebuilt['entries']['n-bbbbbbbbbbbb']['contribution'], original_claim)
        self.assertTrue(contribution_status(rebuilt, 'm-target', 'n-aaaaaaaaaaaa')['needs_evidence'])
        self.store.publish(self.store.stage(rebuilt))
        self.assertEqual(self.store.build()['version'], rebuilt['version'])

    def test_a_new_formula_input_is_not_new_evidence_but_a_changed_input_is(self):
        package = self.root.parent / 'nodes/n-bbbbbbbbbbbb'
        package.mkdir(parents=True)
        (package / 'optimize.py').write_text('import optimizer\n')
        first = self.store.build(self.reviewed()); self.store.publish(self.store.stage(first))
        child = 'n-bbbbbbbbbbbb'

        def build_after(previous):
            with mock.patch.object(CatalogStore, 'current', return_value=previous):
                return self.store.build()['entries'][child]

        # A release from before input-level records, built while a revision
        # covered only the node, replicas, code and Parent (until 2026-10-02).
        legacy = copy.deepcopy(first)
        for entry in legacy['entries'].values():
            del entry['interpretation_inputs']
        (package / 'requirements.in').write_text('rdkit\n')   # the bundle file the old formula never covered
        self.assertTrue(self.store.build()['entries'][child]['interpretation_stale'],
                        'after an input-level record, a first bundle file is new evidence')
        rebuilt = build_after(legacy)
        self.assertFalse(rebuilt['interpretation_stale'], 'the formula changed, not the evidence')
        self.assertIn('candidate_bundle', rebuilt['interpretation_inputs'])
        # Also when the formula change had already marked it stale, as in SPIRAL2.
        marked = copy.deepcopy(legacy)
        marked['entries'][child].update(interpretation_stale=True, evidence_revision=rebuilt['evidence_revision'])
        self.assertFalse(build_after(marked)['interpretation_stale'])
        # An input the old formula covered did change: still stale.
        self.node('n-aaaaaaaaaaaa', None, [0, 1, 2], .7)
        self.assertTrue(build_after(marked)['interpretation_stale'])
        self.node('n-aaaaaaaaaaaa', None, [0, 1, 2], .5)

        # From the record on, a changed bundle file is new evidence...
        with mock.patch.object(CatalogStore, 'current', return_value=legacy):
            self.store.publish(self.store.stage(self.store.build()))
        self.assertFalse(self.store.current()['entries'][child]['interpretation_stale'])
        (package / 'requirements.in').write_text('rdkit==2024.9\n')
        self.assertTrue(self.store.build()['entries'][child]['interpretation_stale'])
        (package / 'requirements.in').write_text('rdkit\n')
        # ...while an input a later formula adds is baselined at first sight.
        unrecorded = copy.deepcopy(self.store.current())
        del unrecorded['entries'][child]['interpretation_inputs']['parent_bundle']
        added = build_after(unrecorded)
        self.assertFalse(added['interpretation_stale'])
        self.assertEqual(added['interpretation_inputs'], self.store.current()['entries'][child]['interpretation_inputs'])
