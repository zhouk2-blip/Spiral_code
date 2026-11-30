"""The catalog as a background experiment index: tree first, then on-demand query and location."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, contexts, read_json, write_json
from src.protocol.policy_core.catalog import query as catalog_query
from src.protocol.policy_core.catalog import CatalogStore

REPO = Path(__file__).resolve().parents[1]
ROOT, CHILD, OTHER, LATE = ('n-' + letter * 12 for letter in 'abcd')


class CatalogQueryTest(unittest.TestCase):
    """One campaign joined to a tree: CHILD is recorded in the tree, OTHER and LATE are not."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.repo = Path(self.directory.name)
        write_json(self.repo / 'data/benchmark_tasks.json', {'tasks': [{'slug': 'deco_hop'}]})
        self.policy = self.repo / 'runs/TEST/policy'
        self.run = self.policy.parent
        self.snapshot = {'round': 5, 'stage': 'research_in_depth', 'campaign_status': 'research_in_depth',
                         'tickets': {}, 'lineages': {'L01': {'anchor': ROOT}},
                         'settings': {'search_seeds': [0, 1, 2], 'confirmation_seeds': [811],
                                      'task_ids': ['deco_hop'],
                                      'minimum_mean_effect_by_stage': {'discovery': .002, 'research_in_depth': .002}}}
        write_json(self.policy / 'snapshot.json', self.snapshot)
        self.node(ROOT, None, .50, 'Latent proposal loop', 'root', round_number=1)
        self.node(CHILD, ROOT, .60, 'Determinantal batch selection keeps late novelty', 'add', round_number=3)
        self.node(OTHER, ROOT, .45, 'Thompson sampling over an ensemble surrogate', 'modify', round_number=4,
                  result='refuted')
        self.node(LATE, CHILD, .61, 'Replay buffer of accepted scaffolds on deco_hop', 'add', round_number=5)
        self.store = CatalogStore(self.policy)
        self.store.publish(self.store.stage(self.store.build()))
        self.version = self.store.current()['version']

    def node(self, nid, parent, score, mechanism, direction, *, round_number, result='confirmed'):
        record = {'node_id': nid, 'parent_id': parent, 'lineage_id': 'L01', 'stage': 'research_in_depth',
                  'code_hash': nid, 'created_at': '2026-01-01', 'role': 'improve',
                  'research_intent': {'mechanism': mechanism, 'mechanism_signature': mechanism.lower()[:24],
                                      'direction': direction, 'implementation_change': 'Change the batch rule.',
                                      'activation_observables': [], 'falsifier': 'no change in late novelty',
                                      'applicability_conditions': ['late-stage proposals']},
                  'activation_evidence': {'finding_summary': {'headline': f'{mechanism} changed deco_hop behaviour.'}},
                  'mechanism_result': result, 'anchor_eligibility': 'candidate', 'execution_status': 'ok',
                  'aggregate_score': {'complete': True, 'macro_mean': score}}
        write_json(self.policy / 'nodes' / f'{nid}.json', record)
        write_json(self.policy / 'curate/observations' / f'{nid}.json',
                   {'node_id': nid, 'round': round_number, 'mechanism_result': result})
        directory = self.run / 'nodes' / nid
        directory.mkdir(parents=True)
        (directory / 'optimize.py').write_text(f'# {mechanism}\n')
        write_json(directory / 'analysis.json', {'node_id': nid, 'note': 'deco_hop moved most'})
        for seed in (0, 1, 2, 811):
            if seed != 811:
                write_json(self.policy / 'replicas' / nid / f'seed-{seed}.json', {
                    'seed': seed, 'execution_status': 'ok', 'macro_score': score, 'per_task_scores': {'deco_hop': score},
                    'oracle_receipt': {'suggestion_batch_size': 10, 'budget_per_task': 300, 'total_calls': 300},
                    'resource_receipt': {'task_timeout_seconds': 3600, 'node_timeout_seconds': 4500}})
            seed_dir = directory / f'seed-{seed}'
            (seed_dir / 'trajectories').mkdir(parents=True)
            write_json(seed_dir / 'summary.json', {'seed': seed, 'macro': score})
            (seed_dir / 'run.log').write_text('evaluating deco_hop\n')
            (seed_dir / 'trajectories' / 'deco_hop.jsonl').write_text('{}\n')


    def ids(self, **filters):
        return [row['node_id'] for row in catalog_query.query(self.policy, **filters)['rows']]

    # -- query ------------------------------------------------------------------

    def test_a_query_returns_compact_rows_most_recent_first(self):
        result = catalog_query.query(self.policy)
        self.assertEqual([row['node_id'] for row in result['rows']], [LATE, OTHER, CHILD, ROOT])
        self.assertEqual((result['version'], result['matched'], result['campaign']), (self.version, 4, 'TEST'))
        row = result['rows'][2]
        self.assertEqual((row['parent_id'], row['round'], row['direction']), (ROOT, 3, 'add'))
        self.assertEqual(row['result']['mechanism_result'], 'confirmed')
        self.assertTrue(row['score']['paired_complete'])
        self.assertAlmostEqual(row['score']['paired_mean_delta'], .10)
        self.assertEqual(row['profile']['batch'], 10)
        self.assertEqual(row['conditions'], ['late-stage proposals'])
        self.assertEqual(set(row['claims']), {'execution', 'direct_behavior', 'downstream_behavior', 'score',
                                              'contribution'})
        # A row is an index line: it carries no source manifest, no claim text and no mechanism catalogue.
        self.assertLess(len(json.dumps(result)), len((self.store.version_dir(self.version) / 'catalog.json').read_text()))
        self.assertNotIn('in_tree', row, 'a campaign with no tree reports no tree position')

    def test_filters_answer_what_was_tried_on_a_parent_and_under_which_conditions(self):
        self.assertEqual(self.ids(parent=ROOT), [OTHER, CHILD])
        self.assertEqual(self.ids(parent=ROOT, result='refuted'), [OTHER])
        self.assertEqual(self.ids(rounds='4-5'), [LATE, OTHER])
        self.assertEqual(self.ids(direction='modify'), [OTHER])
        self.assertEqual(self.ids(nodes=[ROOT, LATE]), [LATE, ROOT])
        self.assertEqual(self.ids(text='ensemble surrogate sampling'), [OTHER])
        # Any shared word matches; the closest wording comes first.
        ranked = catalog_query.query(self.policy, text='determinantal batch selection', parent=ROOT)['rows']
        self.assertEqual([(row['node_id'], row['words_matched']) for row in ranked], [(CHILD, 3), (OTHER, 1)])
        self.assertEqual(self.ids(mechanism='m-' + 'b' * 12), [CHILD], 'a catalog identity resolves')
        self.assertEqual(self.ids(limit=1), [LATE])
        self.assertEqual(catalog_query.query(self.policy, limit=1)['matched'], 4)
        with self.assertRaisesRegex(ProtocolError, 'range'):
            self.ids(rounds='three')
        with self.assertRaisesRegex(ProtocolError, 'hypothesis tree'):
            self.ids(not_in_tree=True)

    def test_a_round_pins_the_version_it_queries(self):
        self.node('n-' + 'e' * 12, LATE, .62, 'A later change', 'add', round_number=6)
        newer = self.store.publish(self.store.stage(self.store.build()))['version']
        self.assertEqual(len(self.ids()), 5)
        self.assertEqual(len(self.ids(version=self.version)), 4, 'the pinned version does not see later experiments')
        self.assertNotEqual(newer, self.version)


    def test_a_hypothesis_query_follows_descendants_in_the_pinned_release(self):
        from src.protocol.policy_core import hypotheses
        tree = hypotheses.initialize('What explains the outcome?')
        tree['nodes']['h-ranking'] = hypotheses.node('root', 'L01', 'Does ranking change?')
        tree['nodes']['h-ranking']['experiments']['rank'] = {
            'attempts': {'run': {'node_id': CHILD}}}
        self.snapshot['hypothesis_tree'] = tree
        write_json(self.policy / 'snapshot.json', self.snapshot)
        self.store.publish(self.store.stage(self.store.build()))
        self.assertEqual(self.ids(tree_node='root'), [CHILD])
        self.assertEqual(self.ids(tree_node='h-ranking'), [CHILD])
        self.assertNotIn(CHILD, self.ids(not_in_tree=True))
        self.assertEqual(self.ids(version=self.version, tree_node='h-ranking'), [])
        with self.assertRaisesRegex(ProtocolError, 'unknown hypothesis'):
            self.ids(tree_node='h-foreign')

    # -- locate -----------------------------------------------------------------

    def test_locate_traces_a_support_to_the_experiment_its_code_and_its_reports(self):
        found = catalog_query.locate(self.policy, CHILD)
        self.assertEqual((found['campaign'], found['parent_id']), ('TEST', ROOT))
        self.assertIn('Determinantal', found['intent']['mechanism'])
        paths = found['paths']
        for key in ('record', 'observation', 'analysis', 'source', 'candidate_directory'):
            self.assertTrue(Path(paths[key]).exists(), key)
        self.assertEqual(Path(paths['source']).read_text(), '# Determinantal batch selection keeps late novelty\n')
        self.assertEqual([seed['seed'] for seed in found['seeds']], [0, 1, 2], 'confirmation evidence is never located')
        for seed in found['seeds']:
            for key in ('summary', 'log', 'replica'):
                self.assertTrue(Path(seed[key]).is_file())
            self.assertEqual(len(seed['trajectories']), 1)
        self.assertEqual(found['parent'], {'node_id': ROOT, 'source': str(self.run / 'nodes' / ROOT / 'optimize.py')})
        with self.assertRaisesRegex(ProtocolError, 'no recorded experiment'):
            catalog_query.locate(self.policy, 'n-' + 'f' * 12)

    def test_locate_needs_no_catalog_so_a_foreign_support_resolves(self):
        other = self.repo / 'runs/OTHER/policy'
        write_json(other / 'snapshot.json', self.snapshot)
        write_json(other / 'nodes' / f'{ROOT}.json', read_json(self.policy / 'nodes' / f'{ROOT}.json'))
        found = catalog_query.locate(other, ROOT)
        self.assertEqual(found['campaign'], 'OTHER')
        self.assertIsNone(found['paths']['source'], 'a missing artifact is reported, not invented')

    def test_a_labelled_view_names_no_objective_and_serves_no_raw_store(self):
        labelled = catalog_query.labelled(catalog_query.locate(self.policy, CHILD), self.policy)
        text = json.dumps(labelled)
        self.assertNotIn('deco_hop', text)
        self.assertIn('objective-A', text)
        self.assertIn('policy/views/', labelled['paths']['source'])
        record = Path(labelled['paths']['record'])
        self.assertIn('policy/views/_store', str(record))
        self.assertNotIn('deco_hop', record.read_text())
        self.assertIn('Determinantal', record.read_text(), 'the labelled copy is the whole record')
        self.assertTrue(all(seed['replica'] is None for seed in labelled['seeds']))
        self.assertTrue(Path(labelled['seeds'][0]['summary']).is_file())
        rows = catalog_query.labelled(catalog_query.query(self.policy), self.policy)
        self.assertNotIn('deco_hop', json.dumps(rows))
        # The view follows the campaign unless a reader states what it may see.
        self.assertFalse(catalog_query.view_for(self.policy, 'auto'))
        write_json(self.policy / 'catalog/settings.json', {'anonymize_objectives': True})
        self.assertTrue(catalog_query.view_for(self.policy, 'auto'))
        self.assertFalse(catalog_query.view_for(self.policy, 'real'))
        self.assertTrue(catalog_query.view_for(self.policy, 'labelled'))

    # -- the request ------------------------------------------------------------

    def request(self, role, ticket=None):
        view = {'nodes': {p.stem: read_json(p) for p in (self.policy / 'nodes').glob('*.json')},
                'clusters': {}, 'observations': {}, 'blueprints': {}, 'blueprint_history': {}, 'by_lineage': {}}
        raw = {'current_anchor': ROOT, 'selected_lineage': 'L01'}
        return contexts.compact_context(role, raw, self.policy, self.snapshot, ticket, view)

    def test_without_a_tree_the_request_still_carries_its_catalog_slice(self):
        context = self.request('search_policy')
        for key in ('family_navigation', 'mechanisms', 'evidence', 'contribution_gaps', 'detail_path'):
            self.assertIn(key, context['catalog'])
        self.assertTrue(context['evidence_index']['catalog_path'])
        self.assertNotIn('knowledge', context)


    # -- the command line --------------------------------------------------------

    def cli(self, *args):
        done = subprocess.run([sys.executable, str(REPO / 'src/protocol/research_catalog.py'), '--repo', str(self.repo),
                               '--run-tag', 'TEST', *args], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_the_command_line_queries_and_locates_without_writing(self):
        before = sorted(str(p) for p in self.policy.rglob('*'))
        rows = self.cli('query', '--parent', ROOT, '--text', 'determinantal novelty')
        self.assertEqual([row['node_id'] for row in rows['rows']], [CHILD])
        self.assertIn('deco_hop', json.dumps(self.cli('locate', CHILD)), 'an open campaign reads real names')
        self.assertEqual(sorted(str(p) for p in self.policy.rglob('*')), before, 'a query changes nothing')
        labelled = self.cli('locate', CHILD, '--view', 'labelled')
        self.assertNotIn('deco_hop', json.dumps(labelled))
        failed = subprocess.run([sys.executable, str(REPO / 'src/protocol/research_catalog.py'), '--repo',
                                 str(self.repo), '--run-tag', 'TEST', 'locate', 'n-' + 'f' * 12],
                                capture_output=True, text=True)
        self.assertEqual(failed.returncode, 1)
        self.assertIn('no recorded experiment', failed.stderr)


if __name__ == '__main__':
    unittest.main()
