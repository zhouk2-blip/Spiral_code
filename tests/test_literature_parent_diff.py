"""Literature provenance through code ancestry, and Parent-relative model changes."""
import copy
import tempfile
import unittest
from pathlib import Path

from src.protocol import graph_policy as gp

from server import slot_receipts
from src.protocol.policy_core import ProtocolError, agents, bundle_changes, literature, read_json, write_json
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture

A, B, C, X = 'n-00000000000a', 'n-00000000000b', 'n-00000000000c', 'n-0000000000ff'
APPLIES = 'The Parent shows the same unconverged proposals that this source addresses.'


def reused(*node_ids, urls=('https://example.org/recipe',)):
    review = fixtures.literature_review()
    review.update(status='reused', queries=[], source_node_ids=list(node_ids))
    review['sources'] = [dict(review['sources'][0], url=url) for url in urls]
    review['adoptions'][0].update(source_url=urls[0], applicability=APPLIES)
    return review


class ReviewProvenanceTest(unittest.TestCase):
    """A holds a review, B builds on A without one, C is the new Child of B."""

    def setUp(self):
        handle = tempfile.TemporaryDirectory(); self.addCleanup(handle.cleanup)
        self.nodes = Path(handle.name) / 'policy/nodes'
        self.record(A, None, fixtures.literature_review())
        self.record(B, A)
        self.record(X, None)
        self.context = agents.context_for(
            'improve', stage='research_in_depth', require_literature_review=True, comparison_parent_id=B,
            evidence_view={'nodes': {B: {'node_id': B, 'parent_id': A}}},
            evidence_index={'known_node_ids': [A, B, X],
                            'node_path_template': str(self.nodes / '{node_id}.json')})

    def record(self, node_id, parent, review=None):
        intent = fixtures.intent()
        intent.pop('literature_review')
        if review:
            intent['literature_review'] = review
        write_json(self.nodes / f'{node_id}.json', {'node_id': node_id, 'parent_id': parent, 'research_intent': intent})

    def validate(self, review):
        return agents.validate('improve', fixtures.intent(literature_review=review), self.context)

    def test_child_reuses_the_review_its_ancestor_actually_holds(self):
        inherited = literature.inherited_review(B, self.context)
        self.assertEqual((inherited['holder_node_id'], inherited['ancestry']), (A, [B, A]))
        self.assertEqual(inherited['record_path'], str(self.nodes / f'{A}.json'))
        self.validate(reused(A))  # A is outside the compact view and read from its index record

    def test_ids_alone_are_not_sources(self):
        with self.assertRaisesRegex(agents.AgentContractError, f'no recorded literature review: {B}; its code ancestor {A}'):
            self.validate(reused(B))
        with self.assertRaisesRegex(agents.AgentContractError, f'no recorded literature review: {X}'):
            self.validate(reused(X))
        with self.assertRaisesRegex(agents.AgentContractError, 'unknown source nodes'):
            self.validate(reused('n-0000000000ee'))
        self.context['evidence_index']['known_node_ids'].append('n-0000000000ee')
        with self.assertRaisesRegex(agents.AgentContractError, 'no readable record'):
            self.validate(reused('n-0000000000ee'))

    def test_reuse_states_current_applicability_and_cites_only_reused_sources(self):
        review = reused(A)
        review['adoptions'][0].pop('applicability')
        with self.assertRaisesRegex(agents.AgentContractError, 'applicability'):
            self.validate(review)
        with self.assertRaisesRegex(agents.AgentContractError, 'only sources from the reviews it cites'):
            self.validate(reused(A, urls=('https://example.org/other',)))

    def test_cyclic_ancestry_is_refused(self):
        self.record(A, B)
        self.assertIn('cyclic', literature.inherited_review(B, self.context)['unresolved'])
        with self.assertRaisesRegex(agents.AgentContractError, 'cyclic code ancestry'):
            self.validate(reused(B))

    def test_continuation_replaces_the_literature_follow_up_contract(self):
        intent = fixtures.intent(literature_follow_up={'source_node_id': A, 'change_type': 'adjust_parameter',
                                                       'adopted_setting': '30 iterations',
                                                       'rationale': 'Extend the bounded adaptation once more.'})
        with self.assertRaisesRegex(ProtocolError, 'literature_follow_up'):
            agents.validate('improve', intent, self.context)


