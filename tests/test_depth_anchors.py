"""Cumulative Anchor selection and bounded parallel exploration through Campaign."""
import copy
import tempfile
import unittest
from pathlib import Path

from scripts.policy_core import agents, campaign, contexts, ProtocolError
from tests import fixtures


class DepthAnchorTest(unittest.TestCase):
    def setUp(self):
        self.snapshot = campaign.initial_snapshot(fixtures.settings(anchor_equivalence_margin=0.004))
        self.snapshot.update(stage='research_in_depth', campaign_status='research_in_depth', round=20,
            profile_epoch={'epoch': 1, 'baselined': True, 'suggestion_batch_size': 10},
            research_direction={'selected_lineage': 'L01', 'research_brief': None, 'must_preserve': []})
        self.anchor = 'n-000000000001'
        self.lineage = self.snapshot['lineages']['L01']
        self.lineage.update(state='research_in_depth', anchor=self.anchor)
        self.view = {'nodes': {}, 'clusters': {}, 'blueprints': {}, 'by_lineage': {}}
        self.add_node(1, parent=None, role='replication', mean=0.595)

    def add_node(self, serial, *, parent='default', role='improve', mean=0.595, **overrides):
        nid = f'n-{serial:012x}'
        node = {'node_id': nid, 'parent_id': self.anchor if parent == 'default' else parent,
            'lineage_id': 'L01', 'stage': 'research_in_depth', 'profile_epoch': 1,
            'role': role, 'evaluations': [0, 1, 2], 'receipts_valid': True, 'task_safe': True,
            'mechanism_result': 'confirmed', 'anchor_eligibility': 'candidate',
            'aggregate_score': {'complete': True, 'macro_mean': mean},
            'source_complexity': 100, 'retained_mechanisms': []}
        node.update(overrides)
        self.view['nodes'][nid] = node
        return nid

    def shortlist(self, scope=()):
        return campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=scope)

    def resolve(self, decision, shortlist=None):
        return campaign.resolve_anchor(self.snapshot, self.view, shortlist or self.shortlist(), decision)

    def trial_decision(self, first, second):
        entries = [{'node_id': nid, 'score_reason': 'Complete matched three-seed mean remains competitive.',
                    'potential_reason': 'Source evidence supports a distinct generator follow-up.',
                    'next_experiment': 'Test the registered generator intervention on this branch.',
                    'evidence_node_ids': [nid]} for nid in [first, second]]
        return fixtures.anchor_decision(action='start_anchor_trial', selected_anchor=first, trial_candidates=entries)

    def close(self, decision, evaluated):
        results = [{'node_id': nid, 'lineage_id': 'L01'} for nid in evaluated]
        self.snapshot = campaign.close_round(self.snapshot, results, evidence_view=self.view)
        frozen = copy.deepcopy(self.snapshot)
        self.snapshot = campaign.close_round(self.snapshot, results, {'L01': decision}, evidence_view=self.view)
        self.lineage = self.snapshot['lineages']['L01']
        return frozen

    def open_trial(self):
        a = self.add_node(2, mean=0.596)
        b = self.add_node(3, mean=0.593)
        self.close(self.trial_decision(a, b), [a, b])
        return a, b

    def policy(self, parents):
        return fixtures.Campaign.depth_policy(None, self.anchor, portfolio=[{
            'kind': 'ablation', 'role': 'probe_or_ablation', 'parent_node_id': nid,
            'objective': 'Measure the generator contribution on the selected trial branch.'} for nid in parents])

    def test_prior_good_children_remain_offered_when_current_wave_is_bad(self):
        good = self.add_node(2, mean=0.596)
        bad = self.add_node(3, mean=0.40, task_safe=False, anchor_eligibility='rejected')
        self.assertIn(good, self.shortlist([bad])['candidates'])
        self.assertNotIn(bad, self.shortlist([bad])['candidates'])

    def test_good_potential_child_can_be_selected_before_thirteen(self):
        child = self.add_node(2, mean=0.593)
        outcome = self.resolve(fixtures.anchor_decision(action='select_anchor', selected_anchor=child))
        self.assertFalse(self.shortlist()['depth_selection']['rotation_due'])
        self.assertEqual(outcome['selected_anchor'], child)
        self.assertEqual(outcome['source'], 'selector')

    def test_twelve_does_not_force_rotation_thirteen_does(self):
        for i in range(2, 14):
            self.add_node(i)
        self.assertEqual(self.shortlist()['depth_selection']['child_count'], 12)
        self.assertIn(self.anchor, self.shortlist()['candidates'])
        winner = self.add_node(14, mean=0.596)
        sl = self.shortlist()
        self.assertTrue(sl['depth_selection']['must_rotate'])
        self.assertNotIn(self.anchor, sl['candidates'])
        outcome = self.resolve(fixtures.anchor_decision(action='keep_anchor'), sl)
        self.assertEqual(outcome['selected_anchor'], winner)
        self.assertEqual(outcome['source'], 'fallback')

    def test_forced_rotation_selects_a_direct_child(self):
        for i in range(2, 15):
            self.add_node(i)
        descendant = self.add_node(15, parent='n-000000000002', mean=0.596)
        sl = self.shortlist([descendant])
        self.assertNotIn(descendant, sl['candidates'])
        self.assertTrue(sl['depth_selection']['must_rotate'])

    def test_counts_unique_direct_nodes_and_excludes_replications_and_other_stages(self):
        child = self.add_node(2)
        self.add_node(3, role='replication')
        self.add_node(4, role='baseline')
        self.add_node(5, stage='development')
        self.add_node(6, parent=child)
        self.add_node(7, lineage_id='L02')
        self.add_node(8, execution_status='buggy', anchor_eligibility='ineligible')
        ctx = campaign.research_anchor_context(self.snapshot, self.view, 'L01')
        self.assertEqual(ctx['child_count'], 2)
        self.assertNotIn('n-000000000003', self.shortlist()['candidates'])

    def test_rotation_never_promotes_incomplete_unsafe_or_wrong_profile_nodes(self):
        for i in range(2, 15):
            self.add_node(i, task_safe=False, anchor_eligibility='rejected')
        wrong = self.add_node(15, profile_epoch=0)
        partial = self.add_node(16, evaluations=[0])
        sl = self.shortlist()
        self.assertTrue(sl['depth_selection']['rotation_due'])
        self.assertFalse(sl['depth_selection']['must_rotate'])
        self.assertIsNotNone(sl['depth_selection']['rotation_blocker'])
        self.assertEqual(sl['candidates'], [self.anchor])
        reasons = {row['node_id']: row['reason'] for row in sl['excluded']}
        self.assertIn('profile epoch', reasons[wrong])
        self.assertIn('Seed panel', reasons[partial])

    def test_depth_keeps_all_score_comparable_children_visible(self):
        for i in range(2, 10):
            self.add_node(i)
        self.assertEqual(len(self.shortlist()['candidates']), 9)

    def test_switched_anchor_counts_its_own_children(self):
        for i in range(2, 15):
            self.add_node(i)
        self.close(fixtures.anchor_decision(action='select_anchor', selected_anchor='n-000000000002'), ['n-00000000000e'])
        self.assertEqual(campaign.research_anchor_context(self.snapshot, self.view, 'L01')['child_count'], 0)

    def test_trial_requires_two_distinct_eligible_candidates_with_evidence(self):
        a = self.add_node(2)
        for decision in [self.trial_decision(a, a), self.trial_decision(a, 'n-000000000099')]:
            self.assertEqual(self.resolve(decision)['source'], 'fallback')
        decision = self.trial_decision(self.anchor, a)
        decision['trial_candidates'][0]['evidence_node_ids'] = ['n-000000000099']
        self.assertIn('unknown evidence', self.resolve(decision)['rationale'])
        decision = self.trial_decision(self.anchor, a)
        decision['trial_candidates'][0].pop('potential_reason')
        with self.assertRaises(ProtocolError):
            agents.validate('anchor_selector', decision, {'eligible_shortlist': self.shortlist(), 'evidence_view': self.view})

    def test_trial_requires_two_execution_slots(self):
        a = self.add_node(2)
        self.snapshot['settings']['execution_slot_count'] = 1
        self.assertIn('two Execution Slots', self.resolve(self.trial_decision(self.anchor, a))['rationale'])

    def test_trial_is_unavailable_in_development(self):
        a = self.add_node(2)
        self.snapshot['stage'] = 'development'
        sl = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[a])
        self.assertIn('only in Research in Depth', self.resolve(self.trial_decision(self.anchor, a), sl)['rationale'])

    def test_trial_plans_both_branches_within_original_capacity(self):
        a, b = self.open_trial()
        plan = campaign.plan(self.snapshot, self.view, self.policy([a, b]))
        self.assertEqual({t['parent_node_id'] for t in plan['tickets']}, {a, b})
        self.assertEqual(len(plan['tickets']), 2)
        self.assertTrue(all(t['seeds'] == [0, 1, 2] for t in plan['tickets']))
        for parents in [[a, a], [a, a, b], [a, self.anchor]]:
            with self.assertRaises(campaign.CampaignError):
                campaign.plan(self.snapshot, self.view, self.policy(parents))

    def test_trial_requires_contribution_probes_on_both_branches(self):
        a, b = self.open_trial()
        for nid in [a, b]:
            self.view['nodes'][nid]['retained_mechanisms'] = ['unmeasured-generator']
        policy = self.policy([a, b])
        policy['portfolio'][1]['kind'] = 'improve'
        with self.assertRaises(campaign.CampaignError):
            campaign.plan(self.snapshot, self.view, policy)
        policy['portfolio'][1]['kind'] = 'replication'
        with self.assertRaises(campaign.CampaignError):
            campaign.plan(self.snapshot, self.view, policy)

    def test_trial_can_continue_once_and_must_resolve_after_second_round(self):
        a, b = self.open_trial()
        self.assertEqual(self.lineage['anchor_trial']['completed_rounds'], 0)
        self.assertEqual(self.lineage['anchor_trial']['opened_round'], 22)
        c = self.add_node(4, parent=a, mean=0.596)
        d = self.add_node(5, parent=b, mean=0.595)
        self.close(fixtures.anchor_decision(action='continue_anchor_trial'), [c, d])
        self.assertEqual(self.lineage['anchor_trial']['completed_rounds'], 1)
        e = self.add_node(6, parent=b, mean=0.597)
        sl = self.shortlist()
        self.assertTrue(sl['depth_selection']['trial_must_resolve'])
        self.assertIn('must now resolve', self.resolve(fixtures.anchor_decision(action='continue_anchor_trial'), sl)['rationale'])
        self.assertIn('cannot be restarted', self.resolve(self.trial_decision(a, b), sl)['rationale'])
        self.close(fixtures.anchor_decision(action='select_anchor', selected_anchor=e), [e])
        self.assertEqual(self.lineage['anchor'], e)
        self.assertIsNone(self.lineage['anchor_trial'])

    def test_expired_trial_abstention_converges_deterministically(self):
        a, b = self.open_trial()
        self.lineage['anchor_trial']['completed_rounds'] = 1
        c = self.add_node(4, parent=b, mean=0.597)
        self.close(fixtures.anchor_decision(action='abstain'), [c])
        self.assertEqual(self.lineage['anchor'], c)
        self.assertIsNone(self.lineage['anchor_trial'])

    def test_empty_failed_rounds_cannot_extend_a_trial(self):
        self.open_trial()
        self.close(fixtures.anchor_decision(action='continue_anchor_trial'), [])
        self.assertEqual(self.lineage['anchor_trial']['completed_rounds'], 1)
        self.close(fixtures.anchor_decision(action='continue_anchor_trial'), [])
        self.assertIsNone(self.lineage['anchor_trial'])

    def test_pending_shortlist_does_not_change_when_rebuilding_a_brief(self):
        a = self.add_node(2)
        results = [{'node_id': a, 'lineage_id': 'L01'}]
        frozen = campaign.close_round(self.snapshot, results, evidence_view=self.view)
        original = copy.deepcopy(frozen['pending_anchor_selection'])
        self.add_node(3, mean=0.8)
        resumed = campaign.close_round(frozen, results, evidence_view=self.view)
        self.assertEqual(resumed['pending_anchor_selection'], original)

    def test_trial_can_resolve_early_to_a_descendant(self):
        a, b = self.open_trial()
        c = self.add_node(4, parent=b, mean=0.597)
        self.close(fixtures.anchor_decision(action='select_anchor', selected_anchor=c), [c])
        self.assertEqual(self.lineage['anchor'], c)
        self.assertIsNone(self.lineage['anchor_trial'])

    def test_trial_can_select_a_successfully_repaired_descendant(self):
        a, b = self.open_trial()
        failed = self.add_node(4, parent=b, anchor_eligibility='ineligible')
        repaired = self.add_node(5, parent=failed, role='recovery', mean=0.597)
        self.assertIn(repaired, self.shortlist()['candidates'])
        self.close(fixtures.anchor_decision(action='select_anchor', selected_anchor=repaired), [repaired])
        self.assertEqual(self.lineage['anchor'], repaired)

    def test_replaying_frozen_close_does_not_consume_an_extra_trial_round(self):
        a, b = self.open_trial()
        c = self.add_node(4, parent=a)
        frozen = self.close(fixtures.anchor_decision(action='continue_anchor_trial'), [c])
        result = [{'node_id': c, 'lineage_id': 'L01'}]
        replay = campaign.close_round(frozen, result, {'L01': fixtures.anchor_decision(action='continue_anchor_trial')}, evidence_view=self.view)
        self.assertEqual(replay['lineages']['L01']['anchor_trial'], self.lineage['anchor_trial'])
        self.assertEqual(replay['round'], self.snapshot['round'])

    def test_existing_frozen_shortlist_is_consumed_without_rewriting_it(self):
        old = self.shortlist()
        old.pop('depth_selection')
        for i in range(2, 16):
            self.add_node(i)
        self.snapshot['pending_anchor_selection'] = {'L01': old}
        before = copy.deepcopy(old)
        updated = campaign.close_round(self.snapshot, [], {'L01': fixtures.anchor_decision(action='keep_anchor')}, evidence_view=self.view)
        self.assertEqual(updated['lineages']['L01']['anchor'], self.anchor)
        self.assertEqual(old, before)

    def test_search_context_contains_both_trial_anchors(self):
        a, b = self.open_trial()
        with tempfile.TemporaryDirectory() as folder:
            context = contexts.compact_context('search_policy', {
                'selected_lineage': 'L01', 'current_anchor': a,
                'anchor_exploration': campaign.research_anchor_context(self.snapshot, self.view, 'L01'),
                'evidence_view': self.view}, Path(folder) / 'runs/fixture/policy', self.snapshot, view=self.view)
        self.assertEqual(context['anchor_exploration']['active_anchors'], [a, b])
        self.assertIn(b, context['evidence_view']['nodes'])

    def test_dashboard_marks_both_active_anchors_and_their_paths(self):
        from dashboard import server
        a, b = self.open_trial()
        graph = {nid: {'parent': node['parent_id']} for nid, node in self.view['nodes'].items()}
        self.assertTrue({a, b, self.anchor}.issubset(server.anchor_path(self.snapshot, graph)))
        projected = server.project_node(self.view['nodes'][b], Path('/unused'), {'L01': a}, {'L01': self.lineage})
        self.assertTrue(projected['is_anchor'])
        self.lineage['anchor_trial'] = None
        projected = server.project_node(self.view['nodes'][b], Path('/unused'), {'L01': a}, {'L01': self.lineage})
        self.assertFalse(projected['is_anchor'])


