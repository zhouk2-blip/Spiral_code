"""A campaign's per-node Curate: frozen requests, accepted patches, conflicts, findings and pins."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, agents, read_json, validate_payload, write_json
from src.protocol.policy_core import knowledge_campaign as kc
from src.protocol.policy_core import knowledge_tree as kt
from tests.test_knowledge_tree import SCENARIO

A, B, C = 'n-' + 'a' * 12, 'n-' + 'b' * 12, 'n-' + 'c' * 12


def ticket(ident, node, kind='improve', status='completed', round_number=3):
    return {'ticket_id': ident, 'round': round_number, 'kind': kind, 'status': status, 'node_id': node,
            'parent_node_id': B, 'objective': 'Replace greedy batch picks; it stalled on deco_hop.',
            'mechanism_ids': ['m-legacy']}


def node(ident, parent=None):
    return {'node_id': ident, 'parent_id': parent, 'mechanism_result': 'confirmed',
            'aggregate_score': {'complete': True, 'macro_mean': 0.6, 'per_task_mean': {'deco_hop': 0.7},
                                'paired_delta_versus_anchor': {'macro_mean': 0.01, 'by_seed': {'0': 0.01}}},
            'research_intent': {'mechanism': 'Determinantal batch selection; it helped deco_hop most.'},
            'activation_evidence': {'finding_summary': {'headline': 'Batches became more diverse.'}}}


def curation(target='m-one', **extra):
    return {'tree_decision': 'recorded', 'reason': 'A batch selection rule changed late novelty.',
            'patch': {'reason': 'Record the batch selection insight.', 'ops': [
                {'op': 'insight.add', 'insight': {
                    'id': 'i-' + target[2:] + '-diverse', 'node': target, 'statement': 'Diverse batches kept novelty.',
                    'polarity': 'supports', 'situation': 'Late proposals collapse onto few scaffolds.',
                    'scenario': 'mol-denovo-300', 'support': {'campaign': 'TEST', 'round': 3, 'node_ids': [A]}}}]},
            **extra}


class KnowledgeCampaignTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        repo = Path(self.directory.name)
        write_json(repo / 'data/benchmark_tasks.json', {'tasks': [{'slug': 'deco_hop'}]})
        write_json(repo / 'data/heldout_tasks.json', {'tasks': [{'slug': 'amlodipine_mpo'}]})
        self.policy = repo / 'runs/TEST/policy'
        write_json(self.policy / 'knowledge/settings.json', {'tree': 'knowledge/shared', 'scenario_id': 'mol-denovo-300',
                                                            'read_foreign': True, 'write': True})
        write_json(self.policy / 'knowledge/aliases.json', {'aliases': {'m-legacy': 'm-one'}})
        self.tree = kc.tree(self.policy)
        self.tree.register_scenario(SCENARIO)
        self.tree.append({'base_seq': 0, 'reason': 'Seed the tree.', 'author': {'role': 'migration', 'campaign': 'TEST'},
                          'ops': [{'op': 'node.create', 'node': {'id': 'f-allocation', 'parent': None, 'name': 'Allocation',
                                                                 'principle': 'Spend evaluations well.'}},
                                  {'op': 'node.create', 'node': {'id': 'm-one', 'parent': 'f-allocation',
                                                                 'name': 'Diverse batches', 'principle': 'Pick batches jointly.'}}]})
        self.snapshot = {'active_plan': {'round': 3}, 'settings': {'task_ids': ['deco_hop']}, 'tickets': {
            'r0003-00-improve-L01': ticket('r0003-00-improve-L01', A),
            'r0003-01-improve-L01': ticket('r0003-01-improve-L01', C),
            'r0003-02-replication-L01': ticket('r0003-02-replication-L01', B, kind='replication'),
            'r0003-03-improve-L01': ticket('r0003-03-improve-L01', None, status='running'),
            'r0002-00-improve-L01': ticket('r0002-00-improve-L01', B, round_number=2)}}
        self.view = {'nodes': {A: node(A, B), B: node(B), C: node(C, B)}}

    def answer(self, ticket_id, response):
        current = kc.open_request(self.policy, self.snapshot, self.view, self.snapshot['tickets'][ticket_id])
        write_json(Path(current['response_path']), response)
        return current

    def accept(self, ticket_id):
        return kc.accept(self.policy, self.snapshot, self.view, self.snapshot['tickets'][ticket_id])

    def test_only_recorded_research_nodes_of_the_open_round_are_due(self):
        self.assertEqual([t['ticket_id'] for t in kc.due(self.policy, self.snapshot)],
                         ['r0003-00-improve-L01', 'r0003-01-improve-L01'])
        (self.policy / 'knowledge/settings.json').unlink()
        self.assertEqual(kc.due(self.policy, self.snapshot), [])

    def test_a_request_is_frozen_and_names_no_objective(self):
        first = kc.open_request(self.policy, self.snapshot, self.view, self.snapshot['tickets']['r0003-00-improve-L01'])
        request = read_json(Path(first['request_path']))
        self.assertEqual(request['payload_kind'], 'knowledge_curation')
        text = json.dumps(request).lower()
        self.assertNotIn('deco_hop', text)
        self.assertNotIn('per_task_mean', text)
        context = request['context']
        self.assertEqual(context['node']['aggregate_score']['paired_delta_versus_parent']['macro_mean'], 0.01)
        # A legacy mechanism the ticket targeted is read at its tree node.
        self.assertEqual(list(context['tree']['cards']), ['m-one'])
        self.assertIn('`m-one` Diverse batches', context['tree']['outline'])
        # Another writer changing the tree does not rewrite the open attempt.
        self.tree.append({'base_seq': 1, 'reason': 'Unrelated.', 'author': {'role': 'curate', 'campaign': 'OTHER'},
                          'ops': [{'op': 'node.create', 'node': {'id': 'k-other', 'parent': None, 'name': 'Other',
                                                                 'principle': 'Unrelated principle.'}}]})
        again = kc.open_request(self.policy, self.snapshot, self.view, self.snapshot['tickets']['r0003-00-improve-L01'])
        self.assertEqual((again['attempt'], again['request_path']), (1, first['request_path']))

    def test_a_recorded_node_appends_its_patch_and_leaves_the_due_list(self):
        finding = {'kind': 'lesson', 'content': 'Batch diversity matters late in this lineage.',
                   'source_node_ids': [A], 'conditions': ['batch 10'], 'status': 'open'}
        self.answer('r0003-00-improve-L01', curation(findings=[finding]))
        accepted = self.accept('r0003-00-improve-L01')
        self.assertEqual((accepted['status'], accepted['decision'], accepted['seq']), ('accepted', 'recorded', 2))
        patch = self.tree.patches()[-1]
        self.assertEqual(patch['author']['ticket_id'], 'r0003-00-improve-L01')
        self.assertIn('i-one-diverse', self.tree.view()['insights'])
        self.assertEqual([t['ticket_id'] for t in kc.due(self.policy, self.snapshot)], ['r0003-01-improve-L01'])
        self.answer('r0003-01-improve-L01', {'tree_decision': 'skipped', 'reason': 'Only a pool size changed.'})
        self.assertEqual(self.accept('r0003-01-improve-L01')['decision'], 'skipped')
        report = kc.round_report(self.policy, self.snapshot)
        self.assertEqual(report['findings'], [finding])
        validate_payload('curate_report', report)
        # Accepting again changes nothing.
        self.assertEqual(self.accept('r0003-00-improve-L01')['seq'], 2)

    def test_a_refused_response_is_corrected_at_the_same_path(self):
        cases = [({**curation(), 'tree_decision': 'skipped'}, 'skipped node writes nothing'),
                 ({'tree_decision': 'recorded', 'reason': 'Recorded without any patch.'}, 'carries the tree patch'),
                 (curation(target='m-missing'), 'no active knowledge node'),
                 (curation(findings=[{'kind': 'lesson', 'content': 'Cites a stranger node.', 'source_node_ids': ['n-' + 'f' * 12],
                                      'conditions': [], 'status': 'open'}]), 'unknown experiment node')]
        for response, message in cases:
            current = self.answer('r0003-00-improve-L01', response)
            with self.subTest(message=message), self.assertRaisesRegex(kc.CurationRefused, message) as caught:
                self.accept('r0003-00-improve-L01')
            self.assertEqual(str(caught.exception.response_path), current['response_path'])
        named = curation()
        named['patch']['ops'][0]['insight']['statement'] = 'It helped Deco_Hop.'
        self.answer('r0003-00-improve-L01', named)
        with self.assertRaises(kc.CurationRefused) as caught:
            self.accept('r0003-00-improve-L01')
        self.assertNotIn('deco_hop', str(caught.exception).lower())

    def test_a_conflicting_patch_opens_a_fresh_attempt_on_the_current_tree(self):
        revise = lambda recipe: {'tree_decision': 'recorded', 'reason': 'A better structural recipe was found.',
                                 'patch': {'reason': 'Improve the recipe.', 'ops': [
                                     {'op': 'node.revise', 'id': 'm-one', 'fields': {'recipe': recipe}}]}}
        self.answer('r0003-00-improve-L01', revise('Select by determinant.'))
        self.answer('r0003-01-improve-L01', revise('Select by greedy coverage.'))
        self.accept('r0003-00-improve-L01')
        with self.assertRaises(kc.CurationRefused) as caught:
            self.accept('r0003-01-improve-L01')
        current = kc.record(self.policy, 'r0003-01-improve-L01')
        self.assertEqual((current['attempt'], current['status']), (2, 'pending'))
        self.assertEqual(str(caught.exception.response_path), current['response_path'])
        request = read_json(Path(current['request_path']))
        self.assertIn('Another writer', request['note'])
        self.assertEqual(request['context']['tree']['base_seq'], 2)
        write_json(Path(current['response_path']), revise('Select by greedy coverage after the determinant pick.'))
        self.assertEqual(self.accept('r0003-01-improve-L01')['seq'], 3)

    def test_a_read_only_campaign_cannot_record(self):
        write_json(self.policy / 'knowledge/settings.json', {'tree': 'knowledge/shared', 'scenario_id': 'mol-denovo-300',
                                                            'read_foreign': True, 'write': False})
        self.answer('r0003-00-improve-L01', curation())
        with self.assertRaisesRegex(kc.CurationRefused, 'does not write'):
            self.accept('r0003-00-improve-L01')

    def test_an_unanswered_attempt_is_pending(self):
        kc.open_request(self.policy, self.snapshot, self.view, self.snapshot['tickets']['r0003-00-improve-L01'])
        with self.assertRaises(agents.PendingAgentDecision):
            self.accept('r0003-00-improve-L01')

    def test_a_round_pins_its_sequence_once_and_settings_are_closed(self):
        self.assertEqual(kc.pin_round(self.policy, 4), 1)
        self.answer('r0003-00-improve-L01', curation())
        self.accept('r0003-00-improve-L01')
        self.assertEqual((kc.pin_round(self.policy, 4), kc.pinned(self.policy, 4), kc.pinned(self.policy, 5)), (1, 1, None))
        write_json(self.policy / 'knowledge/settings.json', {'tree': 'knowledge/shared'})
        with self.assertRaisesRegex(ProtocolError, 'exactly the fields'):
            kc.settings(self.policy)

    def test_a_knowledge_basis_names_live_tree_objects(self):
        self.answer('r0003-00-improve-L01', curation())
        self.accept('r0003-00-improve-L01')
        kc.check_basis(self.policy, {'node_ids': ['m-legacy'], 'insight_ids': ['i-one-diverse'],
                                     'how_used': 'Adapts the joint batch selection to a new pool.'})
        for basis, message in (({'how_used': 'Names nothing it drew on at all.'}, 'at least one'),
                               ({'node_ids': ['k-missing'], 'how_used': 'Names a node that is absent.'}, 'no active knowledge node'),
                               ({'insight_ids': ['i-missing'], 'how_used': 'Names an insight that is absent.'}, 'no active insight')):
            with self.subTest(message=message), self.assertRaisesRegex(ProtocolError, message):
                kc.check_basis(self.policy, basis)
        (self.policy / 'knowledge/settings.json').unlink()
        with self.assertRaisesRegex(ProtocolError, 'has none'):
            kc.check_basis(self.policy, {'node_ids': ['m-one'], 'how_used': 'A campaign without a tree.'})

    def test_a_planned_position_must_anchor_to_the_tree(self):
        """Where the recording standard reaches planning.

        Curate keeps local tuning and element filters out of the tree, so a
        position that cannot name a tree object it builds on is not a research
        position - and no prose is pattern-matched to decide that.
        """
        self.answer('r0003-00-improve-L01', curation())
        self.accept('r0003-00-improve-L01')
        anchored = {'objective': 'Vary the batch pool.',
                    'knowledge_basis': {'node_ids': ['m-legacy'],
                                        'how_used': 'Adapts the joint batch selection to a new pool.'}}
        kc.require_basis(self.policy, anchored, label='portfolio position 1')
        with self.assertRaisesRegex(ProtocolError, 'no knowledge_basis'):
            kc.require_basis(self.policy, {'objective': 'Remove the sulfur rejection.'},
                             label='portfolio position 2')
        # A basis that names a dead object is still refused, by check_basis.
        with self.assertRaisesRegex(ProtocolError, 'no active knowledge node'):
            kc.require_basis(self.policy, {'knowledge_basis': {'node_ids': ['k-missing'],
                                                               'how_used': 'Names an absent node.'}},
                             label='portfolio position 3')
        # An empty tree has nothing to cite, so planning must not deadlock on it.
        empty = self.policy.parent.parent / 'EMPTY/policy'
        write_json(empty / 'knowledge/settings.json',
                   {'tree': 'knowledge/fresh', 'scenario_id': 'mol-denovo-300',
                    'read_foreign': True, 'write': True})
        kc.tree(empty).register_scenario(SCENARIO)
        kc.require_basis(empty, {'objective': 'The first position of a fresh campaign.'},
                         label='portfolio position 4')
        # A campaign with no tree plans exactly as it did before.
        (self.policy / 'knowledge/settings.json').unlink()
        kc.require_basis(self.policy, {'objective': 'No tree here.'}, label='portfolio position 5')

    def test_readers_see_the_pinned_tree_their_role_needs(self):
        self.answer('r0003-00-improve-L01', curation())
        self.accept('r0003-00-improve-L01')
        entries = {B: {'mechanism_ids': ['m-legacy']}}
        planning = kc.reader_context(self.policy, {'round': 3}, {}, 'search_policy', entries)
        self.assertIn('`m-one` Diverse batches', planning['outline'])
        # The legacy experiment reaches its tree node through the alias, the curated one through its patch.
        self.assertEqual(planning['tried_here'], {'m-one': [A, B]})
        self.assertEqual(planning['seq'], 2, 'no pin yet: the latest tree')
        kc.pin_round(self.policy, 4)
        self.tree.append({'base_seq': 2, 'reason': 'A later writer.', 'author': {'role': 'curate', 'campaign': 'OTHER'},
                          'ops': [{'op': 'node.create', 'node': {'id': 'k-later', 'parent': None, 'name': 'Later',
                                                                 'principle': 'Written after the pin.'}}]})
        self.assertNotIn('k-later', kc.reader_context(self.policy, {'round': 3}, {}, 'search_policy', {})['outline'])
        cards = kc.reader_context(self.policy, {}, self.snapshot['tickets']['r0003-01-improve-L01'], 'improve', {})
        self.assertEqual(list(cards['cards']), ['m-one'])
        self.assertIsNone(kc.reader_context(self.policy, {}, {}, 'analyze', {}))

    def test_a_campaign_that_reads_no_foreign_insights_sees_only_its_own(self):
        foreign = curation(target='m-one')
        foreign['patch']['ops'][0]['insight'].update(id='i-foreign', support={'campaign': 'OTHER', 'node_ids': []})
        self.tree.append({'base_seq': 1, 'reason': 'Another campaign learned this.', 'author': {'role': 'curate', 'campaign': 'OTHER'},
                          'ops': foreign['patch']['ops']})
        ticket = self.snapshot['tickets']['r0003-00-improve-L01']
        self.assertIn('i-foreign', kc.reader_context(self.policy, {}, ticket, 'improve', {})['cards']['m-one'])
        write_json(self.policy / 'knowledge/settings.json', {'tree': 'knowledge/shared', 'scenario_id': 'mol-denovo-300',
                                                            'read_foreign': False, 'write': True})
        self.assertNotIn('i-foreign', kc.reader_context(self.policy, {}, ticket, 'improve', {})['cards']['m-one'])

    def test_the_tree_may_stand_in_for_a_review_but_never_for_an_external_source(self):
        from src.protocol.policy_core import literature
        depth = {'stage': 'research_in_depth', 'role': 'improve'}
        basis = {'knowledge_basis': {'node_ids': ['m-one'], 'how_used': 'Adapts the tree mechanism here.'}}
        self.assertTrue(literature.review_required({'method_change': {'scope': 'component'}}, depth))
        self.assertFalse(literature.review_required({'method_change': {'scope': 'component'}, **basis}, depth))
        self.assertFalse(literature.review_required({}, {**depth, 'require_literature_review': True, **basis}))
        self.assertTrue(literature.review_required({'new_assets': ['model'], **basis}, depth))
        self.assertTrue(literature.review_required(basis, {**depth, 'literature_basis': {'review_ref': 'r', 'method': 'm'}}))
        self.assertFalse(literature.review_required({}, depth))

    def test_node_mode_answers_with_a_knowledge_curation(self):
        self.assertEqual(agents.payload_kind('curate', {'mode': 'node'}), 'knowledge_curation')
        self.assertEqual(agents.payload_kind('curate', {}), 'curate_report')
        with self.assertRaisesRegex(ProtocolError, 'unknown fields'):
            agents.validate('curate', {**curation(), 'selected_anchor': A}, {'mode': 'node'})


if __name__ == '__main__':
    unittest.main()
