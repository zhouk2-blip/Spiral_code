"""Technical failure versus scientific refutation, and trusted Depth recovery intents."""
import copy
import unittest
from pathlib import Path

from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, agents, campaign, canonical_hash, read_json, write_json
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests import test_exploration_windows as window_fixture

LOG = '/runs/staging/seed-0/run.log'


def failure(executed=False):
    return {'kind': 'load', 'mechanism_executed': executed, 'log_refs': [LOG],
            'summary': 'The pretrained decoder failed to load, so the proposal path fell back to the Parent.'}


def unmeasured(node_id):
    report = fixtures.analysis(node_id, result='inconclusive')
    for measurement in report['observable_measurements']:
        measurement.update(observed_direction='unmeasurable', value=None, parent_value=None)
    return report


class AnalyzeTechnicalFailureTest(unittest.TestCase):
    def test_an_unexecuted_mechanism_is_inconclusive_with_its_log(self):
        node = 'n-000000000001'
        context = {'node_id': node, 'research_intent': fixtures.intent(), 'execution_logs': [LOG]}
        report = unmeasured(node); report['execution_failure'] = failure()
        agents.validate('analyze', report, context)
        for result in ('refuted', 'confirmed'):
            with self.subTest(result=result), self.assertRaisesRegex(agents.AgentContractError, 'inconclusive'):
                agents.validate('analyze', {**report, 'mechanism_result': result}, context)
        cited = copy.deepcopy(report); cited['execution_failure']['log_refs'] = ['/somewhere/else.log']
        with self.assertRaisesRegex(agents.AgentContractError, 'actual execution logs'):
            agents.validate('analyze', cited, context)
        partial = fixtures.analysis(node, result='refuted')
        partial['execution_failure'] = dict(failure(executed=True), affected_tasks=['deco_hop'])
        agents.validate('analyze', partial, context)  # other tasks still carry valid evidence


class RecoveryEligibilityTest(unittest.TestCase):
    def setUp(self):
        self.w = window_fixture.ExplorationWindowTest(); self.w.setUp()

    def plan(self, parent):
        policy = self.w.policy([parent])
        policy['portfolio'][0].update(kind='recovery', role='recovery', continuation=self.w.continuation(parent))
        return campaign.plan(self.w.snapshot, self.w.view, policy)

    def test_unloaded_model_is_recoverable_but_refutation_is_not(self):
        w = self.w
        original = fixtures.intent(mechanism='swap the proposal decoder for a pretrained latent decoder')
        parent = w.node(2, w.anchor, mechanism_result='inconclusive', research_intent=original,
                        activation_evidence={'execution_failure': failure()})
        ticket = self.plan(parent)['tickets'][0]
        self.assertEqual((ticket['recovery_origin'], ticket['recovery_intent']), (parent, original))
        w.view['nodes'][parent]['mechanism_result'] = 'refuted'
        with self.assertRaisesRegex(campaign.CampaignError, 'scientifically refuted'):
            self.plan(parent)
        w.view['nodes'][parent].update(mechanism_result='inconclusive', activation_evidence={})
        with self.assertRaisesRegex(campaign.CampaignError, 'technical failure'):
            self.plan(parent)

    def test_recovery_chain_must_carry_the_original_intent(self):
        w = self.w
        original = fixtures.intent(mechanism='swap the proposal decoder for a pretrained latent decoder')
        origin = w.node(2, w.anchor, execution_status='buggy', mechanism_result='inconclusive', research_intent=original)
        repaired = w.node(3, origin, execution_status='buggy', mechanism_result='inconclusive', role='recovery',
                          research_intent=copy.deepcopy(original))
        ticket = self.plan(repaired)['tickets'][0]
        self.assertEqual((ticket['recovery_origin'], ticket['recovery_intent']), (origin, original))
        w.view['nodes'][repaired]['research_intent'] = fixtures.intent(mechanism='a different mechanism entirely')
        with self.assertRaisesRegex(campaign.CampaignError, 'original bound intent'):
            self.plan(repaired)

    def test_continuation_needs_a_constraint_basis(self):
        w = self.w
        parent = w.batch()[0]['node_id']
        policy = w.policy([parent]); policy['portfolio'][0]['continuation'] = w.continuation(parent)
        policy['portfolio'][0]['continuation'].pop('constraint_basis')
        with self.assertRaisesRegex(campaign.CampaignError, 'constraint_basis'):
            campaign.plan(w.snapshot, w.view, policy)


