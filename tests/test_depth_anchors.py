"""Cumulative Anchor selection and bounded parallel exploration through Campaign."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_development_shortlist_retains_original_shape_and_cap(self):
        for serial in range(2, 9):
            self.add_node(serial)
        self.snapshot['stage'] = 'development'
        shortlist = self.shortlist(list(self.view['nodes']))
        self.assertNotIn('depth_selection', shortlist)
        self.assertNotIn('potential_margin', shortlist)
        self.assertNotIn('potential_candidates', shortlist)
        self.assertEqual(len(shortlist['candidates']), 5)

    def write_campaign(self, folder):
        from scripts import graph_policy
        from scripts.policy_core import write_json
        paths = graph_policy.Paths(Path(folder), 'fixture')
        write_json(paths.snapshot, self.snapshot)
        for node_id, node in self.view['nodes'].items():
            write_json(paths.root / 'nodes' / f'{node_id}.json', node)
        return paths

    def test_search_request_has_window_and_stagnation_review_requirement(self):
        from scripts import graph_policy
        from scripts.policy_core import read_json, research
        self.add_node(2)
        with tempfile.TemporaryDirectory() as folder:
            paths = self.write_campaign(folder)
            store = research.ResearchStore(paths.root, 'L01')
            state = store.load()
            state['account']['completed_actions'] = 4
            store.save(state)
            with self.assertRaises(agents.PendingAgentDecision) as pending:
                graph_policy.plan_command(paths)
            context = read_json(pending.exception.request_path)['context']
            self.assertEqual(context['exploration_window']['remaining'], 20)
            self.assertNotIn('parent_child_capacity', context)
            self.assertTrue(context['require_bottleneck_review'])
            policy = self.policy([self.anchor])
            policy['portfolio'][0].update(kind='improve', role='structural',
                literature_basis={'review_ref': 'review-fixture', 'method': 'converged proposals'})
            policy['bottleneck_review'] = fixtures.bottleneck_review(self.anchor)
            from scripts.policy_core import write_json
            write_json(pending.exception.response_path, policy)
            ticket = graph_policy.plan_command(paths)['tickets'][0]
            self.assertTrue(ticket['require_literature_review'])
            context = graph_policy.agent_context(paths, self.snapshot, ticket, 'improve', paths.ledger(), self.view)
            self.assertEqual(context['search_policy_review']['review_id'], 'review-fixture')

    def literature_source(self):
        return self.add_node(2, mean=0.55, anchor_eligibility='rejected',
            research_intent=fixtures.intent(literature_review=fixtures.literature_review(),
                                           declared_parameters={'iterations': 20}))

    def follow_up_policy(self, original, parents):
        policy = self.policy(parents)
        for position in policy['portfolio']:
            position.update(kind='improve', role='structural', follow_up_of=original)
        return policy

    def test_planning_review_and_literature_basis_reach_ticket(self):
        policy = self.policy([self.anchor])
        policy['portfolio'][0].update(kind='improve', role='structural',
            literature_basis={'review_ref': 'review-fixture', 'method': 'converged proposals'})
        policy['bottleneck_review'] = fixtures.bottleneck_review(self.anchor)
        ticket = campaign.plan(self.snapshot, self.view, policy)['tickets'][0]
        self.assertEqual(ticket['literature_basis'], policy['portfolio'][0]['literature_basis'])
        self.assertEqual(ticket['search_policy_review'], policy['bottleneck_review'])

    def test_actual_new_assets_and_dependencies_trigger_intent_review(self):
        from scripts import graph_policy
        from scripts.policy_core import write_json
        ticket = campaign.plan(self.snapshot, self.view, self.policy([self.anchor]))['tickets'][0]
        ticket.update(kind='improve', slot=0)
        with tempfile.TemporaryDirectory() as folder:
            paths = self.write_campaign(folder)
            candidate = paths.repo / '.worktrees/slot-0'
            write_json(candidate / 'assets.json', {'schema_version': 1, 'assets': [{'sha256': 'a' * 64}]})
            (candidate / 'requirements.in').write_text('new-model-library==1\n')
            context = graph_policy.agent_context(paths, self.snapshot, ticket, 'improve', paths.ledger(), self.view)
            self.assertTrue(context['require_literature_review'])
            self.assertEqual(context['new_assets'], ['a' * 64])
            self.assertEqual(context['new_dependencies'], ['new-model-library==1'])
            intent = fixtures.intent()
            intent.pop('literature_review')
            with self.assertRaisesRegex(ProtocolError, 'assets/dependencies require a literature_review'):
                graph_policy._check_candidate_literature(paths, self.snapshot, ticket, intent)

    def test_trial_is_unavailable_in_development(self):
        a = self.add_node(2)
        self.snapshot['stage'] = 'development'
        sl = campaign.build_shortlist(self.snapshot, self.view, lineage_id='L01', scope_node_ids=[a])
        self.assertIn('only in Research in Depth', self.resolve(self.trial_decision(self.anchor, a), sl)['rationale'])

    def test_existing_frozen_shortlist_is_consumed_without_rewriting_it(self):
        self.snapshot['stage'] = 'development'
        old = self.shortlist()
        self.snapshot['stage'] = 'research_in_depth'
        old['stage'] = 'research_in_depth'
        for i in range(2, 16):
            self.add_node(i)
        self.snapshot['pending_anchor_selection'] = {'L01': old}
        before = copy.deepcopy(old)
        updated = campaign.close_round(self.snapshot, [], {'L01': fixtures.anchor_decision(action='keep_anchor')}, evidence_view=self.view)
        self.assertEqual(updated['lineages']['L01']['anchor'], self.anchor)
        self.assertEqual(old, before)

    def test_dashboard_marks_both_active_anchors_and_their_paths(self):
        from dashboard import server
        a = self.add_node(2)
        b = self.add_node(3)
        self.lineage.update(anchor=a, anchor_trial={'anchors': [a, b]})
        graph = {nid: {'parent': node['parent_id']} for nid, node in self.view['nodes'].items()}
        self.assertTrue({a, b, self.anchor}.issubset(server.anchor_path(self.snapshot, graph)))
        projected = server.project_node(self.view['nodes'][b], Path('/unused'), {'L01': a}, {'L01': self.lineage})
        self.assertTrue(projected['is_anchor'])
        self.lineage['anchor_trial'] = None
        projected = server.project_node(self.view['nodes'][b], Path('/unused'), {'L01': a}, {'L01': self.lineage})
        self.assertFalse(projected['is_anchor'])

if __name__ == '__main__':
    unittest.main()
