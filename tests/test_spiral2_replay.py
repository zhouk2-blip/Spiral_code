"""Optional read-only regression against the real historical boundary cases.

Skipped when the run is not available; no campaign command or evaluator is used.
"""
import unittest
from pathlib import Path
from src.protocol.policy_core import read_json
from src.protocol.policy_core.catalog import CatalogStore


ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / 'runs/SPIRAL2/policy'


@unittest.skipUnless((POLICY / 'nodes/n-32ac3137615b.json').is_file(), 'SPIRAL2 historical artifacts unavailable')
class Spiral2ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = CatalogStore(POLICY).build(read_json(ROOT / 'catalog_reviews/SPIRAL2.review.json'))

    def test_score_increase_does_not_erase_intermediate_counterexample(self):
        e = self.release['entries']['n-32ac3137615b']
        self.assertGreater(e['score']['paired_mean_delta'], .03)
        self.assertEqual(e['claims']['execution']['status'], 'supported')
        self.assertEqual(e['claims']['downstream_behavior']['status'], 'counterexample')
        self.assertEqual(e['original']['mechanism_result'], 'confirmed')

    def test_removal_is_not_positive_validation_of_removed_exchange(self):
        e = self.release['entries']['n-c55c3d520a2c']
        self.assertEqual(e['direction'], 'remove')
        self.assertGreater(e['score']['paired_mean_delta'], .02)
        self.assertEqual(e['contribution']['conclusion'], 'negative')

    def test_partial_balance_with_failed_registered_numerical_check(self):
        e = self.release['entries']['n-95c3f5710341']
        audit = read_json(POLICY / 'responses/r0011-09-improve-L03-analyze.audit.json')
        self.assertFalse(audit['all_registered_numerical_checks_passed'])
        self.assertEqual(e['claims']['direct_behavior']['status'], 'mixed')
        self.assertEqual(e['original']['mechanism_result'], 'confirmed')

    def test_parent_pairing_and_unfinished_residual_removal(self):
        e = self.release['entries']['n-fc2c108a5253']
        self.assertTrue(e['score']['child_complete'])
        self.assertEqual(e['score']['matched_seeds'], [0])
        self.assertFalse(e['score']['paired_complete'])
        residual = self.release['entries']['n-ae9cc6c2ca09']
        self.assertEqual(residual['direction'], 'remove')
        self.assertEqual(residual['claims']['execution']['status'], 'supported')
        self.assertFalse(residual['score']['child_complete'])
        self.assertEqual(residual['contribution']['conclusion'], 'unresolved')

    def test_all_nodes_and_legacy_references_are_accounted_for(self):
        self.assertEqual(set(self.release['entries']), {p.stem for p in (POLICY / 'nodes').glob('n-*.json')})
        mixed = self.release['mappings']['c-1e7b33da25']
        self.assertGreater(len(mixed), 1)
        self.assertNotEqual(self.release['statistics']['latest_node_candidates'], self.release['statistics']['actual_anchor_changes'])