class DebugRepairBindingTest(unittest.TestCase):
    def setUp(self):
        self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths
        self.h.run_rounds(12, until='awaiting_human_selection')
        lineage = gp.dossiers_command(self.paths)['dossiers'][0]
        action = self.h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'Fixture.'})
        gp.human_command(self.paths, action)
        self.h.run_rounds(2)  # profile baseline, then one research batch
        snapshot = gp.load_snapshot(self.paths)
        failed = next(t['node_id'] for t in snapshot['tickets'].values() if t['kind'] == 'improve')
        path = self.paths.root / 'nodes' / f'{failed}.json'
        node = read_json(path)
        node['mechanism_result'] = 'inconclusive'
        node['activation_evidence']['execution_failure'] = failure()
        write_json(path, node)
        self.original = node['research_intent']
        continuation = window_fixture.ExplorationWindowTest.continuation(None, failed)

        def decide(role, context, ordinary=self.h.decide):
            policy = ordinary(role, context)
            if role == 'search_policy':
                policy['portfolio'] = [{'kind': 'recovery', 'role': 'recovery', 'parent_node_id': failed,
                                        'objective': 'Repair the decoder loading so the bound mechanism executes.',
                                        'continuation': continuation}]
            return policy
        self.h.decide = decide
        self.h.settle(gp.plan_command)
        self.reservation = gp.next_command(self.paths, 0)
        self.ticket = self.reservation['ticket']
        self.assertEqual((self.ticket['kind'], self.ticket['recovery_intent']), ('recovery', self.original))

    def bind(self, payload, name):
        path = self.h.repo / name; write_json(path, payload)
        return gp.bind_intent_command(self.paths, self.ticket['ticket_id'], path)

    def repair(self, preserves=True):
        return {'failure': {'summary': 'The decoder checkpoint path was resolved from the working directory.',
                            'log_refs': ['runs/nodes/failed/seed-0/run.log']},
                'repair': [{'action': 'Resolve the checkpoint against the bundle directory.', 'files': ['optimize.py']}],
                'preserves_mechanism': preserves,
                'mechanism_preserved': 'Only the checkpoint path changes; the decoder and its role are unchanged.',
                'remaining_obstacles': []}

    def test_short_repair_and_legacy_full_intent_keep_the_original_identity(self):
        original = self.repair()
        answer = {'failure': original['failure'], 'repair': original['repair'],
                  'scope': {'preserved': True, 'why': original['mechanism_preserved'], 'remaining_obstacles': []}}
        bound = self.bind(answer, 'repair.json')
        self.assertEqual(bound['research_intent'], self.original)
        self.assertEqual(bound['intent_hash'], canonical_hash(self.original))
        apply = read_json(Path(bound['brief']))
        self.assertEqual(apply['context']['recovery_repair'], self.repair())
        self.assertEqual(gp.load_snapshot(self.paths)['tickets'][self.ticket['ticket_id']]['recovery_repair'], self.repair())

        legacy = self.bind(copy.deepcopy(self.original), 'legacy.json')
        self.assertEqual(legacy['intent_hash'], canonical_hash(self.original))

        changed = copy.deepcopy(self.original); changed['mechanism'] = 'A different repair mechanism.'
        with self.assertRaisesRegex(ProtocolError, 'exact bound'):
            self.bind(changed, 'changed.json')
        with self.assertRaisesRegex(ProtocolError, 'counted improve'):
            self.bind(self.repair(preserves=False), 'replanned.json')
        snapshot = gp.load_snapshot(self.paths)
        self.assertEqual(snapshot['tickets'][self.ticket['ticket_id']]['research_intent'], self.original)


if __name__ == '__main__':
    unittest.main()