def bundle(directory, models=(), declared=(), locked=None):
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / 'assets.json', {'schema_version': 1, 'assets': [dict(model) for model in models]})
    (directory / 'requirements.in').write_text(''.join(line + '\n' for line in declared))
    if locked is not None:
        lock = directory / ('runs/staging/requirements.lock' if (directory / 'optimize.py').is_file() else 'requirements.lock')
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(''.join(line + '\n' for line in locked))


def model(name, digest, purpose='proposal encoder'):
    return {'name': name, 'filename': f'{name}.pt', 'sha256': digest * 64, 'size': 10,
            'source': 'https://example.org/model', 'revision': 'v1', 'license': 'MIT',
            'training_data': 'public unlabeled corpus', 'purpose': purpose, 'benchmark_labels': False}


class ParentDiffTest(unittest.TestCase):
    def setUp(self):
        handle = tempfile.TemporaryDirectory(); self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        self.parent, self.sibling, self.candidate = (self.root / name for name in ('parent', 'sibling', 'candidate'))
        bundle(self.parent, [model('encoder', 'a')], ['torch>=2'], ['torch==2.1.0', 'numpy==1.26.0'])
        bundle(self.sibling, [model('decoder', 'b')])
        (self.candidate).mkdir(); (self.candidate / 'optimize.py').write_text('variant = 1\n')

    def changes(self):
        return bundle_changes.parent_changes(self.candidate, self.parent)

    def test_sibling_model_purpose_and_dependencies_are_changes_of_this_branch(self):
        bundle(self.candidate, [model('encoder', 'a', purpose='latent decoder'), model('decoder', 'b')],
               ['torch>=2.2', 'rdkit==2024.3'], ['torch==2.2.0', 'numpy==1.26.0', 'rdkit==2024.3.1'])
        changes = self.changes()
        self.assertEqual([e['name'] for e in changes['assets']['added']], ['decoder'])
        self.assertEqual(changes['assets']['reconfigured'][0]['fields'], ['purpose'])
        self.assertEqual(changes['declared_dependencies']['added'], ['rdkit==2024.3'])
        self.assertEqual(changes['declared_dependencies']['changed'][0]['current'], 'torch>=2.2')
        self.assertEqual(changes['locked_dependencies']['added'], ['rdkit==2024.3.1'])
        self.assertEqual(changes['locked_dependencies']['changed'][0]['name'], 'torch')
        new_assets, new_dependencies = bundle_changes.introduced(changes)
        self.assertEqual(new_assets, ['decoder', 'encoder'])
        self.assertEqual(new_dependencies, ['rdkit==2024.3', 'rdkit==2024.3.1', 'torch>=2.2'])
        view = {'nodes': {'sibling': {'lineage_id': 'L01'}}}
        (self.root / 'nodes').mkdir(); self.sibling.rename(self.root / 'nodes/sibling')
        self.assertEqual(bundle_changes.lineage_uses(self.root, view, 'L01', changes), {'decoder': ['sibling']})
        self.assertEqual(bundle_changes.unregistered(changes, {'new_assets': ['decoder', 'a' * 64],
                                                               'new_dependencies': ['rdkit', 'torch']}), [])
        self.assertEqual(bundle_changes.unregistered(changes, {'new_assets': ['decoder']}),
                         ['encoder', 'rdkit==2024.3', 'rdkit==2024.3.1', 'torch>=2.2'])

    def test_removal_rename_and_lock_drift_introduce_nothing(self):
        bundle(self.candidate, [], ['torch>=2'], ['torch==2.1.1', 'numpy==1.26.0'])
        self.assertEqual(bundle_changes.introduced(self.changes()), ([], []))
        self.assertEqual(self.changes()['assets']['removed'][0]['name'], 'encoder')
        bundle(self.candidate, [model('renamed-encoder', 'a')], ['torch>=2'])
        self.assertEqual(self.changes()['assets']['renamed'][0]['previous_name'], 'encoder')
        self.assertEqual(bundle_changes.introduced(self.changes())[0], [])
        bundle(self.candidate, [model('encoder', 'c')], ['torch>=2'])
        self.assertEqual(self.changes()['assets']['replaced'][0]['previous_sha256'], 'a' * 64)
        self.assertEqual(bundle_changes.introduced(self.changes())[0], ['encoder'])


