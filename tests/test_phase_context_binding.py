"""Plan, apply and Analyze contexts bound to the frozen task, and structured plan obstacles."""
import copy
import unittest
from pathlib import Path
from unittest.mock import patch

from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, agents, canonical_hash, contexts, read_json, research, write_json
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests.test_shared_handoffs import PROPOSAL


def obstacle(**overrides):
    payload = {'obstacle': 'requires_scope_change',
               'explanation': 'The registered Parent lacks the latent decoder the frozen direction depends on.',
               'evidence_node_ids': [], 'requested_change': 'Plan the decoder adaptation from an ancestor that carries it.',
               'blocked_fields': ['parent']}
    payload.update(overrides)
    return payload


class DiscoveryAndDevelopmentTest(unittest.TestCase):
    def setUp(self):
        self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths

    def write(self, name, payload):
        path = self.h.repo / name; write_json(path, payload); return path

    def asked(self, ticket_id):
        """The request advance hands out for one ticket."""
        return next(item for item in gp.advance_command(self.paths)['work'] if item['ticket_id'] == ticket_id)

    def test_a_draft_derives_from_its_bound_method_and_the_loop_asks_in_order(self):
        self.h.settle(gp.plan_command)
        reservation = gp.next_command(self.paths, 0); tid = reservation['ticket']['ticket_id']
        (self.h.repo / '.worktrees/slot-0/runs/staging').mkdir(parents=True)
        (self.paths.slots / 'slot-0.state').write_text('building\n')
        self.assertEqual(self.asked(tid)['role'], 'idea')
        intent = self.write('intent.json', fixtures.intent(batch_size=reservation['stage_profile']['suggestion_batch_size']))
        with self.assertRaisesRegex(ProtocolError, 'bind-idea first'):
            gp.bind_intent_command(self.paths, tid, intent)
        gp.bind_idea_command(self.paths, tid, self.write('idea.json', PROPOSAL))
        plan = self.asked(tid)
        self.assertEqual((plan['role'], plan['phase']), ('draft', 'plan'))
        self.assertEqual(read_json(Path(plan['request_path']))['focus']['method_proposal'], PROPOSAL)
        applied = gp.bind_intent_command(self.paths, tid, intent)
        self.assertEqual(self.asked(tid)['request_path'], applied['brief'])

    def test_apply_carries_the_full_intent_and_constraints_once_compacted(self):
        self.h.run_rounds(4)
        self.h.settle(gp.plan_command)
        reservation = gp.next_command(self.paths, 0); ticket = reservation['ticket']
        plan = read_json(Path(gp.brief_command(self.paths, 0)['brief']))
        self.assertEqual(plan['phase'], 'plan')
        self.assertIn('pending_intents', plan['context'])
        intent = fixtures.intent(observables=(f"{ticket['layer_id']}_entropy",),
                                 batch_size=reservation['stage_profile']['suggestion_batch_size'])
        bound = gp.bind_intent_command(self.paths, ticket['ticket_id'], self.write('intent.json', intent))
        apply = read_json(Path(bound['brief']))
        context = apply['context']
        self.assertEqual(context['bound_intent'], gp.load_snapshot(self.paths)['tickets'][ticket['ticket_id']]['research_intent'])
        self.assertEqual(apply['intent_hash'], canonical_hash(context['bound_intent']))
        self.assertEqual(context['bound_intent']['literature_review'], intent['literature_review'])
        self.assertEqual((context['active_layer'], context['blueprint']['development_order']),
                         (ticket['layer_id'], ['generator', 'acquisition', 'integration']))
        self.assertIn(ticket['parent_node_id'], context['evidence_view']['nodes'])
        self.assertTrue(context['evidence_index']['known_node_ids'])
        for history in ('pending_intents', 'handoff', 'research_state'):
            self.assertNotIn(history, context)
        self.assertEqual(contexts.compact_focus(apply['focus'], context), apply['focus'], 'compacted exactly once')
        self.assertTrue(apply['focus']['artifacts']['shared_role_rules'].endswith('agent_contracts/ticket_roles.md'))

    def test_compacting_a_compact_focus_changes_nothing(self):
        node = {'node_id': 'n-000000000001', 'parent_id': None, 'aggregate_score': {'macro_mean': 0.5},
                'research_intent': fixtures.intent(method_change={'scope': 'component', 'previous_method': 'a',
                                                                  'proposed_method': 'b', 'rationale': 'c'})}
        once = contexts.compact_focus({'parent': node, 'method_proposal': PROPOSAL})
        self.assertIn('literature_review', once['parent'])
        self.assertEqual(contexts.compact_focus(once), once)