class DepthAnchorHandshakeTest(unittest.TestCase):
    def test_two_branch_file_handoffs_survive_reload_and_converge(self):
        from scripts import graph_policy
        from scripts.policy_core import read_json, write_json
        from tests.test_campaign_end_to_end import EndToEndCampaignTest

        h = EndToEndCampaignTest()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.run_rounds(12, until='awaiting_human_selection')
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                           'selection_rationale': 'Synthetic integration fixture.'})
        graph_policy.human_command(h.paths, action)
        h.run_rounds(1)
        original_decide = h.decide
        mode = ['start']
        roots = []
        seen_contexts = []

        def decide(role, context):
            if role == 'search_policy':
                seen_contexts.append(context)
                active = context['anchor_exploration']['active_anchors']
                parents = active if len(active) == 2 else active * 2
                policy = h.depth_policy(context['current_anchor'])
                policy['portfolio'] = [{
                    'kind': 'ablation', 'role': 'probe_or_ablation', 'parent_node_id': nid,
                    'objective': 'Measure the retained generator contribution on this branch.'}
                    for nid in parents]
                return policy
            if role == 'anchor_selector':
                sl = context['eligible_shortlist']
                if mode[0] == 'start':
                    roots[:] = [nid for nid in sl['candidates'] if nid != context['current_anchor']][:2]
                    return fixtures.anchor_decision(action='start_anchor_trial', selected_anchor=roots[0],
                        trial_candidates=[{'node_id': nid,
                            'score_reason': 'The complete matched panel has a competitive mean.',
                            'potential_reason': 'The measured generator evidence supports a next causal probe.',
                            'next_experiment': 'Test one generator mechanism under the frozen profile.',
                            'evidence_node_ids': [nid]} for nid in roots])
                if mode[0] == 'continue':
                    return fixtures.anchor_decision(action='continue_anchor_trial')
                return fixtures.anchor_decision(action='select_anchor', selected_anchor=roots[1])
            return original_decide(role, context)

        h.decide = decide
        snapshot = graph_policy.load_snapshot(h.paths)
        base = h.paths.ledger().view('campaign', snapshot)['nodes'][snapshot['lineages'][lineage]['anchor']]['aggregate_score']['macro_mean']
        for phase in ['start', 'continue', 'finish']:
            mode[0] = phase
            plan = h.settle(graph_policy.plan_command)
            self.assertEqual(len(plan['tickets']), 2)
            if phase != 'start':
                self.assertEqual({t['parent_node_id'] for t in plan['tickets']}, set(roots))
            for slot in range(2):
                graph_policy.next_command(h.paths, slot)
                # Preserve competitive scores so both roots can receive two rounds.
                h.evaluate(slot, base - 0.01 * (h.serial + 1))
            h.settle(graph_policy.close_round_command)
            h.paths = graph_policy.Paths(h.repo, 'campaign')  # fresh adapter after restart
            state = graph_policy.load_snapshot(h.paths)['lineages'][lineage]
            if phase != 'finish':
                self.assertEqual(state['anchor_trial']['anchors'], roots)
                self.assertEqual(state['anchor_trial']['completed_rounds'], 0 if phase == 'start' else 1)
            else:
                self.assertIsNone(state['anchor_trial'])
                self.assertEqual(state['anchor'], roots[1])
        self.assertEqual(len(seen_contexts), 3)
        for context in seen_contexts[1:]:
            self.assertTrue(set(roots).issubset(context['evidence_view']['nodes']))
        report = read_json(sorted(h.paths.reports.glob('*.json'))[-1])
        self.assertIsNone(report['anchor_exploration'][lineage]['trial'])


if __name__ == '__main__':
    unittest.main()