class DepthCandidateCheckTest(unittest.TestCase):
    """The same rule runs at intent binding, before sealing, and at record."""

    def setUp(self):
        self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths
        self.h.run_rounds(12, until='awaiting_human_selection')
        lineage = gp.dossiers_command(self.paths)['dossiers'][0]
        action = self.h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'Fixture.'})
        gp.human_command(self.paths, action); self.h.run_rounds(1)
        self.h.settle(gp.plan_command)
        self.reservation = gp.next_command(self.paths, 0)
        self.ticket = self.reservation['ticket']
        self.assertEqual((self.ticket['stage'], self.ticket['kind']), ('research_in_depth', 'improve'))
        snapshot = gp.load_snapshot(self.paths)
        self.sibling = next(nid for nid, node in self.paths.ledger().view('campaign', snapshot)['nodes'].items()
                            if node['lineage_id'] == lineage and nid != self.ticket['parent_node_id'])
        bundle(self.paths.run / 'nodes' / self.sibling, [model('decoder', 'b')])
        self.worktree = self.h.repo / '.worktrees/slot-0'
        self.worktree.mkdir(parents=True); (self.worktree / 'optimize.py').write_text('variant = 7\n')

    def intent(self, **overrides):
        overrides.setdefault('literature_review', fixtures.literature_review())
        payload = fixtures.intent(batch_size=self.reservation['stage_profile']['suggestion_batch_size'], **overrides)
        payload['parallel_rationale'] = 'Independent fixture handoff.'
        return payload

    def bind(self, payload, name='intent.json'):
        path = self.h.repo / name; write_json(path, payload)
        return gp.bind_intent_command(self.paths, self.ticket['ticket_id'], path)

    def test_binding_and_pre_seal_check_the_same_parent_relative_rule(self):
        bundle(self.worktree, [model('decoder', 'b')])
        brief = read_json(Path(gp.brief_command(self.paths, 0)['brief']))
        self.assertEqual(brief['context']['new_assets'], ['decoder'])
        self.assertEqual(brief['context']['lineage_asset_uses'], {'decoder': [self.sibling]})
        self.assertTrue(brief['context']['require_literature_review'])
        with self.assertRaisesRegex(ProtocolError, 'does not register'):
            self.bind(self.intent())
        self.bind(self.intent(new_assets=['decoder']))

        bundle(self.worktree, [model('decoder', 'b')], ['extra-model-lib==1'])  # added during apply
        with self.assertRaisesRegex(ProtocolError, 'does not register'):
            slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)
        with self.assertRaisesRegex(ProtocolError, 'does not register'):
            gp.check_candidate_changes(self.paths, gp.load_snapshot(self.paths), self.ticket,
                                       gp.load_snapshot(self.paths)['tickets'][self.ticket['ticket_id']]['research_intent'])
        self.bind(self.intent(new_assets=['decoder'], new_dependencies=['extra-model-lib']), 'revised.json')
        slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)

    def test_cached_weights_and_reused_sibling_review_are_legal(self):
        bundle(self.worktree, [model('decoder', 'b')])
        (self.h.repo / '.candidate-assets/objects' / ('b' * 64)).mkdir(parents=True)
        brief = read_json(Path(gp.brief_command(self.paths, 0)['brief']))
        self.assertEqual(brief['context']['cached_assets'], ['decoder'])
        sibling = read_json(self.paths.root / 'nodes' / f'{self.sibling}.json')
        source = copy.deepcopy(fixtures.literature_review())
        sibling['research_intent']['literature_review'] = source
        write_json(self.paths.root / 'nodes' / f'{self.sibling}.json', sibling)
        self.bind(self.intent(new_assets=['decoder'], literature_review=reused(self.sibling)))
        slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)

    def test_a_model_the_parent_already_carries_needs_no_new_review(self):
        bundle(self.paths.run / 'nodes' / self.ticket['parent_node_id'], [model('decoder', 'b')])
        bundle(self.worktree, [model('decoder', 'b')])
        payload = self.intent(); payload.pop('literature_review')
        self.bind(payload)
        slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)
        bundle(self.worktree, [])  # removing it triggers nothing either
        slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)


if __name__ == '__main__':
    unittest.main()
