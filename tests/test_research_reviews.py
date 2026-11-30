"""Catalog handshakes, frozen versions, context limits and round recovery."""
import copy
import json
import unittest
from pathlib import Path
from unittest import mock

from src.protocol.policy_core import agents, canonical_hash, read_json, write_json
from src.protocol.policy_core import contexts
from src.protocol.policy_core.catalog import reviews
from src.protocol.policy_core import file_sha256
from tests import test_research_catalog as fixtures
from tests import fixtures as agent_fixtures


class ReviewContextTest(unittest.TestCase):
    node = fixtures.CatalogTest.node

    def setUp(self):
        fixtures.CatalogTest.setUp(self)
        self.snapshot['settings'].update(finetune_max_children=24, finetune_wave_size=4)
        # At the human gate this Anchor's component attribution is unread: evidence that calls for review.
        self.snapshot['lineages'] = {'L01': {'anchor': 'n-bbbbbbbbbbbb', 'children_used': 1}}
        write_json(self.root / 'snapshot.json', self.snapshot)
        self.store.publish(self.store.stage(self.store.build()))
        self.view = {'nodes': {p.stem: read_json(p) for p in (self.root / 'nodes').glob('*.json')},
                     'clusters': {}, 'observations': {}, 'blueprints': {}, 'blueprint_history': {}, 'by_lineage': {}}

    def test_pending_review_resumes_without_a_slot_and_is_idempotent(self):
        before = (self.root / 'snapshot.json').read_bytes()
        version = reviews.pin_round(self.root, 4)
        for attempt in range(2):
            with self.assertRaises(agents.PendingAgentDecision) as raised:
                reviews.request_review(self.root, self.snapshot, self.view)
            if attempt == 0:
                request = raised.exception.request_path
            self.assertEqual(request, raised.exception.request_path)
        response = {'reason': 'All entries indexed; insufficient semantics remain explicitly pending.', 'base_version': version}
        write_json(raised.exception.response_path, response)
        result = reviews.request_review(self.root, self.snapshot, self.view)
        self.assertNotEqual(result['version'], version)
        self.assertIsNone(reviews.request_review(self.root, self.snapshot, self.view))
        self.assertEqual(reviews.pin_round(self.root, 4), version)
        self.assertEqual((self.root / 'snapshot.json').read_bytes(), before)
        self.assertFalse((self.root / '.slots').exists())

    def test_incremental_handoffs_periodic_and_stage_boundary(self):
        report = {'open_questions': [{'question': 'Does correlation help?', 'source_node_ids': ['n-bbbbbbbbbbbb']}],
                  'lessons': [{'finding': 'Complete Child seeds do not supply missing Parent seeds.', 'source_node_ids': ['n-bbbbbbbbbbbb']}],
                  'removable_mechanisms': []}
        result = reviews.finish_round(self.root, self.snapshot, self.view, report)
        self.assertEqual(result['status'], 'review_pending')
        current = self.store.current(); self.assertEqual(len(current['handoffs']), 2)
        reviews.finish_round(self.root, self.snapshot, self.view, report)
        self.assertEqual(self.store.current()['version'], current['version'])
        self.assertEqual(reviews.review_due(self.root, self.snapshot)[0], ['Anchor component attribution needs review'])
        # Elapsed rounds alone never call a semantic reviewer.
        snap = copy.deepcopy(self.snapshot); snap.update(round=9, campaign_status='discovery')
        write_json(self.root / 'catalog/reviews/LAST.json', {'round': 3, 'boundary': 'discovery:awaiting_human_selection'})
        self.assertEqual(reviews.review_due(self.root, snap)[0], [])

    def test_frozen_catalog_fragment_pin_survives_close_publication_and_retry(self):
        version = self.store.current()['version']
        source = self.root / 'catalog/versions' / version / 'catalog.json'
        citation = str(source.relative_to(self.root.parent)) + '#mechanisms/m-bbbbbbbbbbbb'
        report = {'cluster_updates': [], 'saturation': {'status': 'open', 'reason': 'Fixture only.'},
                  'catalog_review': {'reason': 'Read an immutable catalog fragment.',
                                     'base_version': version,
                                     'source_hashes': {citation: file_sha256(source)}}}
        original = copy.deepcopy(report)
        agents.validate('curate', report, agents.context_for('curate'), sources_root=self.root.parent)
        reviews.finish_round(self.root, self.snapshot, self.view, report)
        published = self.store.current()['version']
        reviews.finish_round(self.root, self.snapshot, self.view, report)
        self.assertEqual(self.store.current()['version'], published)
        self.assertEqual(report, original)
        self.assertEqual(file_sha256(source), report['catalog_review']['source_hashes'][citation])
        frozen = self.root / 'catalog/curate' / (canonical_hash(report) + '.json')
        self.assertEqual(read_json(frozen), original)

    def test_review_recovers_after_publication_before_completion_marker(self):
        with self.assertRaises(agents.PendingAgentDecision) as raised:
            reviews.request_review(self.root, self.snapshot, self.view)
        request = raised.exception.request_path
        write_json(raised.exception.response_path, {
            'reason': 'Reviewed existing evidence.', 'base_version': self.store.current()['version']})
        original_write = reviews.write_json
        def interrupted(path, value):
            if path.name == 'LAST.json':
                raise RuntimeError('interrupted after publication')
            return original_write(path, value)
        with mock.patch.object(reviews, 'write_json', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'after publication'):
                reviews.request_review(self.root, self.snapshot, self.view)
        published = self.store.current()['version']
        result = reviews.request_review(self.root, self.snapshot, self.view)
        self.assertEqual(result['version'], published)
        self.assertEqual(list((self.root / 'catalog/reviews/requests').glob('*.json')), [request])
        self.assertIsNone(read_json(self.root / 'catalog/reviews/PENDING.json'))
        self.assertIsNone(reviews.request_review(self.root, self.snapshot, self.view))

    def test_incremental_ingestion_preserves_explicit_handoffs_and_curate_source(self):
        inherited = {'kind': 'open_questions', 'content': 'Earlier question',
                     'status': 'open', 'source_node_ids': ['n-bbbbbbbbbbbb'],
                     'source': {'path': 'policy/nodes/n-bbbbbbbbbbbb.json'}}
        for handoffs in ({}, {'h-existing': inherited}):
            with self.subTest(handoffs=handoffs):
                report = {'catalog_review': {'reason': 'Incremental review.', 'handoffs': handoffs},
                          'open_questions': [{'statement': 'Does correlation help?',
                                              'source_node_ids': ['n-bbbbbbbbbbbb']}]}
                original = copy.deepcopy(report)
                source = 'policy/catalog/curate/' + canonical_hash(original) + '.json'
                reviews.finish_round(self.root, self.snapshot, self.view, report)
                self.assertEqual(report, original)
                self.assertEqual(read_json(self.root.parent / source), original)
                current = self.store.current()
                self.assertIn(source, current['source_manifest'])
                for key, value in handoffs.items():
                    self.assertEqual(current['handoffs'][key], value)
                generated = [item for item in current['handoffs'].values()
                             if item['source'].get('path') == source]
                self.assertEqual(len(generated), 1)
                reviews.finish_round(self.root, self.snapshot, self.view, report)
                self.assertEqual(self.store.current()['version'], current['version'])

    def test_round_roles_keep_the_pin_when_current_catalog_changes(self):
        pinned = reviews.pin_round(self.root, 4)
        self.store.publish(self.store.stage(self.store.build({'reason': 'Later maintenance review.'})))
        self.snapshot['active_plan'] = {'round': 4}
        for role, raw in (('curate', {}), ('search_policy', {'mode': 'anchor_selection'})):
            context = contexts.compact_context(role, raw, self.root, self.snapshot, view=self.view)
            self.assertEqual(context['catalog']['version'], pinned)
        review = contexts.compact_context('curate', {'mode': 'historical_review'}, self.root, self.snapshot, view=self.view)
        self.assertEqual(review['catalog']['version'], self.store.current()['version'])
        self.assertIn('classification_index', review)

    def test_repeated_ingestion_preserves_the_later_semantic_review(self):
        original = {'open_questions': [{'statement': 'Does the residual help?',
                     'source_node_ids': ['n-bbbbbbbbbbbb'], 'status': 'open'}]}
        result = reviews.finish_round(self.root, self.snapshot, self.view, original)
        current = self.store.current()
        key = next(iter(current['handoffs']))
        resolved = copy.deepcopy(current['handoffs'][key]); resolved['status'] = 'addressed'
        write_json(Path(result['response']), {'reason': 'Later evidence addresses this question.',
            'base_version': current['version'], 'handoffs': {key: resolved}})
        reviews.request_review(self.root, self.snapshot, self.view)
        reviewed = self.store.current()['version']
        reviews.finish_round(self.root, self.snapshot, self.view, original)
        self.assertEqual(self.store.current()['version'], reviewed)
        self.assertEqual(self.store.current()['handoffs'][key]['status'], 'addressed')

    def test_context_is_bounded_and_bound_parallel_intents_remain_visible(self):
        ticket = {'ticket_id': 't1', 'lineage_id': 'L01', 'parent_node_id': 'n-aaaaaaaaaaaa', 'catalog_version': self.store.current()['version']}
        self.snapshot['tickets'] = {'t2': {**ticket, 'ticket_id': 't2', 'status': 'running',
            'research_intent': {'mechanism': 'Remove the residual.', 'mechanism_signature': 'residual', 'falsifier': 'No changed draws.'}}}
        raw = {'evidence_view': self.view}
        a = contexts.compact_context('improve', raw, self.root, self.snapshot, ticket, self.view)
        huge = copy.deepcopy(self.view)
        for i in range(30):
            huge['nodes'][f'n-{i:012x}'] = {'node_id': f'n-{i:012x}', 'activation_evidence': {'implementation_receipt': 'audit' * 100000}}
        b = contexts.compact_context('improve', {'evidence_view': huge}, self.root, self.snapshot, ticket, huge)
        self.assertEqual(a['evidence_view']['nodes'], b['evidence_view']['nodes'])
        self.assertLess(len(json.dumps(b)) - len(json.dumps(a)), 1500)
        self.assertEqual(b['pending_intents'][0]['ticket_id'], 't2')
        self.assertEqual(b['parent_intent'], self.view['nodes']['n-aaaaaaaaaaaa']['research_intent'])
        self.assertIn('n-00000000001d', b['evidence_index']['known_node_ids'])

    def test_a_design_role_gets_no_handle_on_a_store_that_names_the_objectives(self):
        """The labelling is worthless if the request points back at the raw stores."""
        from src.protocol.policy_core import anonymity
        write_json(self.root / 'catalog/settings.json', {'anonymize_objectives': True})
        ticket = {'ticket_id': 't1', 'lineage_id': 'L01', 'parent_node_id': 'n-aaaaaaaaaaaa',
                  'catalog_version': self.store.current()['version']}
        raw = {'evidence_view': self.view}

        judge = contexts.compact_context('analyze', raw, self.root, self.snapshot, ticket, self.view)
        design = contexts.compact_context('improve', raw, self.root, self.snapshot, ticket, self.view)

        for key in contexts.WITHHELD_FROM_DESIGN:
            with self.subTest(key=key):
                self.assertIn(key, judge['evidence_index'], 'a judging role still reads the stores')
                self.assertNotIn(key, design['evidence_index'])
        self.assertTrue(design['evidence_index']['published_path_template']
                        .endswith('policy/views/{node_id}'))
        self.assertIn('not readable from here', design['evidence_index']['when_to_read'])
        # The catalog stays reachable, as an anonymized copy rather than the original.
        for holder, key in ((design['catalog'], 'detail_path'),
                            (design['evidence_index'], 'catalog_path')):
            with self.subTest(key=key):
                served, original = holder[key], judge['catalog' if key == 'detail_path' else 'evidence_index'][key]
                self.assertNotEqual(served, original)
                self.assertIn('policy/views/_store', served)
                self.assertTrue(Path(served).is_file())
                self.assertNotIn('deco_hop', Path(served).read_text())
        # A campaign with anonymity off is pointed at the stores exactly as before.
        write_json(self.root / 'catalog/settings.json', {'anonymize_objectives': False})
        plain = contexts.compact_context('improve', raw, self.root, self.snapshot, ticket, self.view)
        self.assertEqual(plain['evidence_index'], judge['evidence_index'])
        self.assertFalse(anonymity.enabled(self.root))

    def test_a_single_phase_brief_narrows_only_the_roles_that_write_the_code(self):
        """``single_phase`` is the ticket's property; the brief is its reader's.

        Analyze reads the same ticket after the code has run and must judge it
        on the whole evidence, so the brief's narrowing must not reach it -
        otherwise it re-reads the archive itself.
        """
        base = {'ticket_id': 't1', 'lineage_id': 'L01', 'parent_node_id': 'n-aaaaaaaaaaaa',
                'catalog_version': self.store.current()['version']}
        brief = {**base, 'single_phase': True}
        governed = ('evidence_view', 'handoff', 'catalog', 'research_state')
        raw = {'evidence_view': self.view}

        def built(role, ticket):
            return contexts.compact_context(role, raw, self.root, self.snapshot, ticket, self.view)

        for role in ('analyze', 'curate'):
            with self.subTest(role=role):
                whole, briefed = built(role, base), built(role, brief)
                for field in governed:
                    self.assertEqual(whole.get(field), briefed.get(field))
                self.assertIn('coverage', briefed['catalog'])
        self.assertIn('coverage', built('improve', base)['catalog'])
        self.assertNotIn('coverage', built('improve', brief)['catalog'])

    def test_handoff_status_update_keeps_the_same_question_identity(self):
        item = {'statement': 'Does the residual affect choices?', 'source_node_ids': ['n-bbbbbbbbbbbb'],
                'conditions': ['same Parent'], 'status': 'open'}
        reviews.finish_round(self.root, self.snapshot, self.view, {'open_questions': [item]})
        first = self.store.current()['handoffs']; key = next(iter(first))
        reviews.finish_round(self.root, self.snapshot, self.view, {'open_questions': [{**item, 'status': 'addressed'}]})
        latest = self.store.current()['handoffs']
        self.assertEqual(set(latest), {key})
        self.assertEqual(latest[key]['status'], 'addressed')
        self.assertIn(latest[key]['source']['path'], self.store.current()['source_manifest'])

