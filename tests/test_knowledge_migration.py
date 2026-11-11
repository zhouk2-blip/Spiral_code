"""Moving a published catalog into the knowledge tree: structure, screening, review and apply."""
from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, read_json
from src.protocol.policy_core import knowledge_migration as migration
from src.protocol.policy_core import knowledge_tree as kt
from tests.test_knowledge_tree import SCENARIO

A, B = 'n-' + 'a' * 12, 'n-' + 'b' * 12
TERMS = ['deco_hop', 'median_2']


def mechanism(ident, families, lifecycle='active', **extra):
    return {'mechanism_id': ident, 'lifecycle': lifecycle, 'family_ids': families, 'name': f'Mechanism {ident}',
            'principle': f'How {ident} works.', 'intervention': 'Changes the proposal step.',
            'boundary': 'Round-40 boundary: seen on deco_hop.', 'conditions': '', 'constraints': '',
            'variants': [{'node_id': A, 'direction': 'add', 'description': 'x' * 900}] * 10, **extra}


RELEASE = {
    'version': 'v-' + '0' * 24,
    'families': {
        'f-a': {'family_id': 'f-a', 'lifecycle': 'active', 'name': 'Allocation', 'principle': 'Spend evaluations well.',
                'boundary': 'Round-46 boundary for median_2.'},
        'f-b': {'family_id': 'f-b', 'lifecycle': 'active', 'name': 'Representation', 'principle': 'Encode molecules.'},
        'f-old': {'family_id': 'f-old', 'lifecycle': 'retired', 'replaced_by': ['f-a'], 'name': 'Old', 'principle': ''}},
    'mechanisms': {
        'm-one': mechanism('m-one', ['f-a']),
        'm-two': mechanism('m-two', ['f-old', 'f-b']),
        'm-tune': mechanism('m-tune', ['f-a']),
        'm-gone': mechanism('m-gone', ['f-a'], lifecycle='retired', replaced_by=['m-tune']),
        'm-three': mechanism('m-three', ['f-b'])},
    'entries': {
        A: {'mechanism_ids': ['m-one'], 'direction': 'add', 'latest': {'mechanism_result': 'confirmed'},
            'score': {'paired_complete': True, 'paired_mean_delta': 0.01},
            'finding': {'headline': 'Diversity rose on deco_hop.'}},
        B: {'mechanism_ids': ['m-three'], 'direction': 'modify', 'latest': {'mechanism_result': 'refuted'},
            'score': {'paired_complete': False}, 'finding': {}}}}


def create(ident, parent=None, **fields):
    return {'op': 'node.create', 'node': {'id': ident, 'parent': parent, 'name': f'Neutral {ident}',
                                          'principle': f'Transferable principle of {ident}.', **fields}}


def responses():
    allocation = {'screening': [
        {'mechanism_id': 'm-one', 'decision': 'kept', 'reason': 'A batch selection rule.'},
        {'mechanism_id': 'm-two', 'decision': 'kept', 'reason': 'A representation change.'},
        {'mechanism_id': 'm-tune', 'decision': 'removed', 'reason': 'Only a pool size.', 'alias_to': 'm-one'}],
        'patch': {'reason': 'Migrate the allocation family.', 'ops': [
            create('f-a'), create('m-one', 'f-a'), create('m-two', 'f-a'),
            {'op': 'insight.add', 'insight': {
                'id': 'i-diverse', 'node': 'm-one', 'statement': 'Diverse batches kept proposals novel.',
                'polarity': 'supports', 'situation': 'Proposals collapse late.', 'scenario': 'mol-denovo-300',
                'support': {'campaign': 'TEST', 'round': None, 'node_ids': [A]}}}]}}
    representation = {'screening': [{'mechanism_id': 'm-three', 'decision': 'kept', 'reason': 'A new encoder.'}],
                      'patch': {'reason': 'Migrate the representation family.',
                                'ops': [create('f-b'), create('m-three', 'f-b')]}}
    return {'f-a': allocation, 'f-b': representation}


