"""Window accounting and formal selection through campaign interfaces."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.policy_core import campaign
from tests import fixtures


class ExplorationWindowTest(unittest.TestCase):
    def setUp(self):
        self.snapshot = campaign.initial_snapshot(fixtures.settings(anchor_equivalence_margin=0.004))
        self.anchor = 'n-000000000001'
        self.snapshot.update(stage='research_in_depth', campaign_status='research_in_depth', round=32,
            profile_epoch={'epoch': 1, 'baselined': True, 'suggestion_batch_size': 10},
            research_direction={'selected_lineage': 'L01', 'research_brief': None, 'must_preserve': []})
        self.snapshot['lineages']['L01'].update(state='research_in_depth', anchor=self.anchor)
        self.view = {'nodes': {}, 'replicas': {}, 'clusters': {}, 'blueprints': {}}
        self.node(1, parent=None)

    def node(self, serial, parent=None, mean=0.6, **overrides):
        identity = f'n-{serial:012x}'
        self.view['nodes'][identity] = {'node_id': identity, 'parent_id': parent,
            'lineage_id': 'L01', 'stage': 'research_in_depth', 'profile_epoch': 1,
            'role': 'improve', 'execution_status': 'ok', 'evaluations': [0, 1, 2],
            'receipts_valid': True, 'task_safe': True, 'mechanism_result': 'confirmed',
            'anchor_eligibility': 'candidate', 'retained_mechanisms': [], 'source_complexity': 100,
            'aggregate_score': {'complete': True, 'macro_mean': mean}, **overrides}
        self.view['replicas'][identity] = {str(seed): {'per_task_scores': {task: mean for task in fixtures.TASKS}}
                                          for seed in [0, 1, 2]}
        return identity

    def policy(self, parents=None, **overrides):
        return fixtures.Campaign.depth_policy(None, self.anchor, portfolio=[{
            'kind': 'improve', 'role': 'structural', 'parent_node_id': parent,
            'objective': 'Test a preregistered observable change in the proposal distribution.'}
            for parent in (parents or [self.anchor])], **overrides)

    def test_opening_excludes_history_and_register_is_idempotent(self):
        for serial in range(2, 25):
            self.node(serial, self.anchor)
        opened = campaign.open_exploration_window(self.snapshot)
        self.assertEqual(opened['round'], 32)
        window = opened['lineages']['L01']['exploration_window']
        self.assertEqual(window['limit'], 20)
        self.assertEqual(window['registered_ticket_ids'], [])
        plan = campaign.plan(opened, self.view, self.policy())
        registered = campaign.register_plan(opened, plan)
        replayed = campaign.register_plan(registered, plan)
        self.assertEqual(replayed, registered)
        self.assertEqual(len(registered['lineages']['L01']['exploration_window']['registered_ticket_ids']), 1)
        self.assertNotIn('exploration_window', self.snapshot['lineages']['L01'])

    def continuation(self, parent):
        return {'result_node_ids': [parent], 'interpretation': 'The mechanism activated but proposals remained correlated.',
            'unresolved_obstacle': 'Correlated candidates reduce useful batch diversity.',
            'change': 'Increase only the proposal temperature to reduce correlation.',
            'expected_observable': 'Measured pairwise proposal similarity should decrease.',
            'falsifier': 'Stop this route if pairwise similarity does not decrease.',
            'testable_adjustment': True, 'hard_constraints_satisfied': True,
            'constraint_basis': 'Only the proposal temperature changes; budget, seeds and interfaces stay fixed.'}

    def end_decision(self, reason='evidence_sufficient'):
        return {'reason': reason, 'evidence_node_ids': [self.anchor],
            'candidate_comparisons': [{'node_id': self.anchor, 'comparison': 'Compare complete paired evidence, not the highest single seed.'}],
            'evidence_sufficiency': 'The registered discriminators resolved the current route questions across the complete seed panel.',
            'deferred_questions': 'Architecture replacement belongs in a separately planned window.',
            'remaining_uncertainty': 'There is residual sampling uncertainty under only three seeds.'}

    def batch(self, policy=None, status='ok'):
        plan = campaign.plan(self.snapshot, self.view, policy or self.policy())
        self.snapshot = campaign.register_plan(self.snapshot, plan)
        results = []
        for ticket in plan['tickets']:
            identity = self.node(len(self.view['nodes']) + 100, ticket['parent_node_id'],
                                 execution_status=status, role=ticket['kind'])
            self.snapshot = campaign.complete_ticket(self.snapshot, ticket['ticket_id'], identity, status, [0, 1, 2])
            results.append({'node_id': identity, 'lineage_id': 'L01'})
        self.snapshot = campaign.close_round(self.snapshot, results, evidence_view=self.view)
        return results

    def test_rounds_restart_and_wide_branching_share_twenty_positions(self):
        for batch_number in range(10):
            self.batch(self.policy([self.anchor, self.anchor]))
            self.snapshot = copy.deepcopy(self.snapshot)
            window = campaign.research_anchor_context(self.snapshot, self.view, 'L01')
            self.assertEqual(window['used'], (batch_number + 1) * 2)
            self.assertEqual(self.snapshot['lineages']['L01']['anchor'], self.anchor)
            self.assertEqual(self.snapshot['lineages']['L01']['children_used'], (batch_number + 1) * 2)
            self.assertFalse(self.snapshot.get('pending_anchor_selection'))
        self.assertEqual(window['status'], 'awaiting_selection')
        self.assertEqual(window['remaining'], 0)
        with self.assertRaisesRegex(campaign.CampaignError, 'reselect-anchor'):
            campaign.plan(self.snapshot, self.view, self.policy())

    def test_weak_intermediate_can_continue_and_formal_selection_is_separate(self):
        first = self.batch()[0]['node_id']
        self.view['nodes'][first]['aggregate_score']['macro_mean'] = 0.4
        self.view['nodes'][first]['anchor_eligibility'] = 'rejected'
        policy = self.policy([first])
        policy['portfolio'][0]['continuation'] = self.continuation(first)
        descendant = self.batch(policy)[0]['node_id']
        shortlist = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
        self.assertIn(descendant, shortlist['candidates'])
        self.assertNotIn(first, shortlist['candidates'])
        self.view['nodes'][first]['aggregate_score']['macro_mean'] = 0.599
        self.assertIn(first, campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])['candidates'])

    def test_refuted_or_unsupported_continuation_stops_route(self):
        parent = self.batch()[0]['node_id']
        policy = self.policy([parent])
        with self.assertRaisesRegex(campaign.CampaignError, 'continuation'):
            campaign.plan(self.snapshot, self.view, policy)
        policy['portfolio'][0]['continuation'] = self.continuation(parent)
        for field in ('testable_adjustment', 'hard_constraints_satisfied'):
            policy['portfolio'][0]['continuation'][field] = False
            with self.assertRaisesRegex(campaign.CampaignError, 'stop a route'):
                campaign.plan(self.snapshot, self.view, policy)
            policy['portfolio'][0]['continuation'][field] = True
        self.view['nodes'][parent]['mechanism_result'] = 'refuted'
        with self.assertRaisesRegex(campaign.CampaignError, 'refuted'):
            campaign.plan(self.snapshot, self.view, policy)

    def test_descendant_waits_for_analysis_and_closed_batch(self):
        parent = self.node(2, self.anchor, mechanism_result=None)
        policy = self.policy([parent])
        policy['portfolio'][0]['continuation'] = self.continuation(parent)
        with self.assertRaisesRegex(campaign.CampaignError, 'evaluation and analysis'):
            campaign.plan(self.snapshot, self.view, policy)
        plan = campaign.plan(self.snapshot, self.view, self.policy())
        self.snapshot = campaign.register_plan(self.snapshot, plan)
        with self.assertRaisesRegex(campaign.CampaignError, 'unfinished'):
            campaign.close_round(self.snapshot, [], evidence_view=self.view)

    def test_early_end_is_boundary_only_and_new_window_does_not_advance_round(self):
        self.batch()
        ending_round = self.snapshot['round']
        ended = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())
        self.assertEqual(ended['lineages']['L01']['anchor'], self.anchor, 'closing a batch keeps the formal Anchor')
        shortlist = campaign.build_shortlist(ended, self.view, lineage_id='L01', scope_node_ids=[])
        selected = campaign.reselect_anchor(ended, self.view, shortlist, fixtures.window_decision(self.anchor, action='keep_anchor'))
        self.assertEqual(selected['lineages']['L01']['anchor_history'][-1]['resolution_source'], 'selector')
        self.assertEqual(selected['round'], ending_round)
        self.assertEqual(selected['lineages']['L01']['exploration_window']['window_id'], 2)
        self.assertEqual(selected['lineages']['L01']['exploration_window']['registered_ticket_ids'], [])
        self.assertEqual(len(selected['lineages']['L01']['exploration_history'][0]['registered_ticket_ids']), 1)

    def test_failure_counts_and_only_unstarted_cancellation_refunds(self):
        plan = campaign.plan(self.snapshot, self.view, self.policy([self.anchor, self.anchor]))
        self.snapshot = campaign.register_plan(self.snapshot, plan)
        first, second = list(self.snapshot['tickets'].values())
        first.update(status='cancelled', execution_started=False)
        second.update(status='cancelled', execution_started=True)
        self.snapshot = campaign.close_round(self.snapshot, [], evidence_view=self.view)
        self.assertEqual(campaign.research_anchor_context(self.snapshot, self.view, 'L01')['used'], 1)
        self.batch(status='buggy')
        self.assertEqual(campaign.research_anchor_context(self.snapshot, self.view, 'L01')['used'], 2)

    def test_paired_noise_safety_does_not_rewrite_parent_fields(self):
        from scripts.policy_core.exploration import paired_comparison
        child = self.node(2, self.anchor, task_safe=False, anchor_eligibility='rejected')
        task = fixtures.TASKS[0]
        for seed, value in enumerate([0.1, 0.6, 0.6]):
            self.view['replicas'][child][str(seed)]['per_task_scores'][task] = value
        comparison = paired_comparison(self.snapshot, self.view, child, self.anchor)
        self.assertTrue(comparison['task_safe'])
        self.assertFalse(self.view['nodes'][child]['task_safe'])
        for seed in ['0', '1', '2']:
            self.view['replicas'][child][seed]['per_task_scores'][task] = 0.5
        self.assertFalse(paired_comparison(self.snapshot, self.view, child, self.anchor)['task_safe'])

    def test_two_empty_unchanged_windows_warn_but_do_not_stop(self):
        for number in [1, 2]:
            self.snapshot = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision('no_supported_routes'))
            shortlist = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
            self.snapshot = campaign.reselect_anchor(self.snapshot, self.view, shortlist, fixtures.window_decision(self.anchor, action='keep_anchor'))
            self.assertEqual(self.snapshot['lineages']['L01']['unchanged_empty_windows'], number)
        self.assertIsNotNone(self.snapshot['saturation_notice'])
        self.assertEqual(self.snapshot['campaign_status'], 'research_in_depth')

    def test_recovery_preserves_intent_and_has_separate_two_attempt_limit(self):
        from scripts.policy_core import agents
        parent = self.node(2, self.anchor, execution_status='buggy', mechanism_result='inconclusive',
                           research_intent=fixtures.intent())
        policy = self.policy([parent])
        policy['portfolio'][0].update(kind='recovery', role='recovery', continuation=self.continuation(parent))
        for attempt in range(2):
            plan = campaign.plan(self.snapshot, self.view, policy)
            ticket = plan['tickets'][0]
            self.assertEqual(ticket['recovery_intent'], self.view['nodes'][parent]['research_intent'])
            agents.validate('debug', ticket['recovery_intent'], {'recovery_intent': ticket['recovery_intent']})
            changed = copy.deepcopy(ticket['recovery_intent'])
            changed['mechanism_signature'] = 'another-mechanism'
            with self.assertRaisesRegex(agents.AgentContractError, 'exact bound'):
                agents.validate('debug', changed, {'recovery_intent': ticket['recovery_intent']})
            self.batch(policy, status='buggy')
        self.assertEqual(campaign.research_anchor_context(self.snapshot, self.view, 'L01')['used'], 0)
        with self.assertRaisesRegex(campaign.CampaignError, 'recovery limit 2'):
            campaign.plan(self.snapshot, self.view, policy)

    def test_more_than_two_literature_iterations_and_unbounded_depth(self):
        parent = self.anchor
        for iteration in range(5):
            policy = self.policy([parent])
            if parent != self.anchor:
                policy['portfolio'][0].update(continuation=self.continuation(parent), follow_up_of=parent)
            parent = self.batch(policy)[0]['node_id']
            self.view['nodes'][parent]['research_intent'] = fixtures.intent(literature_review=fixtures.literature_review())
        self.assertEqual(campaign.research_anchor_context(self.snapshot, self.view, 'L01')['used'], 5)

    def test_one_pool_admits_scores_within_tolerance_of_the_formal_anchor(self):
        edge, below = [result['node_id'] for result in self.batch(self.policy([self.anchor, self.anchor]))]
        leader = self.batch()[0]['node_id']
        self.view['nodes'][edge].update(task_safe=False, anchor_eligibility='rejected')
        self.view['nodes'][edge]['aggregate_score']['macro_mean'] = 0.570
        self.view['nodes'][below]['aggregate_score']['macro_mean'] = 0.569
        self.view['nodes'][leader]['aggregate_score']['macro_mean'] = 0.65
        shortlist = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
        self.assertEqual(shortlist['contract'], campaign.DEPTH_SELECTION_CONTRACT)
        self.assertEqual(sorted(shortlist['candidates']), sorted([self.anchor, edge, leader]))
        self.assertAlmostEqual(shortlist['score_floor'], 0.57)
        self.assertIn('score tolerance', {e['node_id']: e['reason'] for e in shortlist['excluded']}[below])
        for retired in ('potential_candidates', 'potential_margin', 'equivalence_margin', 'depth_selection'):
            self.assertNotIn(retired, shortlist)
        self.view['nodes'][leader]['aggregate_score']['macro_mean'] = 0.9
        higher = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
        self.assertEqual((higher['score_floor'], higher['candidates']), (shortlist['score_floor'], shortlist['candidates']))
        for seed in ['0', '1', '2']:
            self.view['replicas'][leader][seed]['per_task_scores'][fixtures.TASKS[0]] = 0.4
        self.assertNotIn(leader, campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])['candidates'])

        decision = fixtures.anchor_decision(action='select_anchor', selected_anchor=edge)
        with self.assertRaisesRegex(campaign.CampaignError, 'selection_evidence'):
            campaign.validate_anchor_decision(decision, shortlist, self.view)
        decision = fixtures.window_decision(edge, action='select_anchor', selected_anchor=edge)
        with self.assertRaisesRegex(campaign.CampaignError, 'score_tradeoff'):
            campaign.validate_anchor_decision(decision, shortlist, self.view)
        decision['selection_evidence'].update(
            score_tradeoff='It trails the leader by 0.08 but carries the only confirmed decoder change.',
            follow_up_test='Ablate the decoder change on this branch and compare matched three-seed means.')
        campaign.validate_anchor_decision(decision, shortlist, self.view)
        campaign.validate_anchor_decision(fixtures.window_decision(leader, action='select_anchor', selected_anchor=leader),
                                          shortlist, self.view)

    def test_window_ablation_can_be_deferred_but_not_omitted(self):
        self.view['nodes'][self.anchor]['retained_mechanisms'] = ['stale-mechanism']
        self.batch()
        with self.assertRaisesRegex(campaign.CampaignError, 'ablation'):
            campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())
        policy = self.policy()
        policy['portfolio'][0].update(kind='ablation', role='probe_or_ablation')
        self.batch(policy)
        ended = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())
        self.assertEqual(ended['lineages']['L01']['exploration_window']['status'], 'awaiting_selection')

    def test_twenty_is_enforced_at_registration_and_unfinished_work_cannot_end(self):
        for batch_number in range(9):
            self.batch(self.policy([self.anchor, self.anchor]))
        self.batch()
        with self.assertRaisesRegex(campaign.CampaignError, 'remaining positions'):
            campaign.plan(self.snapshot, self.view, self.policy([self.anchor, self.anchor]))
        plan = campaign.plan(self.snapshot, self.view, self.policy())
        plan['tickets'].append(dict(plan['tickets'][0], ticket_id='extra-window-ticket'))
        with self.assertRaisesRegex(campaign.CampaignError, 'remaining positions'):
            campaign.register_plan(self.snapshot, plan)
        plan['tickets'].pop()
        self.snapshot = campaign.register_plan(self.snapshot, plan)
        with self.assertRaisesRegex(campaign.CampaignError, 'closed batch boundary'):
            campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())

    def test_formal_anchor_comparison_uses_matched_seeds_not_parent(self):
        first = self.batch()[0]['node_id']
        policy = self.policy([first]); policy['portfolio'][0]['continuation'] = self.continuation(first)
        descendant = self.batch(policy)[0]['node_id']
        self.view['nodes'][descendant].update(task_safe=False, anchor_eligibility='rejected')
        shortlist = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
        self.assertIn(descendant, shortlist['candidates'])
        self.assertEqual(shortlist['window_selection']['anchor_comparisons'][descendant]['anchor'], self.anchor)
        del self.view['replicas'][descendant]['1']
        self.assertNotIn(descendant, campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])['candidates'])

    def write_campaign(self, directory):
        from scripts import graph_policy
        from scripts.policy_core import write_json
        paths = graph_policy.Paths(Path(directory), 'fixture')
        write_json(paths.snapshot, self.snapshot)
        for identity, node in self.view['nodes'].items():
            write_json(paths.root / 'nodes' / f'{identity}.json', node)
            for seed, replica in self.view['replicas'][identity].items():
                write_json(paths.root / 'replicas' / identity / f'seed-{seed}.json', replica)
        return paths

    def test_reselection_freezes_context_restarts_idempotently_without_round_advance(self):
        from scripts import graph_policy
        from scripts.policy_core import agents, read_json, write_json
        self.batch()
        self.snapshot = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_campaign(directory)
            with self.assertRaises(agents.PendingAgentDecision) as first:
                graph_policy.reselect_anchor_command(paths)
            frozen = next(paths.shortlists.glob('*-selection.json'))
            before = frozen.read_bytes()
            with self.assertRaises(agents.PendingAgentDecision) as second:
                graph_policy.reselect_anchor_command(paths)
            self.assertEqual(first.exception.request_path, second.exception.request_path)
            self.assertEqual(frozen.read_bytes(), before)
            write_json(first.exception.response_path, fixtures.window_decision(self.anchor, action='keep_anchor'))
            result = graph_policy.reselect_anchor_command(paths)
            self.assertEqual(result['round'], self.snapshot['round'])
            self.assertTrue(graph_policy.reselect_anchor_command(paths)['already_applied'])
            self.assertEqual(read_json(paths.snapshot)['lineages']['L01']['exploration_window']['window_id'], 2)
            ended_again = campaign.end_exploration_window(read_json(paths.snapshot), self.view, self.end_decision())
            write_json(paths.snapshot, ended_again)
            with self.assertRaises(agents.PendingAgentDecision) as next_window:
                graph_policy.reselect_anchor_command(paths)
            self.assertNotEqual(next_window.exception.request_path, first.exception.request_path)
            write_json(next_window.exception.response_path, fixtures.window_decision(self.anchor, action='keep_anchor'))
            graph_policy.reselect_anchor_command(paths)
            self.assertEqual(read_json(paths.snapshot)['lineages']['L01']['exploration_window']['window_id'], 3)

    def test_cutover_retires_a_boundary_frozen_by_the_old_protocol(self):
        from scripts import graph_policy
        from scripts.policy_core import agents, read_json, write_json
        candidate = self.batch()[0]['node_id']
        self.snapshot = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_campaign(directory)
            name = f"round-{self.snapshot['round']:04d}-L01-window-0001-reselect.json"
            legacy = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
            legacy.pop('contract'); legacy['potential_candidates'] = []
            context = {'role': 'anchor_selector', 'eligible_shortlist': legacy}
            write_json(paths.shortlists / name, legacy)
            write_json(paths.root / 'reselection_contexts' / name, context)
            late = agents.FileAdapter(paths.root).responses / f"anchor_selector-{campaign.canonical_hash(context)[:12]}.json"
            write_json(late, fixtures.anchor_decision(action='start_anchor_trial', selected_anchor=candidate))
            retired = {path: path.read_bytes() for path in
                       (paths.shortlists / name, paths.root / 'reselection_contexts' / name, late)}
            with self.assertRaises(agents.PendingAgentDecision) as pending:
                graph_policy.reselect_anchor_command(paths)
            self.assertNotEqual(pending.exception.response_path, late)
            record = read_json(paths.root / 'protocol_switches' / name)
            self.assertIn('retired', record['reason'])
            self.assertTrue(record['replacement'].endswith('-window-0001-selection.json'))
            write_json(pending.exception.response_path, fixtures.window_decision(self.anchor, action='keep_anchor'))
            result = graph_policy.reselect_anchor_command(paths)
            self.assertEqual(result['anchor'], self.anchor)
            snapshot = read_json(paths.snapshot)
            self.assertEqual(snapshot['lineages']['L01']['anchor_history'][-1]['resolution_source'], 'selector')
            self.assertEqual(snapshot['round'], self.snapshot['round'])
            self.assertEqual({path: path.read_bytes() for path in retired}, retired)

    def test_plan_opens_migrated_window_and_ended_window_blocks_before_request(self):
        from scripts import graph_policy
        from scripts.policy_core import agents, read_json, write_json
        for serial in range(2, 25):
            self.node(serial, self.anchor)
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_campaign(directory)
            with self.assertRaises(agents.PendingAgentDecision) as pending:
                graph_policy.plan_command(paths)
            context = read_json(pending.exception.request_path)['context']
            self.assertEqual(context['exploration_window']['remaining'], 20)
            self.assertEqual(context['exploration_window']['node_ids'], [])
            self.assertNotIn('parent_child_capacity', context)
            self.snapshot = campaign.end_exploration_window(read_json(paths.snapshot), self.view, self.end_decision())
            write_json(paths.snapshot, self.snapshot)
            with patch.object(agents, 'request', side_effect=AssertionError('no premature agent work')):
                with self.assertRaisesRegex(campaign.CampaignError, 'reselect-anchor'):
                    graph_policy.plan_command(paths)

    def test_empty_portfolio_can_end_without_a_blocked_progress_review(self):
        from scripts import graph_policy
        from scripts.policy_core import agents, write_json
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_campaign(directory)
            with self.assertRaises(agents.PendingAgentDecision) as pending:
                graph_policy.plan_command(paths)
            policy = self.policy(); policy.update(portfolio=[], window_end=self.end_decision())
            write_json(pending.exception.response_path, policy)
            result = graph_policy.plan_command(paths)
            self.assertEqual(result['window_status'], 'awaiting_selection')
            self.assertEqual(result['round'], 32)

    def test_retired_trial_and_potential_contracts_cannot_change_the_anchor(self):
        candidate = self.batch()[0]['node_id']
        shortlist = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
        trial = fixtures.window_decision(candidate, action='start_anchor_trial', selected_anchor=candidate)
        with self.assertRaisesRegex(campaign.ProtocolError, 'must be one of'):
            campaign.validate_anchor_decision(trial, shortlist, self.view)
        legacy = copy.deepcopy(shortlist); legacy.pop('contract')
        keep = fixtures.window_decision(self.anchor, action='keep_anchor')
        with self.assertRaisesRegex(campaign.CampaignError, 'retired'):
            campaign.validate_anchor_decision(keep, legacy, self.view)
        ended = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())
        with self.assertRaisesRegex(campaign.CampaignError, 'retired'):
            campaign.reselect_anchor(ended, self.view, legacy, keep)

        # A selection frozen inside a Depth round by the old protocol closes
        # without changing the formal Anchor, whatever its late decision says.
        pending = copy.deepcopy(legacy); pending.pop('window_selection')
        pending['depth_selection'] = {'active_anchors': [self.anchor, candidate], 'trial': None}
        frozen = copy.deepcopy(pending)
        plan = campaign.plan(self.snapshot, self.view, self.policy())
        self.snapshot = campaign.register_plan(self.snapshot, plan)
        ticket = plan['tickets'][0]['ticket_id']
        self.snapshot = campaign.complete_ticket(self.snapshot, ticket, candidate, 'ok', [0, 1, 2])
        self.snapshot['pending_anchor_selection'] = {'L01': pending}
        closed = campaign.close_round(self.snapshot, [], {'L01': trial}, evidence_view=self.view)
        lineage = closed['lineages']['L01']
        self.assertEqual(lineage['anchor'], self.anchor)
        self.assertEqual(lineage['anchor_history'][-1]['source'], 'protocol_switch')
        self.assertEqual(closed['round'], self.snapshot['round'] + 1)
        self.assertIsNone(closed['pending_anchor_selection'])
        self.assertEqual(pending, frozen)

        closed['lineages']['L01']['anchor_trial'] = {'anchors': [self.anchor, candidate]}
        reopened = campaign.open_exploration_window(closed, self.view)['lineages']['L01']
        self.assertNotIn('anchor_trial', reopened)
        self.assertEqual(reopened['protocol_switches'][0]['formal_anchor'], self.anchor)

        action = {'action': 'select_anchor', 'selected_anchor': candidate,
                  'potential_basis': {'potential_reason': 'x' * 30, 'next_experiment': 'y' * 30,
                                      'evidence_node_ids': [candidate]}}
        with self.assertRaisesRegex(campaign.ProtocolError, 'potential_basis'):
            campaign.apply_human_action(ended, action, evidence_view=self.view)
        action.pop('potential_basis')
        with self.assertRaisesRegex(campaign.CampaignError, 'selection_rationale'):
            campaign.apply_human_action(ended, action, evidence_view=self.view)

    def test_repeated_close_does_not_reset_or_advance_window(self):
        self.batch()
        closed = campaign.close_round(self.snapshot, [], evidence_view=self.view)
        self.assertEqual(closed, self.snapshot)

    def test_no_supported_routes_requires_all_existing_approaches_to_stop(self):
        self.snapshot = campaign.open_exploration_window(self.snapshot)
        state = {'approaches': {'route-a': {'status': 'active'}}}
        with self.assertRaisesRegex(campaign.CampaignError, 'every active approach'):
            campaign.end_exploration_window(self.snapshot, self.view, self.end_decision('no_supported_routes'), state)
        state['approaches']['route-a']['status'] = 'ended'
        ended = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision('no_supported_routes'), state)
        self.assertEqual(ended['lineages']['L01']['exploration_window']['status'], 'awaiting_selection')

    def test_replication_and_baseline_do_not_reserve_research_positions(self):
        policy = self.policy()
        policy['portfolio'][0].update(kind='replication', role='replication')
        plan = campaign.plan(self.snapshot, self.view, policy)
        registered = campaign.register_plan(self.snapshot, plan)
        self.assertEqual(campaign.research_anchor_context(registered, self.view, 'L01')['used'], 0)
        self.snapshot['profile_epoch']['baselined'] = False
        baseline = campaign.plan(self.snapshot, self.view, None)
        registered = campaign.register_plan(self.snapshot, baseline)
        self.assertEqual(baseline['tickets'][0]['kind'], 'baseline')
        self.assertNotIn('exploration_window', registered['lineages']['L01'])

    def test_last_positions_reserve_required_ablation_and_failed_attempt_can_settle(self):
        self.view['nodes'][self.anchor]['retained_mechanisms'] = ['stale-mechanism']
        for batch_number in range(9):
            self.batch(self.policy([self.anchor, self.anchor]))
        self.batch()
        with self.assertRaisesRegex(campaign.CampaignError, 'required contribution ablation'):
            campaign.plan(self.snapshot, self.view, self.policy())
        policy = self.policy()
        policy['portfolio'][0].update(kind='ablation', role='probe_or_ablation')
        self.batch(policy, status='buggy')
        window = campaign.research_anchor_context(self.snapshot, self.view, 'L01')
        self.assertTrue(window['ablation_satisfied'])
        self.assertEqual(window['status'], 'awaiting_selection')

    def test_invalid_selector_reply_uses_deterministic_fallback(self):
        self.batch()
        self.snapshot = campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())
        shortlist = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[])
        updated = campaign.reselect_anchor(self.snapshot, self.view, shortlist,
            fixtures.anchor_decision(action='select_anchor', selected_anchor='n-ffffffffffff'))
        self.assertEqual(updated['lineages']['L01']['anchor'], self.anchor)
        self.assertEqual(updated['lineages']['L01']['anchor_history'][-1]['resolution_source'], 'fallback')

    def test_unanalyzed_result_cannot_be_hidden_by_an_early_window_end(self):
        identity = self.batch()[0]['node_id']
        self.view['nodes'][identity]['mechanism_result'] = None
        with self.assertRaisesRegex(campaign.CampaignError, 'analyzed'):
            campaign.end_exploration_window(self.snapshot, self.view, self.end_decision())

    def test_human_selection_needs_no_full_anchor_but_obeys_formal_safety(self):
        target = self.node(2, self.anchor, mean=0.599, task_safe=False, anchor_eligibility='rejected')
        action = {'action': 'select_anchor', 'selected_anchor': target,
                  'selection_rationale': 'The paired evidence supports this formally safe historical method.'}
        updated = campaign.apply_human_action(self.snapshot, action, evidence_view=self.view)
        self.assertEqual(updated['round'], 32)
        self.assertEqual(updated['lineages']['L01']['anchor'], target)
        self.assertEqual(updated['lineages']['L01']['exploration_window']['window_id'], 2)
        for seed in ['0', '1', '2']:
            self.view['replicas'][target][seed]['per_task_scores'][fixtures.TASKS[0]] = 0.4
        with self.assertRaisesRegex(campaign.CampaignError, 'paired task safety'):
            campaign.apply_human_action(self.snapshot, action, evidence_view=self.view)
