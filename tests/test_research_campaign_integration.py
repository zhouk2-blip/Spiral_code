"""End-to-end managed research in a temporary campaign, with fake evaluations."""
import unittest
from pathlib import Path
from unittest import mock

from src.protocol import graph_policy
from src.protocol.policy_core import ProtocolError, agents, catalog, contexts, read_json, transactions, write_json
from src.protocol.policy_core.catalog import CatalogStore
from src.protocol.policy_core.research import ResearchStore
from tests import test_campaign_end_to_end as fixture
from tests.test_research_process import goal, approach


class ManagedCampaignTest(unittest.TestCase):
    def setUp(self):
        self.h = fixture.EndToEndCampaignTest(); self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.original_decide = self.h.decide
        self.h.decide = self.decide
        self.h.answer_requests = self.answer_requests

    def answer_requests(self):
        count = 0
        for folder in [self.h.paths.root / 'requests', self.h.paths.root / 'catalog/reviews/requests']:
            for path in sorted(folder.glob('*.json')):
                req = read_json(path); dest = Path(req['response_path'])
                if req['role'] not in {'curate', 'search_policy'}:
                    continue
                if not dest.is_file():
                    write_json(dest, self.decide(req['role'], req['context'])); count += 1
        return count

    def decide(self, role, context):
        if context.get('mode') == 'historical_review':
            return {'reason': 'Fixture review leaves scientific interpretation unresolved.',
                    'base_version': context['catalog_version']}
        payload = self.original_decide(role, context)
        if role == 'curate' and context.get('catalog', {}).get('version'):
            payload['cluster_updates'] = []
            payload['lessons'] = [{'statement': 'A matched control remains necessary.',
                'source_node_ids': [o['node_id'] for o in context['new_observations']],
                'conditions': ['fixed profile'], 'status': 'open'}]
        if (role == 'search_policy' and not agents.selecting_anchor(role, context)
                and context.get('catalog', {}).get('version')):
            anchor = context['current_anchor']; version = context['catalog']['version']
            updates = {'review': {'decision': 'continue', 'reason': 'Complete the explicitly scoped comparison.'}}
            if not context['research_state']['goals']:
                g = goal(); g['sources'] = [anchor]
                a = approach(); a['sources'] = [anchor]
                updates.update(goals=[g], approaches=[a])
            payload['research_updates'] = updates
            for index, ticket in enumerate(payload['portfolio']):
                ticket.update(goal_id='g-main', approach_id='a-one', question='Which allocation behavior limits this Parent?',
                    mechanism_ids=[f'm-fixture-{index}'], source_node_ids=[anchor], conditions=['fixed profile'],
                    rationale=payload['policy_summary'], catalog_version=version)
        return payload

    def test_real_handshakes_pin_catalog_and_carry_goal_through_two_rounds(self):
        h = self.h
        h.run_rounds(12, until='awaiting_human_selection')
        store = CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        original_clusters = {p.name: p.read_bytes() for p in (h.paths.root / 'curate/clusters').glob('*.json')}
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action)
        h.run_rounds(1)  # mandatory new-profile baseline
        research = ResearchStore(h.paths.root, lineage)
        self.assertEqual(research.load()['account']['completed_actions'], 1)
        h.run_rounds(2)
        state = research.load()
        self.assertEqual(state['account']['admitted_actions'], 5)
        self.assertEqual(state['account']['completed_actions'], 5)
        self.assertEqual(state['account']['oracle_reserved'], 0)
        self.assertEqual(state['goals']['g-main']['status'], 'open')
        self.assertTrue(state['approaches']['a-one']['attempted_nodes'])
        self.assertTrue(store.current()['handoffs'])
        self.assertEqual(original_clusters, {p.name: p.read_bytes() for p in (h.paths.root / 'curate/clusters').glob('*.json')})
        for exp in state['experiments'].values():
            self.assertTrue(store.load(exp['ticket']['catalog_version']))
            if exp['ticket']['kind'] != 'baseline':
                node = read_json(h.paths.root / 'nodes' / (exp['node_id'] + '.json'))
                self.assertEqual(node['research_intent']['goal_id'], 'g-main')
                self.assertEqual(node['research_intent']['rationale'], exp['ticket']['rationale'])

    def test_no_type_mix_an_answered_ablation_returns_to_the_planner_and_improve_stays_improve(self):
        h = self.h; h.run_rounds(12, until='awaiting_human_selection')
        store = CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action); h.run_rounds(1)
        seen, decide = [], self.decide
        self.decide = lambda role, context: (seen.append(context) if role == 'search_policy' else None) or decide(role, context)
        with mock.patch.object(catalog, 'answered_contribution', return_value=['n-0123456789ab']):
            with self.assertRaisesRegex(ProtocolError, 'repeats a contribution question') as caught:
                for _ in range(10):
                    try:
                        graph_policy.plan_command(h.paths)
                    except agents.PendingAgentDecision:
                        self.answer_requests()
                        continue
                    self.fail('the plan admitted an ablation that applicable evidence already answers')
        self.assertTrue(caught.exception.response_path, 'the refusal names the response to correct')
        self.assertTrue(seen)
        self.assertFalse([c for c in seen if 'role_weights' in c], 'no experiment-type prior reaches the planner')
        release = CatalogStore(h.paths.root).current()
        ticket = {'ticket_id': 't-improve', 'kind': 'improve', 'stage': 'research_in_depth', 'parent_node_id': None,
                  'catalog_version': release['version'], 'mechanism_ids': [sorted(release['mechanisms'])[0]]}
        for direction in ('remove', 'validate'):
            with self.subTest(direction=direction), self.assertRaisesRegex(ProtocolError, 'does not become a removal'):
                graph_policy._catalog_intent(h.paths, ticket, {'direction': direction})
        self.assertEqual(graph_policy._catalog_intent(h.paths, ticket, {'direction': 'modify'})['direction'], 'modify')
        frozen = dict(ticket, intervention_direction='remove')  # Search Policy may schedule a removal
        self.assertEqual(graph_policy._catalog_intent(h.paths, frozen, {})['direction'], 'remove')

    def test_interrupted_plan_admission_recovers_without_double_charging(self):
        h = self.h; h.run_rounds(12, until='awaiting_human_selection')
        store = CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action); h.run_rounds(1)
        real_commit = graph_policy.commit
        def interrupted(paths, snapshot, event, detail):
            if event == 'round_planned':
                raise RuntimeError('interrupted commit')
            return real_commit(paths, snapshot, event, detail)
        # Create and answer policy/review requests before injecting a commit crash.
        while True:
            try:
                with mock.patch.object(graph_policy, 'commit', side_effect=interrupted):
                    graph_policy.plan_command(h.paths)
            except agents.PendingAgentDecision:
                self.answer_requests(); continue
            except RuntimeError:
                break
        research = ResearchStore(h.paths.root, lineage)
        before = research.load()['account']['admitted_actions']
        plan = h.settle(graph_policy.plan_command)
        self.assertEqual(research.load()['account']['admitted_actions'], before)
        self.assertEqual(plan, graph_policy.plan_command(h.paths))
        self.assertEqual(len(plan['tickets']), 2)

    def test_interrupted_profile_opening_keeps_goals_and_charges_baseline_once(self):
        h = self.h; h.run_rounds(12, until='awaiting_human_selection')
        store = CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                            'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action)
        while True:
            try:
                with mock.patch.object(graph_policy.campaign, 'plan', side_effect=RuntimeError('interrupted after profile opening')):
                    graph_policy.plan_command(h.paths)
            except agents.PendingAgentDecision:
                self.answer_requests(); continue
            except RuntimeError:
                break
        research = ResearchStore(h.paths.root, lineage)
        self.assertIn('g-main', research.load()['goals'])
        self.assertFalse(read_json(h.paths.snapshot)['profile_epoch']['baselined'])
        plan = h.settle(graph_policy.plan_command)
        self.assertEqual([t['kind'] for t in plan['tickets']], ['baseline'])
        self.assertEqual(research.load()['account']['admitted_actions'], 1)
        self.assertGreater(research.load()['account']['oracle_reserved'], 0)
        self.assertEqual(plan, graph_policy.plan_command(h.paths))
        self.assertEqual(research.load()['account']['admitted_actions'], 1)

    def test_interrupted_round_close_resumes_without_repeating_anchor_or_advancing_round(self):
        h = self.h
        h.run_rounds(12, until='awaiting_human_selection')
        store = CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                            'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action)
        h.run_rounds(1)
        with mock.patch.object(graph_policy.reviews, 'finish_round', side_effect=RuntimeError('interrupted before catalog ingestion')):
            with self.assertRaisesRegex(RuntimeError, 'before catalog ingestion'):
                h.run_rounds(1)
        committed = h.paths.snapshot.read_bytes()
        events = h.paths.events.read_bytes()
        result = h.settle(graph_policy.close_round_command)
        self.assertEqual(h.paths.snapshot.read_bytes(), committed)
        self.assertEqual(h.paths.events.read_bytes(), events)
        self.assertEqual(result, graph_policy.close_round_command(h.paths))
        self.assertEqual(h.paths.snapshot.read_bytes(), committed)
        state = ResearchStore(h.paths.root, lineage).load()
        self.assertEqual(state['account']['completed_actions'], 3)
        self.assertEqual(state['account']['oracle_reserved'], 0)
        self.assertEqual(store.current()['evidence_cutoff']['round'], read_json(h.paths.snapshot)['round'])

    def test_plan_recovers_a_closed_round_transaction_before_replacing_tickets(self):
        h = self.h
        h.run_rounds(12, until='awaiting_human_selection')
        store = CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                            'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action)
        h.run_rounds(1)
        real_commit = graph_policy.commit
        def interrupted(paths, snapshot, event, detail):
            if event == 'round_evidence_closed':
                raise RuntimeError('interrupted before close commit')
            return real_commit(paths, snapshot, event, detail)
        with mock.patch.object(graph_policy, 'commit', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'before close commit'):
                h.run_rounds(1)
        old_round = read_json(h.paths.snapshot)['round']
        plan = h.settle(graph_policy.plan_command)
        state = ResearchStore(h.paths.root, lineage).load()
        self.assertEqual(state['account']['completed_actions'], 3)
        self.assertEqual(state['account']['admitted_actions'], 5)
        self.assertEqual(plan['round'], old_round + 2)
        closed = transactions.read(h.paths.root, 'close', old_round + 1)
        self.assertTrue(closed['result'])

    def test_counterexample_redirects_to_a_combination_without_completing_goal(self):
        h = self.h
        ordinary = self.decide
        def scenario(role, context):
            payload = ordinary(role, context)
            if role == 'curate' and context.get('catalog', {}).get('version'):
                # Synthetic scientific response for the temporary fixture only.
                ids = [o['node_id'] for o in context['new_observations']
                       if (o.get('research_intent') or {}).get('goal_id') == 'g-main']
                if ids:
                    # Curate revises the Analyze claim explicitly; the node report stays unchanged.
                    payload['catalog_review'].update({'reason': 'Synthetic intermediate counterexample.',
                        'revisions': [{'node_id': nid, 'layer': 'direct_behavior', 'previous_status': 'undetermined',
                            'revised': {'status': 'counterexample', 'prediction': 'The allocation residual increases.',
                                'observed': 'Fixture residual stayed unchanged.', 'baseline_type': 'code_parent',
                                'sources': [f'policy/nodes/{nid}.json'], 'reason': 'Test route revision only.'},
                            'evidence': [f'policy/nodes/{nid}.json'],
                            'reason': 'Cross-experiment reading of the fixture residual.', 'conditions': ['fixture']}
                            for nid in ids]})
            if role == 'search_policy' and context.get('research_state', {}).get('account', {}).get('completed_actions', 0) >= 3:
                rejected = next(e['node_id'] for e in context['catalog']['evidence']
                    if e['claims']['direct_behavior']['status'] == 'counterexample')
                other = next(n for n in context['evidence_index']['known_node_ids'] if n != rejected)
                alternative = approach('a-alternative'); alternative['sources'] = [rejected, other]
                alternative.update(idea='Combine a calibration finding with the allocation result.',
                                   reuses_approach_ids=['a-one'], counterexample_node_ids=[rejected])
                payload['research_updates'] = {'approaches': [alternative],
                    'transitions': [{'id': 'a-one', 'status': 'ended', 'reason': 'The intermediate prediction failed.',
                        'stop_basis': {'category': 'core_mechanism_refuted', 'evidence_node_ids': [rejected],
                            'reason': 'The residual the route depends on did not move after execution.',
                            'scope': 'Every variant of this route acts through that residual, so its core claim fails.'}}],
                    'progress': [{'kind': 'counterexample', 'source_nodes': [rejected],
                                  'finding': 'Execution did not establish the predicted intermediate benefit.'}],
                    'review': {'decision': 'combine', 'reason': 'Test the joint route under the declared compatibility conditions.'}}
                for index, item in enumerate(payload['portfolio']):
                    item['approach_id'] = 'a-alternative'
                    item['mechanism_ids'] = [f'm-alternative-{index}']
                item = payload['portfolio'][0]
                item.update(mechanism_ids=['m-fixture-combination'], source_node_ids=[rejected, other],
                    combination={'source_node_ids': [rejected, other], 'compatibility': 'Fixture interfaces match.',
                        'known_interactions': 'Component interaction remains untested.',
                        'predicted_behavior': 'Calibrated allocation changes the residual.',
                        'validation': 'Evaluate one new node against one code Parent; joint effect only.'})
            return payload
        self.decide = scenario
        h.run_rounds(12, until='awaiting_human_selection')
        store = CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                            'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action)
        h.run_rounds(1); h.run_rounds(2)
        research = ResearchStore(h.paths.root, lineage); state = research.load()
        self.assertEqual(state['goals']['g-main']['status'], 'open')
        self.assertEqual(state['approaches']['a-one']['status'], 'ended')
        self.assertTrue(state['approaches']['a-alternative']['attempted_nodes'])
        combined = next(e for e in state['experiments'].values() if e['ticket'].get('combination'))
        node = read_json(h.paths.root / 'nodes' / (combined['node_id'] + '.json'))
        self.assertEqual(node['parent_id'], combined['ticket']['parent_node_id'])
        self.assertEqual(node['research_intent']['combination'], combined['ticket']['combination'])
        self.assertEqual(len(node['research_intent']['combination']['source_node_ids']), 2)
        snapshot = graph_policy.load_snapshot(h.paths); view = h.paths.ledger().view('campaign', snapshot)
        context = contexts.compact_context('search_policy', {'selected_lineage': lineage,
            'current_anchor': snapshot['lineages'][lineage]['anchor']}, h.paths.root, snapshot, view=view)
        self.assertTrue(context['research_state']['recent_progress'])
        # Catalog evidence carries each claim's status and reading; sources stay at detail_path.
        for entry in context['catalog']['evidence']:
            for claim in entry['claims'].values():
                self.assertLessEqual(set(claim), {'status', 'baseline_type', 'observed', 'reason'})
        self.assertTrue(context['research_state']['approaches']['a-alternative']['attempted_nodes'])
        # A finished route stays named and combinable, as a summary; its full record is in the revision.
        ended = context['research_state']['approaches']['a-one']
        self.assertEqual((ended['status'], ended['goal_id']), ('ended', 'g-main'))
        self.assertNotIn('attempted_nodes', ended)
        self.assertNotIn('max_approaches', context['research_state']['review_settings'])
        self.assertIn('contribution_gaps', context['catalog'])
        # Retained in memory for an optional maintenance validation report.
        self.trace = {'synthetic_fixture_only': True, 'research_state': state,
                      'combination_node': node, 'next_policy_context': context}
