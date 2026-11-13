"""The catalog as a background experiment index: tree first, then on-demand query and location."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, catalog_query, contexts, read_json, write_json
from src.protocol.policy_core import knowledge_campaign as kc
from src.protocol.policy_core.catalog import CatalogStore
from tests.test_knowledge_tree import SCENARIO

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

    def join_tree(self):
        """Join the campaign to a tree whose one mechanism holds CHILD, by an accepted node curation."""
        write_json(self.policy / 'knowledge/settings.json', {'tree': 'knowledge/shared', 'scenario_id': 'mol-denovo-300',
                                                            'read_foreign': True, 'write': True})
        tree = kc.tree(self.policy)
        tree.register_scenario(SCENARIO)
        tree.append({'base_seq': 0, 'reason': 'Seed the tree.', 'author': {'role': 'migration', 'campaign': 'TEST'},
                     'ops': [{'op': 'node.create', 'node': {'id': 'f-allocation', 'parent': None, 'name': 'Allocation',
                                                            'principle': 'Spend evaluations well.'}},
                             {'op': 'node.create', 'node': {'id': 'm-batches', 'parent': 'f-allocation',
                                                            'name': 'Diverse batches', 'principle': 'Pick batches jointly.'}}]})
        patch = tree.append({'base_seq': 1, 'reason': 'Record the batch insight.',
                             'author': {'role': 'curate', 'campaign': 'TEST'}, 'ops': [{'op': 'insight.add', 'insight': {
                                 'id': 'i-batches-novelty', 'node': 'm-batches', 'statement': 'Diverse batches kept novelty.',
                                 'polarity': 'supports', 'situation': 'Late proposals collapse onto few scaffolds.',
                                 'scenario': 'mol-denovo-300',
                                 'support': {'campaign': 'TEST', 'round': 3, 'node_ids': [CHILD]}}}]})
        write_json(self.policy / 'knowledge/curate/r0003-00-improve-L01.json',
                   {'status': 'accepted', 'node_id': CHILD, 'seq': patch['seq'], 'patch_id': patch['patch_id']})
        return tree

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
        with self.assertRaisesRegex(ProtocolError, 'knowledge tree'):
            self.ids(not_in_tree=True)

    def test_a_round_pins_the_version_it_queries(self):
        self.node('n-' + 'e' * 12, LATE, .62, 'A later change', 'add', round_number=6)
        newer = self.store.publish(self.store.stage(self.store.build()))['version']
        self.assertEqual(len(self.ids()), 5)
        self.assertEqual(len(self.ids(version=self.version)), 4, 'the pinned version does not see later experiments')
        self.assertNotEqual(newer, self.version)

    def test_the_tree_says_which_experiments_it_holds(self):
        self.join_tree()
        rows = {row['node_id']: row for row in catalog_query.query(self.policy)['rows']}
        self.assertEqual(rows[CHILD]['knowledge_nodes'], ['m-batches'])
        self.assertEqual(rows[CHILD]['insights'], ['i-batches-novelty'], 'the insight that cites it as support')
        self.assertTrue(rows[CHILD]['in_tree'])
        self.assertFalse(rows[LATE]['in_tree'])
        self.assertEqual((rows[LATE]['knowledge_nodes'], rows[LATE]['insights']), ([], []))
        self.assertEqual(self.ids(not_in_tree=True), [LATE, OTHER, ROOT])
        self.assertEqual(self.ids(tree_node='m-batches'), [CHILD])
        self.assertEqual(self.ids(tree_node='f-allocation'), [CHILD], 'a family holds what its mechanisms hold')
        self.assertEqual(self.ids(mechanism='m-batches'), [CHILD], 'a tree node is a mechanism reference too')
        with self.assertRaisesRegex(ProtocolError, 'not a node of this knowledge tree'):
            self.ids(tree_node='m-absent')

    def test_in_a_tree_campaign_a_tree_node_is_the_mechanism_reference(self):
        from src.protocol.policy_core import catalog_maintenance
        self.join_tree()
        tree = kc.tree(self.policy)
        tree.append({'base_seq': 2, 'reason': 'A node Curate created.', 'author': {'role': 'curate', 'campaign': 'TEST'},
                     'ops': [{'op': 'node.create', 'node': {'id': 'k-replay', 'parent': 'f-allocation', 'name': 'Replay',
                                                            'principle': 'Reuse accepted scaffolds.'}}]})
        release = self.store.current()
        known = kc.live_nodes(self.policy)
        self.assertEqual(known, {'f-allocation', 'm-batches', 'k-replay'})
        resolve = lambda refs, **kw: catalog_maintenance.resolve_mechanisms(
            release, refs, ambiguous='ambiguous', unknown='unknown reference', **kw)
        self.assertEqual(resolve(['k-replay', 'm-batches'], known=known), ['k-replay', 'm-batches'])
        with self.assertRaisesRegex(ProtocolError, 'unknown reference'):
            resolve(['k-replay'])
        with self.assertRaisesRegex(ProtocolError, 'unknown reference'):
            resolve(['k-retired'], known=known)
        # The catalog then files the experiment under that tree node and finds it there.
        self.node('n-' + 'e' * 12, LATE, .63, 'Scaffold replay', 'add', round_number=6)
        record = read_json(self.policy / 'nodes' / ('n-' + 'e' * 12 + '.json'))
        record['research_intent']['mechanism_ids'] = ['k-replay']
        write_json(self.policy / 'nodes' / ('n-' + 'e' * 12 + '.json'), record)
        self.store.publish(self.store.stage(self.store.build()))
        self.assertEqual(self.ids(mechanism='k-replay'), ['n-' + 'e' * 12])
        self.assertEqual(self.ids(tree_node='k-replay'), ['n-' + 'e' * 12])
        # It sits under that node, but no insight cites it yet: the tree does not hold it.
        row = catalog_query.query(self.policy, nodes=['n-' + 'e' * 12])['rows'][0]
        self.assertEqual((row['knowledge_nodes'], row['insights'], row['in_tree']), (['k-replay'], [], False))
        self.assertIn('n-' + 'e' * 12, self.ids(not_in_tree=True))
        (self.policy / 'knowledge/settings.json').unlink()
        self.assertEqual(kc.live_nodes(self.policy), set())

    # -- locate -----------------------------------------------------------------

    def test_locate_traces_a_support_to_the_experiment_its_code_and_its_reports(self):
        self.join_tree()
        found = catalog_query.locate(self.policy, CHILD)
        self.assertEqual((found['campaign'], found['parent_id']), ('TEST', ROOT))
        self.assertIn('Determinantal', found['intent']['mechanism'])
        paths = found['paths']
        for key in ('record', 'observation', 'curation', 'analysis', 'source', 'candidate_directory'):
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

    def test_a_tree_campaign_reads_the_tree_first_and_asks_the_catalog_on_demand(self):
        self.join_tree()
        ticket = {'parent_node_id': ROOT, 'round': 6, 'knowledge_basis': {'node_ids': ['m-batches']}}
        for role, reads in (('search_policy', 'outline'), ('improve', 'cards')):
            context = self.request(role, ticket if role == 'improve' else None)
            knowledge = context['knowledge']
            self.assertIn(reads, knowledge)
            self.assertIn('Read the tree first', knowledge['order'])
            self.assertIn('research_catalog.py --run-tag CAMPAIGN locate NODE_ID', knowledge['trace'])
            catalog = context['catalog']
            self.assertEqual(set(catalog), {'version', 'role', 'when_to_query', 'query', 'locate', 'locate_note'})
            self.assertEqual(catalog['version'], self.version)
            self.assertIn(f'--run-tag TEST query --version {self.version}', catalog['query'])
            self.assertNotIn('--view', catalog['query'], 'a design role reads what the campaign lets it read')
            self.assertIsNone(context['evidence_index']['catalog_path'], 'no handle on the whole catalog')
            # Nothing was pulled in from the catalog: only what the task itself names.
            self.assertNotIn(OTHER, context['evidence_view']['nodes'])
        planning = self.request('search_policy')['knowledge']
        self.assertEqual(planning['tried_here'], {'m-batches': [CHILD]})
        support = "support TEST round 3: " + CHILD
        self.assertIn(support, self.request('improve', ticket)['knowledge']['cards']['m-batches'])
        # Analyze reads real names and does not read the tree, but asks the same index.
        analyze = self.request('analyze', {'parent_node_id': ROOT})
        self.assertNotIn('knowledge', analyze)
        self.assertIn('--view real', analyze['catalog']['locate'])
        smaller = len(json.dumps(self.request('search_policy')['catalog']))
        (self.policy / 'knowledge/settings.json').unlink()
        self.assertLess(smaller, len(json.dumps(self.request('search_policy')['catalog'])))

    def test_a_task_that_names_no_tree_node_starts_from_the_outline(self):
        self.join_tree()
        knowledge = self.request('improve', {'parent_node_id': ROOT, 'round': 6})['knowledge']
        self.assertEqual(knowledge['cards'], {})
        self.assertIn('`m-batches` Diverse batches', knowledge['outline'])
        self.assertIn('search|show|outline', knowledge['read'])
        targeted = self.request('improve', {'parent_node_id': ROOT, 'round': 6,
                                            'knowledge_basis': {'node_ids': ['m-batches']}})['knowledge']
        self.assertNotIn('outline', targeted, 'the cards the task targets are enough to start from')

    def test_an_anonymized_campaign_traces_with_labels_whichever_campaign_it_enters(self):
        self.join_tree()
        write_json(self.policy / 'catalog/settings.json', {'anonymize_objectives': True})
        context = self.request('search_policy')
        self.assertIn('locate NODE_ID --view labelled', context['knowledge']['trace'])
        self.assertIn('--view labelled', context['catalog']['locate'])
        self.assertIn('--view labelled', context['catalog']['query'])
        # Analyze reads real names under the same setting, as before.
        self.assertIn('--view real', self.request('analyze', {'parent_node_id': ROOT})['catalog']['query'])

    def test_a_knowledge_basis_records_everything_that_was_adopted(self):
        from src.protocol.policy_core import validate_payload
        tree = self.join_tree()
        foreign = 'n-' + '9' * 12
        tree.append({'base_seq': 2, 'reason': 'Another campaign wrote.', 'author': {'role': 'curate', 'campaign': 'OTHER'},
                     'ops': [{'op': 'insight.add', 'insight': {
                         'id': 'i-batches-foreign', 'node': 'm-batches', 'statement': 'Joint picks failed with tiny pools.',
                         'polarity': 'refutes', 'situation': 'The proposal pool is smaller than the batch.',
                         'scenario': 'mol-denovo-300',
                         'support': {'campaign': 'OTHER', 'round': 2, 'node_ids': [foreign]}}}]})
        basis = {'node_ids': ['m-batches'], 'insight_ids': ['i-batches-novelty', 'i-batches-foreign'],
                 # OTHER was not in the tree and came from a catalog query; the foreign one from a traced support.
                 'experiment_node_ids': [CHILD, OTHER, foreign],
                 'literature': [{'title': 'Determinantal point processes for batch selection',
                                 'url': 'https://example.org/dpp-batches',
                                 'finding': 'Joint selection keeps batches diverse at equal cost.',
                                 'applicability': 'Applies when the proposal pool exceeds the batch size.'}],
                 'how_used': 'Reuses joint batch selection, with the pool-size condition the counterexample showed.'}
        validate_payload('knowledge_basis', basis, label='knowledge basis')
        kc.check_basis(self.policy, basis)
        with self.assertRaisesRegex(ProtocolError, 'did not record and no live insight cites'):
            kc.check_basis(self.policy, {**basis, 'experiment_node_ids': ['n-' + '8' * 12]})
        with self.assertRaisesRegex(ProtocolError, 'at least one knowledge node or insight'):
            kc.check_basis(self.policy, {'experiment_node_ids': [CHILD], 'how_used': basis['how_used']})

    def test_node_mode_curate_asks_the_catalog_with_labels(self):
        self.join_tree()
        ticket = {'ticket_id': 'r0005-00-improve-L01', 'round': 5, 'kind': 'improve', 'status': 'completed',
                  'node_id': LATE, 'parent_node_id': CHILD, 'objective': 'Replay accepted scaffolds.'}
        view = {'nodes': {p.stem: read_json(p) for p in (self.policy / 'nodes').glob('*.json')}}
        request = kc.context(self.policy, self.snapshot, view, ticket)
        self.assertIn('--view labelled', request['catalog']['query'])
        self.assertIn('--not-in-tree', request['catalog']['query'])
        self.assertNotIn('deco_hop', json.dumps(request))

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