class DepthPlanObstacleTest(unittest.TestCase):
    def setUp(self):
        self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths
        self.h.run_rounds(12, until='awaiting_human_selection')
        lineage = gp.dossiers_command(self.paths)['dossiers'][0]
        action = self.h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'Fixture.'})
        gp.human_command(self.paths, action); self.h.run_rounds(1)
        self.dispositions = []
        self.contexts = []

        def decide(role, context, ordinary=self.h.decide):
            policy = ordinary(role, context)
            if role == 'search_policy':
                self.contexts.append(context)
                if self.dispositions is not None:
                    policy['obstacle_dispositions'] = list(self.dispositions)
            return policy
        self.h.decide = decide

    def write(self, name, payload):
        path = self.h.repo / name; write_json(path, payload); return path

    def reject_policy(self, message):
        """A refused decision goes back to the agent, which writes a corrected one."""
        with self.assertRaisesRegex(ProtocolError, message):
            self.h.settle(gp.plan_command)
        newest = max((self.paths.root / 'requests').glob('search_policy-*.json'), key=lambda p: p.stat().st_mtime)
        Path(read_json(newest)['response_path']).unlink()

    def window(self):
        snapshot = gp.load_snapshot(self.paths)
        return gp.campaign.research_anchor_context(snapshot, self.paths.ledger().view('campaign', snapshot),
                                                   snapshot['research_direction']['selected_lineage'])

    def test_an_obstacle_returns_the_task_to_planning_without_a_silent_swap(self):
        self.h.settle(gp.plan_command)
        used = self.window()['used']
        reservation = gp.next_command(self.paths, 0); tid = reservation['ticket']['ticket_id']
        with self.assertRaisesRegex(ProtocolError, 'unknown evidence'):
            gp.bind_intent_command(self.paths, tid, self.write('bad.json', obstacle(evidence_node_ids=['n-ffffffffffff'])))
        with patch.object(gp, 'commit', side_effect=OSError('interrupted obstacle commit')):
            with self.assertRaisesRegex(OSError, 'interrupted obstacle'):
                gp.bind_intent_command(self.paths, tid, self.write('obstacle.json', obstacle()))
        with self.assertRaisesRegex(ProtocolError, 'interrupted plan-obstacle'):
            gp.next_command(self.paths, 0)
        recorded = gp.bind_intent_command(self.paths, tid, self.write('obstacle.json', obstacle()))
        self.assertEqual(recorded['status'], 'cancelled')
        ticket = gp.load_snapshot(self.paths)['tickets'][tid]
        self.assertEqual((ticket['status'], ticket['cancel_reason']), ('cancelled', 'plan_obstacle'))
        self.assertNotIn('research_intent', {k: v for k, v in ticket.items() if v})
        self.assertEqual(self.window()['used'], used - 1, 'an unstarted cancellation refunds its position')
        self.assertFalse((self.paths.slots / 'slot-0.ticket.json').exists())

        other = gp.next_command(self.paths, 1)['ticket']
        bound = fixtures.intent(batch_size=2, parallel_rationale='Independent fixture ticket.')
        gp.bind_intent_command(self.paths, other['ticket_id'], self.write('intent.json', bound))
        with self.assertRaisesRegex(ProtocolError, 'already bound'):
            gp.bind_intent_command(self.paths, other['ticket_id'], self.write('late-obstacle.json', obstacle()))

    def test_the_search_policy_must_dispose_of_obstacles_and_a_direction_is_bounded(self):
        for attempt in range(2):
            self.dispositions = [] if attempt == 0 else [{'ticket_id': previous, 'decision': 'retry_with_evidence',
                                                          'reason': 'A new ancestor record now carries the decoder.'}]
            work = self.h.settle(gp.plan_command)
            first = work['tickets'][0]
            gp.next_command(self.paths, 0)
            gp.bind_intent_command(self.paths, first['ticket_id'], self.write('obstacle.json', obstacle(
                explanation=f'Attempt {attempt}: the registered Parent lacks the latent decoder this direction needs.')))
            for position, ticket in enumerate(work['tickets'][1:], start=1):
                gp.next_command(self.paths, position % 2); self.h.evaluate(position % 2, .4)
            self.h.settle(gp.close_round_command)
            previous = first['ticket_id']
        self.dispositions = []
        self.reject_policy('dispose of every returned plan obstacle')
        self.assertEqual([o['ticket_id'] for o in self.contexts[-1]['plan_obstacles']], [previous])
        self.dispositions = [{'ticket_id': previous, 'decision': 'retry_with_evidence',
                              'reason': 'Retry the same direction a third time.'}]
        self.reject_policy('plan obstacles already stopped this direction')
        self.dispositions = [{'ticket_id': previous, 'decision': 'drop_direction',
                              'reason': 'Two obstacles show the Parent cannot host this decoder.'}]
        self.h.decide = self.drop_direction(self.h.decide)
        self.assertTrue(self.h.settle(gp.plan_command)['tickets'])

    def drop_direction(self, decide):
        def dropped(role, context):
            policy = decide(role, context)
            if role == 'search_policy':
                policy['portfolio'] = [dict(position, objective='Probe the acquisition calibration instead.')
                                       for position in policy['portfolio']]
            return policy
        return dropped


class ContextSnapshotTest(unittest.TestCase):
    def test_one_research_snapshot_per_context_build(self):
        h = campaign_fixture.EndToEndCampaignTest(); h.setUp(); self.addCleanup(h.doCleanups)
        h.run_rounds(12, until='awaiting_human_selection')
        lineage = gp.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'Fixture.'})
        gp.human_command(h.paths, action); h.run_rounds(1)
        snapshot = gp.load_snapshot(h.paths); view = h.paths.ledger().view('campaign', snapshot)
        raw = agents.context_for('search_policy', selected_lineage=lineage, evidence_view=view, exploration_window={})
        with patch.object(research.ResearchStore, 'load', autospec=True, side_effect=research.ResearchStore.load) as load:
            contexts.compact_context('search_policy', raw, h.paths.root, snapshot, view=view)
        self.assertEqual(load.call_count, 1)


if __name__ == '__main__':
    unittest.main()
