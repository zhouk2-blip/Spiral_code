"""Shared handoff service: method proposal, Research Intent and Blueprint bindings.

Temporary campaigns only; no evaluator, oracle or real run is touched.
"""
import copy
import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from src.protocol import graph_policy as gp

from gitpush import node_archive
from src.protocol.policy_core import ProtocolError, canonical_hash, read_json, write_json
from src.protocol.policy_core import catalog, handoffs
from src.protocol.policy_core.catalog import maintenance as catalog_maintenance
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests import test_research_campaign_integration as managed_fixture


PROPOSAL = {
    'method_name': 'Shared handoff method',
    'method_thesis': 'A distinct generative paradigm for sample-efficient search.',
    'method_tags': {'paradigm': 'bayesian-optimization', 'representation': 'selfies',
                    'proposal_mechanism': 'latent-diffusion'},
    'differentiation': 'Differs from every other bound lineage in its proposal step.',
    'first_improvement_direction': 'Calibrate the surrogate variance first.',
}


class SharedHandoffTest(unittest.TestCase):
    def setUp(self):
        self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths

    # -- helpers ------------------------------------------------------------

    def write(self, name, payload):
        path = self.h.repo / name
        write_json(path, payload)
        return path

    def reserve(self, slot=0):
        self.h.settle(gp.plan_command)
        return gp.next_command(self.paths, slot)

    def intent(self, reservation, **overrides):
        layer = reservation['ticket'].get('layer_id')
        overrides.setdefault('batch_size', reservation['stage_profile']['suggestion_batch_size'])
        return fixtures.intent(observables=(f'{layer}_entropy' if layer else 'acquisition_entropy',), **overrides)

    def events(self, name):
        return [json.loads(line) for line in self.paths.events.read_text().splitlines()
                if json.loads(line)['event'] == name]

    def ticket(self, ticket_id):
        return gp.load_snapshot(self.paths)['tickets'][ticket_id]

    def journal(self, kind, ticket_id):
        return read_json(self.paths.root / f'{kind}_bindings' / f'{ticket_id}.json')

    def frozen(self):
        """Every file a rejected or replayed binding must leave untouched."""
        watched = [self.paths.snapshot, self.paths.events, *sorted(self.paths.slots.glob('slot-*')),
                   *sorted(self.paths.root.glob('*_bindings/*.json'))]
        return {str(path): path.read_bytes() for path in watched if path.is_file()}

    def stage(self, reservation, source=b'variant = 401\n'):
        ticket = reservation['ticket']
        worktree = self.h.repo / '.worktrees' / f"slot-{ticket['slot']}"
        staging = worktree / 'runs/staging'; staging.mkdir(parents=True, exist_ok=True)
        (worktree / 'optimize.py').write_bytes(source); (staging / 'requirements.lock').write_bytes(b'lock')
        for seed in ticket['seeds']:
            directory = staging / f'seed-{seed}'; directory.mkdir(exist_ok=True)
            write_json(directory / 'summary.json', fixtures.evaluator_summary(
                seed=seed, macro=.5, batch_size=reservation['stage_profile']['suggestion_batch_size']))
        return staging

    def finish(self, slot=0):
        def local_git(repo, *args):
            if args[:2] == ('worktree', 'remove'):
                shutil.rmtree(Path(args[-1]))
            return 'fixture-source'
        with patch.object(node_archive, 'git', side_effect=local_git):
            return node_archive._finalize(self.paths, slot)

    # -- 1. the three chains complete ----------------------------------------

    def test_method_proposal_reaches_root_design_apply_and_record(self):
        r = self.reserve(); tid = r['ticket']['ticket_id']
        self.assertEqual(r['ticket']['kind'], 'draft')
        bound = gp.bind_idea_command(self.paths, tid, self.write('idea.json', PROPOSAL))
        self.assertEqual(bound['binding']['state'], handoffs.COMPLETE)
        self.assertFalse(bound['already_bound'])
        plan = read_json(Path(bound['next_request']['brief']))
        self.assertEqual((plan['role'], plan['phase']), ('draft', 'plan'))
        self.assertEqual(plan['focus']['method_proposal'], PROPOSAL)

        applied = gp.bind_intent_command(self.paths, tid, self.write('intent.json', self.intent(r)))
        ticket = self.ticket(tid)
        self.assertEqual(applied['phase'], 'apply')
        self.assertEqual(applied['next_request']['brief'], applied['brief'])
        self.assertEqual(applied['intent_hash'], canonical_hash(ticket['research_intent']))
        apply = read_json(Path(applied['brief']))
        self.assertEqual(apply['context']['bound_intent'], ticket['research_intent'])
        self.assertTrue(Path(plan['request_path']).is_file(), 'the plan request stays as history')

        self.stage(read_json(self.paths.slots / 'slot-0.ticket.json'))
        analyze = read_json(Path(gp.brief_command(self.paths, 0, 'analyze')['brief']))
        write_json(Path(analyze['response_path']), fixtures.analysis(analyze['context']['node_id']))
        outcome = self.finish()
        self.assertEqual(self.ticket(tid)['status'], 'completed')
        node = read_json(self.paths.root / 'nodes' / f"{outcome['node_id']}.json")
        self.assertEqual(node['research_intent'], ticket['research_intent'])
        self.assertEqual(len(self.events('method_proposed')), 1)
        self.assertEqual(len(self.events('intent_bound')), 1)

    def test_blueprint_reaches_finetune_and_its_layer_scoped_apply(self):
        self.h.reach_finetune()
        work = self.h.settle(gp.plan_command)
        blueprints = [t['ticket_id'] for t in work['tickets'] if t['kind'] == 'blueprint']
        self.assertTrue(blueprints)
        for position, _ in enumerate(work['tickets']):
            gp.next_command(self.paths, position % 2); self.h.evaluate(position % 2, .5)
        for tid in blueprints:
            journal = self.journal('blueprint', tid)
            self.assertEqual(journal['outcome']['binding']['state'], handoffs.COMPLETE)
            self.assertIsNone(journal['outcome']['next_request'])
            self.assertEqual(self.ticket(tid)['status'], 'completed')
        self.assertFalse(list(self.paths.slots.glob('*.blueprint.json')))
        self.h.settle(gp.close_round_command)

        r = self.reserve(); tid = r['ticket']['ticket_id']
        snapshot = gp.load_snapshot(self.paths)
        lineage = snapshot['lineages'][r['ticket']['lineage_id']]
        self.assertEqual((r['ticket']['kind'], r['ticket']['layer_id']), ('improve', lineage['active_layer']))
        before = self.frozen()
        with self.assertRaisesRegex(ProtocolError, 'only a draft ticket'):
            gp.bind_idea_command(self.paths, tid, self.write('idea.json', PROPOSAL))
        foreign = next(layer for layer in lineage['layer_status'] if layer != r['ticket']['layer_id'])
        crossing = fixtures.intent(observables=(f'{foreign}_entropy',),
                                   batch_size=r['stage_profile']['suggestion_batch_size'])
        with self.assertRaisesRegex(ProtocolError, 'not the active layer'):
            gp.bind_intent_command(self.paths, tid, self.write('crossing.json', crossing))
        self.assertEqual(self.frozen(), before, 'a rejected binding writes nothing')
        applied = gp.bind_intent_command(self.paths, tid, self.write('intent.json', self.intent(r)))
        apply = read_json(Path(applied['brief']))
        self.assertEqual(apply['context']['active_layer'], r['ticket']['layer_id'])
        self.assertEqual(apply['context']['blueprint']['development_order'], ['generator', 'acquisition', 'integration'])

    def test_a_receipt_written_before_the_shared_journal_still_replays(self):
        self.h.reach_finetune()
        work = self.h.settle(gp.plan_command)
        for position, _ in enumerate(work['tickets']):
            gp.next_command(self.paths, position % 2); self.h.evaluate(position % 2, .5)
        tid = next(t['ticket_id'] for t in work['tickets'] if t['kind'] == 'blueprint')
        path = self.paths.root / 'blueprint_bindings' / f'{tid}.json'
        current = read_json(path)
        outcome = {k: v for k, v in current['outcome'].items() if k not in {'binding', 'next_request'}}
        write_json(path, {'input_hash': current['input_hash'], 'ticket_hash': current['ticket_hash'],
                          'blueprint': current['blueprint'], 'previous': current['previous'], 'outcome': outcome})
        response = self.write('legacy-blueprint.json', current['response'])
        before = self.frozen()
        replay = gp.bind_blueprint_command(self.paths, tid, response)
        self.assertTrue(replay['already_bound'])
        self.assertEqual(replay['blueprint_version'], outcome['blueprint_version'])
        self.assertEqual(self.frozen(), before)

    # -- 2. illegal changes are rejected; accepted retries never re-bind -----

    def test_illegal_identity_proposal_and_post_evaluation_changes_are_rejected(self):
        r = self.reserve(); tid = r['ticket']['ticket_id']
        gp.bind_idea_command(self.paths, tid, self.write('idea.json', PROPOSAL))
        before = self.frozen()
        with self.assertRaisesRegex(ProtocolError, 'already has a method proposal'):
            gp.bind_idea_command(self.paths, tid, self.write('other-idea.json', {**PROPOSAL, 'method_name': 'Another method'}))
        with self.assertRaisesRegex(ProtocolError, 'batch size is fixed'):
            gp.bind_intent_command(self.paths, tid, self.write('batch.json', self.intent(r, batch_size=7)))
        reservation_path = self.paths.slots / 'slot-0.ticket.json'
        original = reservation_path.read_bytes()
        stale = read_json(reservation_path); stale['ticket']['parent_node_id'] = 'n-ffffffffffff'
        write_json(reservation_path, stale)
        with self.assertRaisesRegex(ProtocolError, 'stale or conflicting'):
            gp.bind_intent_command(self.paths, tid, self.write('intent.json', self.intent(r)))
        reservation_path.write_bytes(original)
        self.assertEqual(self.frozen(), before)
        with self.assertRaisesRegex(ProtocolError, 'no agent response'):
            gp.bind_intent_command(self.paths, tid, self.h.repo / 'missing.json')

        gp.bind_intent_command(self.paths, tid, self.write('intent.json', self.intent(r)))
        staging = self.h.repo / '.worktrees/slot-0/runs/staging'
        (staging / 'smoke').mkdir(parents=True)
        gp.execution_started_command(self.paths, tid)
        smoke_revision = self.intent(r, mechanism='A revision after smoke, before formal replicas.')
        self.assertEqual(gp.bind_intent_command(self.paths, tid, self.write('smoke.json', smoke_revision))['binding']['revision'], 2)
        write_json(staging / 'candidate-seal.json', {'schema_version': 1, 'code_hash': 'sealed'})
        before = self.frozen()
        late = self.intent(r, mechanism='A retrospective change once formal evaluation began.')
        with self.assertRaisesRegex(ProtocolError, 'after evaluation evidence'):
            gp.bind_intent_command(self.paths, tid, self.write('late.json', late))
        self.assertEqual(self.frozen(), before)
        self.assertTrue(gp.bind_intent_command(self.paths, tid, self.h.repo / 'smoke.json')['already_bound'])
        self.assertEqual(self.frozen(), before)

    def test_catalog_frozen_goal_and_mechanism_targets_cannot_change(self):
        managed = managed_fixture.ManagedCampaignTest(); managed.setUp(); self.addCleanup(managed.doCleanups)
        h = managed.h
        h.run_rounds(12, until='awaiting_human_selection')
        store = catalog.CatalogStore(h.paths.root); store.publish(store.stage(store.build()))
        lineage = gp.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                            'selection_rationale': 'Temporary fixture only.'})
        gp.human_command(h.paths, action); h.run_rounds(1)
        h.settle(gp.plan_command)
        r = gp.next_command(h.paths, 0); ticket = r['ticket']
        self.assertEqual((ticket['goal_id'], len(ticket['mechanism_ids'])), ('g-main', 1))
        release = store.load(ticket['catalog_version'])
        families = sorted(catalog_maintenance.active(release['families']))
        mechanisms = sorted(catalog_maintenance.active(release['mechanisms']))
        payload = fixtures.intent(batch_size=r['stage_profile']['suggestion_batch_size'])
        payload['catalog_selection'] = {
            'choice': 'new_mechanism' if families else 'new_family', 'catalog_version': release['version'],
            'nearest_mechanism_ids': mechanisms[:1], 'nearest_family_ids': families[:1],
            'family_ids': families[:1] or ['f-fixture'], 'reason': 'Synthetic identity admission.',
            'distinction': 'Independent fixture intervention.', 'family_reason': 'Fixture grouping.'}
        snapshot, events = h.paths.snapshot.read_bytes(), h.paths.events.read_bytes()
        for field, value, message in (('goal_id', 'g-elsewhere', 'frozen ticket goal_id'),
                                      ('mechanism_ids', ['m-elsewhere'], 'frozen ticket mechanism targets'),
                                      ('catalog_version', 'v-elsewhere', 'frozen ticket catalog_version')):
            path = h.repo / f'{field}.json'; write_json(path, {**payload, field: value})
            with self.subTest(field=field), self.assertRaisesRegex(ProtocolError, message):
                gp.bind_intent_command(h.paths, ticket['ticket_id'], path)
        self.assertEqual((h.paths.snapshot.read_bytes(), h.paths.events.read_bytes()), (snapshot, events))
        self.assertFalse((h.paths.root / 'intent_bindings' / f"{ticket['ticket_id']}.json").exists())
        path = h.repo / 'valid.json'; write_json(path, payload)
        bound = gp.bind_intent_command(h.paths, ticket['ticket_id'], path)
        self.assertEqual(bound['research_intent']['goal_id'], 'g-main')
        self.assertEqual(bound['research_intent']['mechanism_ids'], ticket['mechanism_ids'])

    def test_retry_replays_and_a_revision_keeps_the_superseded_binding(self):
        r = self.reserve(); tid = r['ticket']['ticket_id']
        idea = self.write('idea.json', PROPOSAL)
        gp.bind_idea_command(self.paths, tid, idea)
        first = self.write('first.json', self.intent(r))
        bound = gp.bind_intent_command(self.paths, tid, first)
        before, requests = self.frozen(), sorted((self.paths.root / 'requests').iterdir())
        for path, command in ((idea, gp.bind_idea_command), (first, gp.bind_intent_command)):
            replay = command(self.paths, tid, path)
            self.assertTrue(replay['already_bound'])
        self.assertEqual(replay['brief'], bound['brief'])
        self.assertEqual(self.frozen(), before)
        self.assertEqual(sorted((self.paths.root / 'requests').iterdir()), requests)

        second = self.write('second.json', self.intent(r, mechanism='A planned revision before evaluation.'))
        revised = gp.bind_intent_command(self.paths, tid, second)
        self.assertEqual(revised['binding']['revision'], 2)
        self.assertNotEqual(revised['brief'], bound['brief'])
        self.assertEqual(read_json(Path(bound['brief']))['context']['bound_intent'], bound['research_intent'])
        journal = self.journal('intent', tid)
        self.assertEqual(journal['history'][0]['response'], read_json(first))
        self.assertEqual(journal['history'][0]['revision'], 1)
        self.assertEqual([e['detail']['revision'] for e in self.events('intent_bound')], [1, 2])
        before = self.frozen()
        with self.assertRaisesRegex(ProtocolError, 'superseded'):
            gp.bind_intent_command(self.paths, tid, first)
        self.assertEqual(self.frozen(), before)
        self.assertTrue(gp.bind_intent_command(self.paths, tid, second)['already_bound'])
        self.assertEqual(self.ticket(tid)['research_intent'], revised['research_intent'])

    def test_interrupted_commit_and_follow_up_resume_exactly_once(self):
        r = self.reserve(); tid = r['ticket']['ticket_id']
        gp.bind_idea_command(self.paths, tid, self.write('idea.json', PROPOSAL))
        reservation = (self.paths.slots / 'slot-0.ticket.json').read_bytes()
        response = self.write('intent.json', self.intent(r))
        with patch.object(gp, 'commit', side_effect=OSError('interrupted commit')):
            with self.assertRaisesRegex(OSError, 'interrupted commit'):
                gp.bind_intent_command(self.paths, tid, response)
        pending = gp.status_command(self.paths)['pending_bindings']
        self.assertEqual([(p['handoff'], p['ticket_id'], p['state']) for p in pending],
                         [('research_intent', tid, handoffs.ACCEPTED)])
        self.assertIsNone(self.ticket(tid).get('research_intent'))
        self.assertEqual((self.paths.slots / 'slot-0.ticket.json').read_bytes(), reservation)
        resumed = gp.bind_intent_command(self.paths, tid, response)
        self.assertFalse(resumed['already_bound'])
        self.assertEqual(len(self.events('intent_bound')), 1)

        # The snapshot commit is the authority. A crash before its slot copy and
        # apply request is finished by the same command, without a second commit.
        revision = self.write('revision.json', self.intent(r, mechanism='A revision interrupted after commit.'))
        with patch.object(gp, '_sync_reservation', side_effect=OSError('interrupted follow-up')):
            with self.assertRaisesRegex(OSError, 'interrupted follow-up'):
                gp.bind_intent_command(self.paths, tid, revision)
        self.assertEqual([p['state'] for p in gp.status_command(self.paths)['pending_bindings']], [handoffs.COMMITTED])
        with self.assertRaisesRegex(ProtocolError, 'stale or conflicting'):
            gp.brief_command(self.paths, 0)
        finished = gp.bind_intent_command(self.paths, tid, revision)
        self.assertTrue(finished['already_bound'])
        self.assertEqual(finished['phase'], 'apply')
        self.assertEqual(read_json(Path(finished['brief']))['context']['bound_intent'], self.ticket(tid)['research_intent'])
        self.assertEqual(len(self.events('intent_bound')), 2)
        self.assertEqual(gp.status_command(self.paths)['pending_bindings'], [])

    def test_bindings_made_before_the_journal_replay_without_rebinding(self):
        r = self.reserve(); tid = r['ticket']['ticket_id']
        idea, intent = self.write('idea.json', PROPOSAL), self.write('intent.json', self.intent(r))
        gp.bind_idea_command(self.paths, tid, idea); gp.bind_intent_command(self.paths, tid, intent)
        for kind in ('idea', 'intent'):
            (self.paths.root / f'{kind}_bindings' / f'{tid}.json').unlink()
        snapshot, events = self.paths.snapshot.read_bytes(), self.paths.events.read_bytes()
        self.assertTrue(gp.bind_idea_command(self.paths, tid, idea)['already_bound'])
        self.assertTrue(gp.bind_intent_command(self.paths, tid, intent)['already_bound'])
        self.assertEqual((self.paths.snapshot.read_bytes(), self.paths.events.read_bytes()), (snapshot, events))
        self.assertEqual(self.journal('intent', tid)['revision'], 1)


