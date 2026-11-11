"""Two campaigns share one knowledge tree: each joins with its scenario, reads the other's insights as priors."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, write_json
from src.protocol.policy_core import knowledge_campaign as kc

AUTHORED = {'scenario_id': 'mol-denovo-300', 'domain': 'molecular_optimization',
            'summary': 'Generate new molecules from fixed initial molecules; black-box scalar objectives.',
            'objective': {'type': 'black_box_scalar', 'direction': 'maximize', 'task_identity_visible': False},
            'prior_data': {'unlabeled_corpus': 'GuacaMol v1 train SMILES', 'external_models': 'allowed'}}


def snapshot(budget=300):
    return {'round': 0, 'settings': {'oracle_budget_per_task': budget, 'slot_gpu_count': 1, 'task_ids': ['deco_hop'],
                                     'task_timeout_seconds_by_stage': {'research_in_depth': 7200}}}


class CrossCampaignTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.repo = Path(self.directory.name)
        write_json(self.repo / 'data/benchmark_tasks.json', {'initial_evaluations': 10, 'tasks': [{'slug': 'deco_hop'}]})
        write_json(self.repo / 'data/heldout_tasks.json', {'tasks': [{'slug': 'amlodipine_mpo'}]})
        self.first, self.second = self.repo / 'runs/FIRST/policy', self.repo / 'runs/SECOND/policy'

    def test_a_campaign_joins_with_its_scenario_filled_from_its_settings(self):
        joined = kc.enable(self.first, snapshot(), tree_path='knowledge/shared', authored=AUTHORED)
        self.assertEqual(joined['scenario']['budget'], {'oracle_calls_per_objective': 300, 'initial_evaluations': 10})
        self.assertEqual(joined['scenario']['resources'], {'timeout_seconds_per_objective': 7200, 'gpus': 1})
        self.assertEqual(kc.settings(self.first)['scenario_id'], 'mol-denovo-300')
        # Joining again with the same settings changes nothing; other settings are refused.
        kc.enable(self.first, snapshot(), tree_path='knowledge/shared', authored=AUTHORED)
        with self.assertRaisesRegex(ProtocolError, 'other settings'):
            kc.enable(self.first, snapshot(), tree_path='knowledge/other', authored=AUTHORED)

    def test_a_different_setting_is_a_different_scenario_and_no_scenario_names_an_objective(self):
        kc.enable(self.first, snapshot(), tree_path='knowledge/shared', authored=AUTHORED)
        with self.assertRaisesRegex(ProtocolError, 'new scenario'):
            kc.enable(self.second, snapshot(budget=100), tree_path='knowledge/shared', authored=AUTHORED)
        self.assertFalse((self.second / 'knowledge/settings.json').exists(), 'a refused join writes no settings')
        kc.enable(self.second, snapshot(budget=100), tree_path='knowledge/shared',
                  authored={**AUTHORED, 'scenario_id': 'mol-denovo-100'})
        with self.assertRaisesRegex(ProtocolError, 'names an Objective'):
            kc.enable(self.repo / 'runs/THIRD/policy', snapshot(), tree_path='knowledge/shared',
                      authored={**AUTHORED, 'scenario_id': 'mol-other', 'summary': 'Tuned for deco_hop.'})
        with self.assertRaisesRegex(ProtocolError, 'exactly the fields'):
            kc.enable(self.repo / 'runs/THIRD/policy', snapshot(), tree_path='knowledge/shared',
                      authored={**AUTHORED, 'budget': {}})

    def test_one_campaign_reads_what_another_learned_as_a_prior(self):
        kc.enable(self.first, snapshot(), tree_path='knowledge/shared', authored=AUTHORED)
        kc.enable(self.second, snapshot(budget=100), tree_path='knowledge/shared',
                  authored={**AUTHORED, 'scenario_id': 'mol-denovo-100'})
        shared = kc.tree(self.first)
        self.assertEqual(shared.root, kc.tree(self.second).root)
        shared.append({'base_seq': 0, 'reason': 'The first campaign learned a batch rule.',
                       'author': {'role': 'curate', 'campaign': 'FIRST'}, 'ops': [
                           {'op': 'node.create', 'node': {'id': 'm-batch', 'parent': None, 'name': 'Joint batch selection',
                                                          'principle': 'Pick each batch jointly for diversity.'}},
                           {'op': 'insight.add', 'insight': {
                               'id': 'i-batch', 'node': 'm-batch', 'statement': 'Joint selection kept late proposals novel.',
                               'polarity': 'supports', 'situation': 'Late proposals collapse onto few scaffolds.',
                               'scenario': 'mol-denovo-300', 'support': {'campaign': 'FIRST', 'node_ids': ['n-' + 'a' * 12]}}}]})
        ticket = {'round': 1, 'mechanism_ids': [], 'knowledge_basis': {'node_ids': ['m-batch'], 'how_used': 'Adapt it here.'}}
        card = kc.reader_context(self.second, {}, ticket, 'improve', {})['cards']['m-batch']
        self.assertIn('support FIRST', card)
        self.assertIn('Scenario `mol-denovo-300`', card)
        kc.check_basis(self.second, {'insight_ids': ['i-batch'], 'how_used': 'Adapts another campaign’s batch rule.'})
        # A campaign that reads no foreign insights still sees the structure, not the other's insights.
        kc.enable(self.repo / 'runs/THIRD/policy', snapshot(), tree_path='knowledge/shared', authored=AUTHORED,
                  read_foreign=False)
        own = kc.reader_context(self.repo / 'runs/THIRD/policy', {}, ticket, 'improve', {})['cards']['m-batch']
        self.assertIn('Joint batch selection', own)
        self.assertNotIn('Joint selection kept late proposals novel', own)


if __name__ == '__main__':
    unittest.main()
