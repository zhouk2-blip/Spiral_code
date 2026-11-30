"""Curate's two modes: incremental at every close, scoped historical review on evidence only."""
import copy
import unittest
from unittest import mock

from src.protocol.policy_core import ProtocolError, agents, campaign, catalog, read_json, write_json
from src.protocol.policy_core.catalog import reviews
from tests import test_research_catalog as fixtures

STALE = 'interpretations predate changed evidence'
C = 'n-cccccccccccc'


class CurateModesTest(unittest.TestCase):
    node = fixtures.CatalogTest.node

    def setUp(self):
        fixtures.CatalogTest.setUp(self)
        # Mid-improvement, away from any gate: no Anchor attribution is due.
        self.snapshot.update(campaign_status='discovery')
        self.snapshot['lineages'] = {'L01': {'anchor': 'n-bbbbbbbbbbbb', 'children_used': 2}}
        self.node(C, 'n-aaaaaaaaaaaa', [0, 1], .55)
        write_json(self.root / 'snapshot.json', self.snapshot)
        self.store.publish(self.store.stage(self.store.build()))

    def view(self):
        return {'nodes': {p.stem: read_json(p) for p in (self.root / 'nodes').glob('*.json')},
                'clusters': {}, 'observations': {}, 'blueprints': {}, 'blueprint_history': {}, 'by_lineage': {}}

    def close(self, round_number, report=None):
        return reviews.finish_round(self.root, dict(self.snapshot, round=round_number), self.view(), report or {})

    def pending_request(self):
        pending = read_json(self.root / 'catalog/reviews/PENDING.json')
        with self.assertRaises(agents.PendingAgentDecision) as raised:
            reviews.request_review(self.root, self.snapshot, self.view())
        return pending, read_json(raised.exception.request_path), raised.exception.response_path

    def answer(self, response_path, reason='Read the scoped evidence.', **extra):
        write_json(response_path, {'reason': reason, 'base_version': self.store.current()['version'], **extra})
        return reviews.request_review(self.root, self.snapshot, self.view())

    def test_incremental_close_then_a_scoped_review_on_changed_evidence(self):
        question = {'statement': 'Does the third seed change the reading?', 'source_node_ids': [C]}
        self.assertIsNone(self.close(3, {'open_questions': [question]}), 'an ordinary close needs no review')
        self.assertEqual(len(self.store.current()['handoffs']), 1)

        self.node(C, 'n-aaaaaaaaaaaa', [0, 1, 2], .55)   # the node's evidence changes
        result = self.close(4)
        self.assertEqual(result['status'], 'review_pending')
        version = self.store.current()['version']
        _, request, response_path = self.pending_request()
        self.assertEqual((request['role'], request['payload_kind']), ('curate', 'catalog_review'))
        context = request['context']
        self.assertEqual((context['mode'], context['review_reasons'], context['catalog_version']),
                         ('historical_review', [STALE], version))
        self.assertEqual((context['review_scope']['nodes'], context['review_scope']['mechanisms']), ([C], ['m-' + C[2:]]))
        self.assertEqual(list(context['open_questions']['nodes']), [C])

        done = self.answer(response_path, coverage={'nodes': {C: {
            'status': 'inspected_unresolved', 'reason': 'Read the new seed.', 'sources': [f'policy/nodes/{C}.json'],
            'gaps': [{'kind': 'new_experiment', 'question': 'Does the Parent agree on matched seeds?',
                      'next_action': 'Replicate the Parent on seeds 1 and 2.'}]}}})
        self.assertTrue(done['workflow_completed'])
        reviewed = self.store.current()['version']
        self.assertEqual(self.store.current()['review_coverage']['nodes'][C]['status'], 'inspected_unresolved')
        # Asked once per state of the evidence: neither a retry nor later closes ask again.
        self.assertIsNone(reviews.request_review(self.root, self.snapshot, self.view()))
        self.close(4)
        self.assertEqual(self.store.current()['version'], reviewed, 'the older incremental close does not overwrite it')
        self.assertIsNone(self.close(5))
        self.node(C, 'n-aaaaaaaaaaaa', [0, 1, 2], .58)
        self.assertEqual(self.close(6)['status'], 'review_pending', 'new evidence asks again')

    def test_fixed_rounds_alone_never_call_a_reviewer(self):
        write_json(self.root / 'catalog/reviews/LAST.json', {'round': 1, 'boundary': 'discovery:discovery'})
        for round_number in (3, 4, 9, 30):
            self.assertIsNone(self.close(round_number))
            self.assertEqual(reviews.review_due(self.root, dict(self.snapshot, round=round_number))[0], [])
        self.assertFalse((self.root / 'catalog/reviews/requests').exists())
        # A human may still ask for a full review.
        self.assertEqual(reviews.review_due(self.root, self.snapshot, manual=True)[0], ['manual review'])

    def test_a_large_backlog_becomes_bounded_requests_in_turn(self):
        self.node('n-aaaaaaaaaaaa', None, [0, 1], .5)    # the root and both children become stale
        scopes = []
        with mock.patch.object(reviews, 'REVIEW_NODE_LIMIT', 1):
            self.close(4)
            for _ in range(3):
                _, request, response_path = self.pending_request()
                scope = request['context']['review_scope']
                scopes.append((scope['nodes'], scope.get('deferred')))
                self.answer(response_path)
            self.assertIsNone(reviews.request_review(self.root, self.snapshot, self.view()))
        self.assertEqual(scopes, [(['n-aaaaaaaaaaaa'], {STALE: 2}), (['n-bbbbbbbbbbbb'], {STALE: 1}), ([C], None)])
        self.assertEqual(len(list((self.root / 'catalog/reviews/completed').glob('*.json'))), 3)

    def test_planning_applies_an_answer_and_asks_for_the_next_due_request_at_once(self):
        self.node('n-aaaaaaaaaaaa', None, [0, 1], .5)
        asked = []
        with mock.patch.object(reviews, 'REVIEW_NODE_LIMIT', 1):
            self.close(4)
            for _ in range(4):
                try:
                    reviews.resolve_due(self.root, self.snapshot, self.view())
                    break
                except agents.PendingAgentDecision as pending:
                    asked.append(read_json(pending.request_path)['context']['review_scope']['nodes'])
                    write_json(pending.response_path, {'reason': 'Read the scoped evidence.',
                                                       'base_version': self.store.current()['version']})
        # Each call that applied an answer already asked for the next request.
        self.assertEqual(asked, [['n-aaaaaaaaaaaa'], ['n-bbbbbbbbbbbb'], [C]])
        self.assertIsNone(read_json(self.root / 'catalog/reviews/PENDING.json'))

    def test_only_named_evidence_conditions_trigger(self):
        def entry(nid, status, **extra):
            claims = {layer: {'status': 'undetermined'} for layer in reviews.SCIENTIFIC_LAYERS}
            claims['direct_behavior'] = {'status': status}
            return {'node_id': nid, 'mechanism_ids': ['m-1'], 'claims': claims, 'evidence_revision': nid,
                    'contribution': {}, **extra}
        release = {'entries': {'n-1': entry('n-1', 'supported'), 'n-2': entry('n-2', 'counterexample')},
                   'mechanisms': {'m-1': {}}, 'review_coverage': {'mechanisms': {'m-1': {'status': 'needs_recheck'}}}}
        cases = [(release, ['evidence conflicts across experiments with an unprocessed synthesis'])]
        processed = copy.deepcopy(release); processed['review_coverage']['mechanisms']['m-1']['status'] = 'interpreted'
        agreeing = copy.deepcopy(release); agreeing['entries']['n-2']['claims']['direct_behavior']['status'] = 'supported'
        cases += [(processed, []), (agreeing, [])]
        ambiguous = copy.deepcopy(agreeing)
        ambiguous['entries']['n-2']['contribution'] = {'target_identity_unresolved': True}
        cases.append((ambiguous, ['contribution identity is ambiguous after a merge or split']))
        for case, expected in cases:
            with mock.patch.object(reviews.CatalogStore, 'current', return_value=case):
                reasons, scope = reviews.review_due(self.root, self.snapshot)
            self.assertEqual(reasons, expected)
        self.assertEqual(scope['nodes'], ['n-2'])

    def test_invalid_reviews_are_refused_and_the_request_stays_open(self):
        self.node(C, 'n-aaaaaaaaaaaa', [0, 1, 2], .55)
        self.close(4)
        pending, request, response_path = self.pending_request()
        version = self.store.current()['version']
        refused = [
            ({'base_version': 'v-elsewhere'}, agents.AgentContractError, 'another catalog version'),
            ({'revisions': [{'node_id': 'n-000000000009', 'layer': 'direct_behavior', 'previous_status': 'undetermined',
                             'revised': {'status': 'counterexample', 'prediction': 'Entropy rises.',
                                         'observed': 'No rise.', 'baseline_type': 'code_parent',
                                         'sources': [f'policy/nodes/{C}.json'], 'reason': 'Read against a sibling.'},
                             'evidence': [f'policy/nodes/{C}.json'], 'reason': 'A sibling contradicts the reading.',
                             'conditions': []}]}, agents.AgentContractError, 'unknown nodes'),
            ({'coverage': {'nodes': {C: {'status': 'interpreted', 'reason': 'Looked.', 'sources': [f'policy/nodes/{C}.json'],
                                         'gaps': []}}}}, ProtocolError, 'current sourced interpretation'),
            ({'mechanisms': [{'mechanism_id': 'm-new', 'name': 'm-new', 'source_nodes': [C], 'reason': 'Unselected.'}]},
             ProtocolError, 'identity admission requires a search decision'),
            ({'source_hashes': {f'policy/nodes/{C}.json': '0' * 64}}, ProtocolError, 'review source changed'),
            ({'source_hashes': {'policy/absent.json': '0' * 64}}, agents.AgentContractError,
             'not a file inside the run'),
        ]
        for extra, error, message in refused:
            with self.subTest(extra=sorted(extra), message=message):
                write_json(response_path, {'reason': 'Fixture.', 'base_version': version, **extra})
                with self.assertRaisesRegex(error, message) as raised:
                    reviews.request_review(self.root, self.snapshot, self.view())
                # Every refusal names the response to correct, so it returns to Curate.
                self.assertEqual((raised.exception.role, raised.exception.response_path), ('curate', response_path))
                self.assertEqual(read_json(self.root / 'catalog/reviews/PENDING.json'), pending)
                self.assertEqual(self.store.current()['version'], version)
        write_json(response_path, {'reason': 'Fixture.', 'base_version': version})
        with mock.patch.object(reviews.CatalogStore, 'build', side_effect=catalog.LedgerChanged('ledger changed')):
            with self.assertRaises(catalog.LedgerChanged) as raised:
                reviews.request_review(self.root, self.snapshot, self.view())
        self.assertIsNone(getattr(raised.exception, 'response_path', None), 'a ledger change is retried, not returned')
        self.assertTrue(self.answer(response_path)['workflow_completed'])

    def test_saturation_is_advisory_and_curate_selects_nothing(self):
        snapshot = dict(self.snapshot, stage='research_in_depth', campaign_status='research_in_depth')
        noted = campaign.note_saturation(snapshot, {'status': 'saturated', 'reason': 'No new mechanism in two windows.'})
        self.assertEqual((noted['stage'], noted['campaign_status']), ('research_in_depth', 'research_in_depth'))
        self.assertIn('No new mechanism', noted['saturation_notice']['reason'])
        self.assertEqual(noted['lineages'], snapshot['lineages'])
        report = {'saturation': {'status': 'saturated', 'reason': 'No new mechanism in two windows.'},
                  'selected_anchor': 'n-bbbbbbbbbbbb'}
        with self.assertRaisesRegex(ProtocolError, r"unknown fields \['selected_anchor'\]"):
            agents.validate('curate', report, {'new_observations': []})


if __name__ == '__main__':
    unittest.main()