class ResponseIdentityTest(unittest.TestCase):
    def test_response_must_be_one_json_object(self):
        with patch.object(handoffs, 'read_json', return_value=['not', 'an', 'object']):
            with self.assertRaisesRegex(ProtocolError, 'not a JSON object'):
                handoffs.read_response(Path('response.json'))

    def test_request_identity_is_content_addressed_and_phase_aware(self):
        ticket = {'ticket_id': 't1', 'kind': 'improve'}
        self.assertEqual(handoffs.ticket_role(ticket), 'improve')
        self.assertEqual(handoffs.request_phase(ticket, 'improve'), 'plan')
        self.assertEqual(handoffs.request_phase({**ticket, 'research_intent': {'m': 1}}, 'improve'), 'apply')
        self.assertEqual(handoffs.request_phase(ticket, 'analyze'), 'assess')
        self.assertIsNone(handoffs.ticket_role({'kind': 'replication'}))
        request = {'role': 'improve', 'requested_at': 'now'}
        later = {**copy.deepcopy(request), 'requested_at': 'later'}
        self.assertEqual(handoffs.request_path(Path('/p'), 't1', 'improve', 'plan', request),
                         handoffs.request_path(Path('/p'), 't1', 'improve', 'plan', later))
        self.assertNotEqual(handoffs.request_path(Path('/p'), 't1', 'improve', 'plan', request),
                            handoffs.request_path(Path('/p'), 't1', 'improve', 'plan', {**request, 'role': 'x'}))


if __name__ == '__main__':
    unittest.main()