class KnowledgeMigrationTest(unittest.TestCase):
    def setUp(self):
        self.requests = migration.requests(RELEASE, campaign='TEST', scenario_id='mol-denovo-300', terms=TERMS)
        self.by_root = {request['root']['family_id']: request for request in self.requests}
        self.answers = responses()

    def test_active_families_become_roots_and_retired_identities_resolve(self):
        structure = migration.legacy_structure(RELEASE)
        self.assertEqual(structure['roots'], ['f-a', 'f-b'])
        children = {c['id']: c for c in structure['children']['f-a']}
        self.assertEqual(sorted(children), ['m-one', 'm-tune', 'm-two'])
        # A retired first family resolves to its replacement; the other family becomes a related root.
        self.assertEqual(children['m-two']['related'], ['f-b'])
        self.assertEqual(structure['aliases'], {'f-old': 'f-a', 'm-gone': 'm-tune'})

    def test_a_request_is_bounded_and_names_no_objective(self):
        request = self.by_root['f-a']
        text = str(request).lower()
        self.assertNotIn('deco_hop', text)
        self.assertNotIn('median_2', text)
        first = request['mechanisms'][0]
        self.assertEqual((len(first['variants']), first['variant_count']), (migration.VARIANT_LIMIT, 10))
        self.assertLessEqual(len(first['variants'][0]['description']), migration.VARIANT_TEXT_LIMIT)
        self.assertEqual(first['outcomes'][0]['paired_mean_delta'], 0.01)

    def test_the_screening_decides_every_mechanism_inside_its_root(self):
        request, good = self.by_root['f-a'], self.answers['f-a']
        self.assertEqual(migration.check_response(request, good)['m-tune']['decision'], 'removed')
        cases = []
        missing = copy.deepcopy(good); missing['screening'].pop()
        cases.append((missing, 'omits m-tune'))
        revived = copy.deepcopy(good); revived['patch']['ops'].append(create('m-tune', 'f-a'))
        cases.append((revived, 'may not be created'))
        dropped = copy.deepcopy(good); dropped['patch']['ops'] = [op for op in dropped['patch']['ops']
                                                                   if op.get('node', {}).get('id') != 'm-two']
        cases.append((dropped, 'not created'))
        elsewhere = copy.deepcopy(good); elsewhere['screening'][2]['alias_to'] = 'm-three'
        cases.append((elsewhere, 'resolves to the root'))
        stray = copy.deepcopy(good); stray['patch']['ops'][-1]['insight']['support']['node_ids'] = [B]
        cases.append((stray, 'outside root'))
        nested = copy.deepcopy(good); nested['patch']['ops'][0]['node']['parent'] = 'f-b'
        cases.append((nested, 'no parent'))
        moving = copy.deepcopy(good); moving['patch']['ops'].append({'op': 'node.move', 'id': 'm-one', 'parent': None})
        cases.append((moving, 'only creates nodes'))
        for response, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ProtocolError, message):
                migration.check_response(request, response)

    def test_the_reviewed_migration_builds_the_tree_and_the_run_alias_table(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree = kt.KnowledgeTree(root / 'tree')
            tree.register_scenario(SCENARIO)
            pairs = [(self.by_root[r], self.answers[r]) for r in ('f-a', 'f-b')]
            report = migration.report(pairs)
            self.assertIn('Kept 3, removed 1.', report)
            self.assertIn('removed (resolves to `m-one`)', report)
            migration.apply(tree, pairs, alias_path=root / 'aliases.json', release=RELEASE, terms=TERMS)
            state = tree.view()
            self.assertEqual(kt.children(state, None), ['f-a', 'f-b'])
            self.assertEqual(kt.children(state, 'f-a'), ['m-one', 'm-two'])
            self.assertEqual(state['nodes']['m-two']['related'], ['f-b'])
            self.assertNotIn('m-tune', state['nodes'])
            aliases = read_json(root / 'aliases.json')['aliases']
            # A retired mechanism follows its replacement to where that one went.
            self.assertEqual(aliases, {'f-old': 'f-a', 'm-gone': 'm-one', 'm-tune': 'm-one'})

    def test_an_objective_name_in_curated_text_stops_the_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = kt.KnowledgeTree(Path(directory) / 'tree')
            tree.register_scenario(SCENARIO)
            answer = copy.deepcopy(self.answers['f-b'])
            answer['patch']['ops'][1]['node']['principle'] = 'Helps median_2 most.'
            with self.assertRaisesRegex(ProtocolError, 'names an Objective'):
                migration.apply(tree, [(self.by_root['f-b'], answer)], alias_path=Path(directory) / 'aliases.json',
                                release=RELEASE, terms=TERMS)
            self.assertEqual(tree.latest(), 0)

    def test_working_directory_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            written = migration.prepare(RELEASE, Path(directory), campaign='TEST', scenario_id='mol-denovo-300',
                                        terms=TERMS)
            self.assertEqual([path.stem for path in written], ['f-a', 'f-b'])
            with self.assertRaisesRegex(ProtocolError, 'no response yet'):
                migration.load_pairs(Path(directory))

    def test_objective_terms_cover_search_and_held_out_suites(self):
        terms = migration.objective_terms(Path(__file__).resolve().parents[1])
        self.assertIn('deco_hop', terms)
        self.assertIn('amlodipine_mpo', terms)


if __name__ == '__main__':
    unittest.main()
