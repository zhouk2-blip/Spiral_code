"""Preview and adopt a historical campaign with a shared tree."""
import unittest
from pathlib import Path

from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, knowledge_campaign, read_json, write_json
from tests import test_campaign_end_to_end as harness
from tests.test_knowledge_tree import SCENARIO, insight, node


class AdoptionTest(unittest.TestCase):
    def test_settled_boundary_preserves_records_and_revision_history(self):
        h = harness.EndToEndCampaignTest()
        h.setUp()
        self.addCleanup(h.doCleanups)
        gp.plan_command(h.paths)
        with self.assertRaisesRegex(ProtocolError, 'settled'):
            gp.adopt_hypotheses_command(h.paths, apply=True)
        h.run_rounds(1)
        ledger = {p: p.read_bytes() for p in h.paths.ledger().nodes_dir.glob('*.json')}
        write_json(h.paths.root / 'knowledge/settings.json', {
            'tree': 'historical-tree', 'scenario_id': SCENARIO['scenario_id'], 'write': True, 'read_foreign': True})
        write_json(h.paths.root / 'knowledge/aliases.json', {'aliases': {'m-old': 'k-sampler'}})
        store = knowledge_campaign.tree(h.paths.root)
        store.register_scenario(SCENARIO)
        author = {'role': 'curate', 'campaign': 'TEST'}
        store.append({'base_seq': 0, 'reason': 'Document original evidence.', 'author': author,
                      'ops': [node('k-sampler'), insight('i-first', 'k-sampler'),
                              insight('i-second', 'k-sampler', polarity='refutes')]})
        store.append({'base_seq': 1, 'reason': 'Limit applicability.', 'author': author,
                      'ops': [{'op': 'insight.revise', 'id': 'i-first', 'fields': {'conditions': 'Tied ranks only.'}}]})
        old = h.paths.snapshot.read_bytes()
        mapping = h.repo / 'map.json'
        write_json(mapping, {'i-first': 'h-L01'})
        preview = gp.adopt_hypotheses_command(h.paths, mapping=mapping)
        self.assertEqual(preview['receipt']['unassigned'], ['i-second'])
        self.assertEqual(h.paths.snapshot.read_bytes(), old)
        applied = gp.adopt_hypotheses_command(h.paths, mapping=mapping, apply=True)
        self.assertEqual(applied['receipt'], preview['receipt'])
        state = read_json(h.paths.snapshot)['hypothesis_tree']
        self.assertEqual(state['nodes']['h-L01']['historical_proposal']['assessment'], 'unknown')
        self.assertEqual(state['historical_findings']['i-second']['polarity'], 'refutes')
        self.assertEqual(state['nodes']['h-L01']['historical_findings'], ['i-first'])
        archive = read_json(h.paths.root / 'hypotheses/migration' / (applied['receipt']['archive_hash'] + '.json'))
        self.assertEqual(archive['patches'], store.patches())
        self.assertEqual(archive['aliases'], {'m-old': 'k-sampler'})
        before_retry = h.paths.snapshot.read_bytes()
        store.root.rename(h.repo / 'offline-tree')
        self.assertEqual(gp.adopt_hypotheses_command(h.paths, apply=True)['status'], 'already_active')
        self.assertEqual(h.paths.snapshot.read_bytes(), before_retry)
        gp.plan_command(h.paths)
        gp.next_command(h.paths, 0)
        request = gp.brief_command(h.paths, 0, 'improve')
        context = read_json(Path(request['brief']))['context']
        self.assertNotIn('knowledge', context)
        self.assertIn('h-L01', context['hypotheses']['frontier'])
        self.assertEqual(ledger, {p: p.read_bytes() for p in ledger})
