"""Exercise the multi-lineage round through the production file and campaign interfaces."""
import unittest
import subprocess
import tempfile
from pathlib import Path

from server.slot_receipts import inspect_slot
from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, agents, campaign, read_json, write_json
from tests import fixtures, hypothesis_fixtures as science, test_campaign_end_to_end as harness


class MultiLineageTest(unittest.TestCase):
    def test_slot_uses_framework_from_campaign_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git = ['git', '-C', tmp, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.org']
            subprocess.run([*git, 'init', '-q', '-b', 'explore_exploit'], check=True)
            subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'launch'], check=True)
            original = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
            paths = gp.Paths(repo, 'fixture')
            settings = repo / 'settings.json'
            write_json(settings, fixtures.settings(search_workflow='explore_exploit'))
            gp.init_command(paths, settings)
            gp.plan_command(paths)
            gp.next_command(paths, 0)
            subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'later'], check=True)
            self.assertEqual(inspect_slot(repo, 'fixture', 0)['framework_ref'], original)

    def test_siblings_navigation_quota_and_hidden_confirmation(self):
        h = harness.EndToEndCampaignTest()
        h.setUp(historical_contracts=False, search_workflow='explore_exploit', discovery_lineage_budget=2)
        self.addCleanup(h.doCleanups)
        parent = None

        def decide(role, context):
            if role == 'curate':
                return science.synthesis(context)
            self.assertEqual(context['mode'], 'parent_selection')
            lid = context['parents'][parent]['lineage_id']
            return {'parent_node_id': parent, 'strategy': 'explore', 'source_node_ids': [parent],
                    'rationale': 'Separate proposal diversity from ranking on the measured Parent.',
                    'positions': [{'question': q, 'hypothesis_ids': ['h-' + lid]} for q in
                                  ('Does novelty break ties in the ranker?', 'Does feedback change proposal density?')]}

        h.decide = decide
        self.assertEqual(h.run_rounds(2)['campaign_status'], 'multi_lineage_search')
        snapshot = gp.load_snapshot(h.paths)
        a, b = [line['root_node'] for line in snapshot['lineages'].values()]
        parent = a
        with self.assertRaises(agents.PendingAgentDecision) as pending:
            gp.plan_command(h.paths)
        request = read_json(pending.exception.request_path)
        self.assertEqual(set(request['context']['parents']), {a, b})
        self.assertEqual(request['context']['max_parent_rounds'], 3)
        self.assertEqual(request['output_schema'], 'parent_selection')
        self.assertEqual(gp.advance_command(h.paths)['work'][0]['request_path'], str(pending.exception.request_path))
        with self.assertRaisesRegex(ProtocolError, 'one sibling question'):
            write_json(pending.exception.response_path, {**decide('search_policy', request['context']), 'positions':
                       [{'question': 'Only one slot?', 'hypothesis_ids': ['h-L01']}]})
            gp.plan_command(h.paths)
        write_json(pending.exception.response_path, decide('search_policy', request['context']))
        first = gp.plan_command(h.paths)
        self.assertEqual(first, gp.plan_command(gp.Paths(h.repo, 'campaign')))
        self.assertEqual({t['parent_node_id'] for t in first['tickets']}, {a})
        self.assertEqual(len(first['tickets']), 2)
        self.assertFalse(first.get('serial_designs'))
        reservations = [gp.next_command(h.paths, slot) for slot in range(2)]
        for slot in (1, 0):
            brief = read_json(Path(gp.brief_command(h.paths, slot, 'improve')['brief']))
            self.assertEqual(len(brief['context']['sibling_questions']), 1)
            h.evaluate(slot, 0.35)
        h.settle(gp.close_round_command)
        snapshot = gp.load_snapshot(h.paths)
        tid = reservations[1]['ticket']['ticket_id']
        parent = snapshot['tickets'][tid]['node_id']
        edge = snapshot['hypothesis_tree']['nodes']['h-' + tid]['experiments'][tid]
        self.assertEqual(edge['parent_node_id'], a)
        self.assertEqual(edge['attempts'][tid]['node_id'], parent)
        h.run_rounds(1)
        parent = b
        h.run_rounds(1)
        parent = a
        h.run_rounds(2)
        snapshot = gp.load_snapshot(h.paths)
        history = snapshot['hypothesis_tree']['search_rounds']
        self.assertEqual([r['move'] for r in history], ['open', 'deepen', 'switch_lineage', 'switch_lineage', 'revisit'])
        with self.assertRaises(agents.PendingAgentDecision) as exhausted:
            gp.plan_command(h.paths)
        context = read_json(exhausted.exception.request_path)['context']
        self.assertEqual(context['parents'][a]['rounds_remaining'], 0)
        self.assertEqual(context['parents'][b]['rounds_remaining'], 2)
        write_json(exhausted.exception.response_path, decide('search_policy', context))
        with self.assertRaisesRegex(ProtocolError, 'remaining rounds'):
            gp.plan_command(h.paths)
        self.assertEqual(gp.load_snapshot(h.paths)['hypothesis_tree'], snapshot['hypothesis_tree'])

        action = h.repo / 'nominate.json'
        write_json(action, {'action': 'nominate_final_node', 'nominated_node': a})
        gp.human_command(h.paths, action)
        hidden = gp.plan_command(h.paths)['tickets'][0]
        self.assertEqual(hidden['node_id'], a)
        self.assertEqual(hidden['seeds'], snapshot['settings']['confirmation_seeds'])
        self.assertEqual(h.run_rounds(1)['campaign_status'], 'complete')
        self.assertEqual(gp.load_snapshot(h.paths)['hypothesis_tree'], snapshot['hypothesis_tree'])
        self.assertEqual(gp.confirm_command(h.paths)['node_id'], a)

    def test_configurable_limit_and_default_for_new_runs(self):
        raw = fixtures.settings(discovery_lineage_budget=1, max_parent_rounds=1)
        del raw['search_workflow']
        snapshot = campaign.initial_snapshot(raw)
        self.assertEqual(snapshot['settings']['search_workflow'], 'explore_exploit')
        self.assertEqual(snapshot['settings']['max_parent_rounds'], 1)
        self.assertNotIn('search_workflow', campaign.normalize_settings(dict(raw, discovery_lineage_budget=4)))
        with self.assertRaisesRegex(ProtocolError, 'max_parent_rounds'):
            campaign.initial_snapshot(dict(raw, max_parent_rounds=0))

    def test_entire_failed_wave_spends_one_round_and_reaches_nomination(self):
        h = harness.EndToEndCampaignTest()
        h.setUp(historical_contracts=False, search_workflow='explore_exploit', discovery_lineage_budget=1,
                assigned_gpu_ids=[0, 1, 2, 3], search_seeds=[0], max_parent_rounds=1)
        self.addCleanup(h.doCleanups)
        h.decide = lambda role, context: science.synthesis(context)
        h.run_rounds(1)
        snapshot = gp.load_snapshot(h.paths)
        root = snapshot['lineages']['L01']['root_node']
        view = h.paths.ledger().view('campaign', snapshot)
        decision = {'parent_node_id': root, 'strategy': 'exploit', 'source_node_ids': [root],
                    'rationale': 'Probe four alternatives on the same measured root.',
                    'positions': [{'question': q, 'hypothesis_ids': ['h-L01']} for q in
                                  ('Change ranking?', 'Change proposal memory?', 'Change sampling?', 'Change credit assignment?')]}
        plan = campaign.plan(snapshot, view, decision)
        admitted = campaign.register_plan(snapshot, plan)
        self.assertEqual(admitted, campaign.register_plan(admitted, plan))
        for index, ticket in enumerate(plan['tickets']):
            admitted = campaign.complete_ticket(admitted, ticket['ticket_id'], f'n-{index:012x}', 'buggy')
        closed = campaign.close_round(admitted, [], evidence_view=view)
        self.assertEqual(len(closed['hypothesis_tree']['search_rounds']), 1)
        self.assertEqual(closed['campaign_status'], 'awaiting_final_nomination')
        nominated = campaign.apply_human_action(closed, {'action': 'nominate_final_node', 'nominated_node': root},
                                                evidence_view=view)
        self.assertEqual(nominated['campaign_status'], 'confirmation_pending')
