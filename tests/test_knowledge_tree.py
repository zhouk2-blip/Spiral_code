"""The research knowledge tree: append-only patches, structural checks, replay and search."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, read_json
from src.protocol.policy_core import knowledge_tree as kt

SCENARIO = {
    'scenario_id': 'mol-denovo-300', 'domain': 'molecular_optimization',
    'summary': 'Generate new molecules from fixed initial molecules; black-box scalar objectives.',
    'objective': {'type': 'black_box_scalar', 'direction': 'maximize', 'task_identity_visible': False},
    'budget': {'oracle_calls_per_objective': 300, 'initial_evaluations': 10},
    'resources': {'timeout_seconds_per_objective': 7200, 'gpus': 1},
    'prior_data': {'unlabeled_corpus': 'GuacaMol v1 train SMILES', 'external_models': 'allowed'},
    'metric': 'final Top-1 averaged over independent objectives and seeds'}
FORBIDDEN = ('deco_hop', 'median_2')


def node(ident, parent=None, **fields):
    return {'op': 'node.create', 'node': {'id': ident, 'parent': parent, 'name': f'Name of {ident}',
                                          'principle': f'Principle of {ident}.', **fields}}


def insight(ident, target, **fields):
    return {'op': 'insight.add', 'insight': {
        'id': ident, 'node': target, 'statement': 'Diverse batches kept late proposals novel.',
        'polarity': 'supports', 'situation': 'Late proposals collapse onto few scaffolds.',
        'scenario': 'mol-denovo-300', 'support': {'campaign': 'TEST', 'round': 3, 'node_ids': ['n-' + 'a' * 12]},
        **fields}}


class KnowledgeTreeTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.tree = kt.KnowledgeTree(Path(self.directory.name) / 'tree')
        self.tree.register_scenario(SCENARIO, forbidden_terms=FORBIDDEN)

    def write(self, *ops, base=None, reason='Curate placed this round\'s structural insight.', **extra):
        return self.tree.append({'base_seq': self.tree.latest() if base is None else base,
                                 'author': {'role': 'curate', 'campaign': 'TEST'}, 'reason': reason,
                                 'ops': list(ops)}, forbidden_terms=FORBIDDEN, **extra)

    def test_roots_are_families_and_children_hang_below_them(self):
        self.write(node('f-allocation'), node('m-batch-diversity', 'f-allocation', situations=['Proposals collapse.']),
                   insight('i-diverse', 'm-batch-diversity'))
        state = self.tree.view()
        self.assertEqual(state['seq'], 1)
        self.assertEqual(kt.children(state, None), ['f-allocation'])
        self.assertEqual(kt.path(state, 'm-batch-diversity'), ['f-allocation', 'm-batch-diversity'])
        self.assertIn('  - `m-batch-diversity`', kt.outline(state))
        card = (self.tree.root / 'cards/m-batch-diversity.md').read_text()
        self.assertIn('Path: Name of f-allocation > Name of m-batch-diversity', card)
        self.assertIn('[supports] Diverse batches kept late proposals novel.', card)

    def test_a_node_moves_up_or_down_but_never_below_itself(self):
        self.write(node('f-a'), node('f-b'), node('k-child', 'f-a'))
        self.write({'op': 'node.move', 'id': 'k-child', 'parent': None})
        self.assertIsNone(self.tree.view()['nodes']['k-child']['parent'])
        self.write({'op': 'node.move', 'id': 'f-a', 'parent': 'f-b'})
        self.write({'op': 'node.move', 'id': 'k-child', 'parent': 'f-a'})
        with self.assertRaisesRegex(ProtocolError, 'below itself'):
            self.write({'op': 'node.move', 'id': 'f-b', 'parent': 'k-child'})

    def test_a_merge_leaves_an_alias_and_carries_children_insights_and_links(self):
        self.write(node('f-a'), node('f-b'), node('k-child', 'f-a'), node('k-other', related=['f-a']),
                   insight('i-one', 'f-a'))
        self.write({'op': 'node.merge', 'id': 'f-a', 'into': 'f-b'})
        state = self.tree.view()
        self.assertEqual(kt.resolve(state, 'f-a'), 'f-b')
        self.assertEqual(state['nodes']['k-child']['parent'], 'f-b')
        self.assertEqual(state['insights']['i-one']['node'], 'f-b')
        self.assertEqual(state['nodes']['k-other']['related'], ['f-b'])
        self.assertFalse((self.tree.root / 'cards/f-a.md').exists())
        # An old reference resolves to the merge target.
        self.write(node('k-new', 'f-a'))
        self.assertEqual(self.tree.view()['nodes']['k-new']['parent'], 'f-b')
        with self.assertRaisesRegex(ProtocolError, 'outside its own subtree'):
            self.write({'op': 'node.merge', 'id': 'f-b', 'into': 'k-child'})

    def test_retiring_needs_an_empty_node(self):
        self.write(node('f-a'), node('k-child', 'f-a'), insight('i-one', 'k-child'))
        with self.assertRaisesRegex(ProtocolError, 'children'):
            self.write({'op': 'node.retire', 'id': 'f-a'})
        with self.assertRaisesRegex(ProtocolError, 'insights'):
            self.write({'op': 'node.retire', 'id': 'k-child'})
        self.write({'op': 'insight.retract', 'id': 'i-one'}, {'op': 'node.retire', 'id': 'k-child'})
        self.assertEqual(self.tree.view()['nodes']['k-child']['status'], 'retired')

    def test_nodes_and_insights_improve_by_revision(self):
        self.write(node('f-a'), node('f-b'), insight('i-one', 'f-a'))
        self.write({'op': 'node.revise', 'id': 'f-a', 'fields': {'recipe': 'Select each batch by determinant.'}},
                   {'op': 'insight.revise', 'id': 'i-one', 'fields': {'node': 'f-b', 'polarity': 'tradeoff'},
                    'support': {'campaign': 'TEST', 'round': 4, 'node_ids': ['n-' + 'b' * 12]}})
        state = self.tree.view()
        self.assertEqual((state['nodes']['f-a']['recipe'], state['nodes']['f-a']['revision']),
                         ('Select each batch by determinant.', 2))
        self.assertEqual(state['insights']['i-one']['node'], 'f-b')
        self.assertEqual(state['insights']['i-one']['support']['node_ids'], ['n-' + 'a' * 12, 'n-' + 'b' * 12])
        with self.assertRaisesRegex(ProtocolError, 'own insight'):
            self.write({'op': 'insight.revise', 'id': 'i-one', 'fields': {'polarity': 'open'},
                        'support': {'campaign': 'OTHER', 'node_ids': []}})

    def test_transferable_text_names_no_objective_and_no_experiment(self):
        cases = [node('f-a', principle='Works well on deco_hop.'),
                 node('f-a', situations=['Seen in n-' + 'c' * 12 + '.']),
                 insight('i-x', 'f-z', statement='MEDIAN_2 improved.')]
        self.write(node('f-z'))
        for op in cases:
            with self.subTest(op=op), self.assertRaises(ProtocolError) as caught:
                self.write(op)
            # The refusal never repeats the Objective's name.
            self.assertNotIn('deco_hop', str(caught.exception).lower())
            self.assertNotIn('median_2', str(caught.exception).lower())
        with self.assertRaisesRegex(ProtocolError, 'reason names an Objective'):
            self.write(node('k-ok'), reason='Learned on deco_hop.')
        with self.assertRaisesRegex(ProtocolError, 'unknown experiment node'):
            self.write(insight('i-y', 'f-z'), known_experiment_nodes=['n-' + 'b' * 12])

    def test_a_patch_is_whole_or_nothing_and_needs_its_parts(self):
        with self.assertRaisesRegex(ProtocolError, 'op 2'):
            self.write(node('f-a'), node('k-orphan', 'f-missing'))
        self.assertEqual(self.tree.latest(), 0)
        self.write(node('f-a'))
        for ops, message in (([{'op': 'node.split', 'id': 'f-a'}], 'is not one of'),
                             ([node('bad id')], 'needs an ID'),
                             ([insight('i-z', 'f-a', scenario='unknown-scenario')], 'registered scenario'),
                             ([insight('i-z', 'f-a', polarity='great')], 'polarity')):
            with self.subTest(message=message), self.assertRaisesRegex(ProtocolError, message):
                self.write(*ops)
        with self.assertRaisesRegex(ProtocolError, 'reason'):
            self.write(node('f-a'), reason=' ')
        with self.assertRaisesRegex(ProtocolError, 'base_seq'):
            self.write(node('k-new'), base=5)

    def test_concurrent_writers_conflict_only_on_the_same_objects(self):
        self.write(node('f-a'), node('f-b'))
        base = self.tree.latest()
        self.write({'op': 'node.revise', 'id': 'f-a', 'fields': {'recipe': 'First writer.'}}, base=base)
        with self.assertRaises(kt.KnowledgeConflict) as caught:
            self.write({'op': 'node.revise', 'id': 'f-a', 'fields': {'recipe': 'Second writer.'}}, base=base)
        self.assertEqual(caught.exception.seq, 2)
        # A writer that touched other objects applies on top.
        self.write({'op': 'node.revise', 'id': 'f-b', 'fields': {'recipe': 'Independent.'}}, base=base)
        self.assertEqual(self.tree.view()['nodes']['f-a']['recipe'], 'First writer.')

    def test_resubmitting_a_patch_applies_it_once(self):
        first = self.write(node('f-a'))
        again = self.write(node('f-a'), base=0)
        self.assertEqual((again['seq'], again['already_applied']), (first['seq'], True))
        self.assertEqual(self.tree.latest(), 1)

    def test_a_pinned_sequence_replays_and_the_cache_matches_the_fold(self):
        self.write(node('f-a'))
        self.write({'op': 'node.revise', 'id': 'f-a', 'fields': {'name': 'Renamed'}})
        self.assertEqual(self.tree.view(1)['nodes']['f-a']['name'], 'Name of f-a')
        (self.tree.root / 'tree.json').unlink()
        rebuilt = self.tree.view()
        self.assertEqual(rebuilt['nodes']['f-a']['name'], 'Renamed')
        self.write(node('k-b'))
        self.assertEqual(read_json(self.tree.root / 'tree.json')['seq'], 3)
        with self.assertRaisesRegex(ProtocolError, 'does not exist'):
            self.tree.view(9)

    def test_a_scenario_is_registered_once(self):
        self.tree.register_scenario(SCENARIO)
        with self.assertRaisesRegex(ProtocolError, 'new scenario'):
            self.tree.register_scenario({**SCENARIO, 'budget': {'oracle_calls_per_objective': 100}})
        with self.assertRaisesRegex(ProtocolError, 'names an Objective'):
            self.tree.register_scenario({**SCENARIO, 'scenario_id': 'other', 'summary': 'Optimizes deco_hop.'},
                                        forbidden_terms=FORBIDDEN)

    def test_search_finds_the_node_that_addresses_a_situation(self):
        self.write(node('f-a', situations=['Surrogate uncertainty collapses in the high-score region.']),
                   node('f-b', situations=['Late proposals collapse onto few scaffolds.']),
                   insight('i-one', 'f-b'))
        found = kt.search(self.tree.view(), 'proposals collapse onto scaffolds late in the search')
        self.assertEqual(found[0]['id'], 'f-b')
        self.assertEqual(found[0]['insights'][0]['id'], 'i-one')
        self.assertEqual(kt.search(self.tree.view(), 'nothing relevant here zzz'), [])

    def test_the_command_line_reads_outline_card_and_search(self):
        import json
        import subprocess
        import sys
        self.write(node('f-a', situations=['Late proposals collapse onto few scaffolds.']), insight('i-one', 'f-a'))
        script = Path(__file__).resolve().parents[1] / 'src/protocol/knowledge_tree.py'

        def run(command, *args):
            return subprocess.run([sys.executable, str(script), command, '--tree', str(self.tree.root), *args],
                                  text=True, capture_output=True)
        self.assertIn('`f-a` Name of f-a', run('outline').stdout)
        self.assertIn('## Insights', run('show', 'f-a').stdout)
        self.assertEqual(json.loads(run('search', 'scaffolds collapse').stdout)[0]['id'], 'f-a')
        missing = run('show', 'f-missing')
        self.assertEqual(missing.returncode, 2)
        self.assertIn('unknown knowledge node', missing.stderr)


if __name__ == '__main__':
    unittest.main()
