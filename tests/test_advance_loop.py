"""advance owns the order of a campaign; the outer orchestrator only does the work it returns."""
from __future__ import annotations

import json
import os
import shutil
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from src.protocol import graph_policy as gp

from gitpush import node_archive

from server import slot_receipts
from src.protocol.policy_core import ProtocolError, canonical_hash, loop, read_json, reviews, task_inputs, write_json
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests import test_research_campaign_integration as managed_fixture

FRAMEWORK_SOURCE = 'import optimizer\n'


class Operator:
    """The outer orchestrator: it runs exactly the agent and slot work advance names.

    Slot commands are emulated at their file boundaries (worktree, slot state,
    seed summaries and receipts); finalization runs the real archive code with
    Git stubbed, so assemble and record are the production path.
    """

    def __init__(self, harness, *, failing_slots=()):
        self.h, self.paths = harness, harness.paths
        self.failing_slots = set(failing_slots)
        self.serial = 0
        self.smoke_failures: set[str] = set()
        self.history: list[dict] = []

    # -- the loop -------------------------------------------------------------

    def advance(self, **kwargs):
        result = gp.advance_command(self.paths, **kwargs)
        ids = [item['id'] for item in result['work'] + result['waiting']]
        assert len(ids) == len(set(ids)), f'duplicate work identities {ids}'
        self.history.append(result)
        return result

    def drive(self, until, limit=400):
        return self.drive_until(lambda result: result['status'] in until, limit)

    def drive_until(self, predicate, limit=400):
        for _ in range(limit):
            result = self.advance()
            if predicate(result):
                return result
            if result['status'] != 'work':
                raise AssertionError(f"advance stopped: {json.dumps(result, indent=1)[:3000]}")
            for item in result['work']:
                self.do(item)
        raise AssertionError('the expected state never arrived')

    def do(self, item):
        if item['kind'] == 'agent':
            self.answer(item)
        else:
            getattr(self, 'slot_' + item['step'])(item)

    # -- agents ---------------------------------------------------------------

    def answer(self, item):
        if item['step'] != 'ticket':
            spec = item['task_spec']
            context = task_inputs.lookup(self.paths.root, spec['ref'], ['/context'])['/context']
            write_json(Path(spec['response_path']), self.h.decide(spec['role'], context))
            return
        request = read_json(Path(item['request_path']))
        write_json(Path(item['response_path']), self.ticket_answer(item, request))

    def ticket_answer(self, item, brief):
        role, phase, context = item['role'], item['phase'], brief['context']
        ticket = gp.load_snapshot(self.paths)['tickets'][item['ticket_id']]
        batch = brief['stage_profile']['suggestion_batch_size']
        if role == 'idea':
            self.serial += 1
            return {'method_name': f'latent-method-{self.serial}',
                    'method_thesis': 'a distinct generative paradigm for sample-efficient search',
                    'method_tags': {'paradigm': 'bayesian-optimization', 'representation': 'selfies',
                                    'proposal_mechanism': 'latent-diffusion'},
                    'differentiation': 'differs from every other bound lineage in its proposal step',
                    'first_improvement_direction': 'calibrate the surrogate variance first'}
        if role == 'blueprint':
            return fixtures.blueprint(ticket['lineage_id'])
        if role == 'analyze':
            node_id = context['node_id']
            intent = ticket.get('research_intent') or context.get('parent_intent') or {}
            observables = tuple(o['name'] for o in intent.get('activation_observables', [])) or ('acquisition_entropy',)
            failed = item['ticket_id'] in self.failed_tickets()
            report = fixtures.analysis(node_id, observables=observables, result='inconclusive' if failed else 'confirmed')
            if ticket.get('catalog_version') and ticket['kind'] in gp.INTENT_ROLE:
                report['evidence_interpretation'] = {
                    'claims': {layer: {'status': 'undetermined', 'prediction': 'Fixture prediction.',
                                       'observed': 'Synthetic fixture output; no scientific conclusion.',
                                       'baseline_type': 'code_parent', 'sources': [f'policy/nodes/{node_id}.json'],
                                       'reason': 'Exercise the protocol only.'}
                               for layer in ('execution', 'direct_behavior', 'downstream_behavior', 'score', 'contribution')},
                    'falsifier_layers': ['direct_behavior'], 'interpretation_status': 'needs_review'}
            return report
        if phase == 'plan':
            layer = ticket.get('layer_id')
            intent = fixtures.intent(observables=(f'{layer}_entropy',) if layer else ('acquisition_entropy',),
                                     batch_size=batch)
            if role == 'debug' and context.get('parent_intent'):
                # A repair keeps the failed node's method; the ticket supplies its own research links.
                intent = {key: value for key, value in context['parent_intent'].items() if key not in {
                    'goal_id', 'approach_id', 'question', 'catalog_version', 'source_node_ids', 'conditions',
                    'rationale', 'mechanism_ids', 'catalog_selection'}}
            if ticket.get('catalog_version'):
                intent['catalog_selection'] = self.catalog_selection(ticket)
            intent['parallel_rationale'] = 'Each lineage tests its own bound method in parallel.'
            return intent
        if phase == 'implement':
            # One request: the plan's intent, implemented at once; trusted code fills the record's identity.
            intent = self.ticket_answer({**item, 'phase': 'plan'}, brief)
            record = self.implementation(item, ticket, intent)
            for key in ('ticket_id', 'intent_hash'):
                record.pop(key)
            return {'research_intent': intent, 'implementation_record': record}
        return self.implementation(item, ticket, ticket['research_intent'])

    def implementation(self, item, ticket, intent):
        # apply: change the Candidate, then describe exactly that change.
        worktree = self.paths.repo / '.worktrees' / f"slot-{item['slot']}"
        self.serial += 1
        observables = [o['name'] for o in intent['activation_observables']]
        with (worktree / 'optimize.py').open('a') as handle:
            handle.write(f'\ndef intervention_{self.serial}(batch):\n    return entropy(batch)\n')
        return {'ticket_id': ticket['ticket_id'], 'intent_hash': canonical_hash(ticket.get('research_intent')),
                'status': 'implemented',
                'changes': [{'path': 'optimize.py', 'locator': f'def intervention_{self.serial}',
                             'summary': 'Adds the batch signal the bound intent registered.'}],
                'observable_sources': [{'observable': name, 'path': 'optimize.py', 'locator': 'return entropy(batch)'}
                                       for name in observables],
                'deviations': [], 'missing': []}

    def catalog_selection(self, ticket):
        from src.protocol.policy_core import catalog, catalog_maintenance
        release = catalog.CatalogStore(self.paths.root).load(ticket['catalog_version'])
        families = sorted(catalog_maintenance.active(release['families']))
        mechanisms = sorted(catalog_maintenance.active(release['mechanisms']))
        targets = ticket.get('mechanism_ids', [])
        known = bool(targets) and all(catalog.resolve_reference(release, m) for m in targets)
        return {'choice': 'reuse' if known else ('new_mechanism' if families else 'new_family'),
                'catalog_version': release['version'], 'nearest_mechanism_ids': mechanisms[:1],
                'nearest_family_ids': families[:1], 'family_ids': families[:1] or ['f-fixture'],
                'reason': 'Synthetic test identity admission; no scientific equivalence claim.',
                'distinction': 'Independent fixture intervention with explicit identity.',
                'family_reason': 'Empty fixture catalog requires an initial grouping.'}

    def failed_tickets(self):
        snapshot = gp.load_snapshot(self.paths)
        return {ticket_id for slot, ticket_id in snapshot['slot_reservations'].items() if int(slot) in self.failing_slots}

    # -- slot commands ----------------------------------------------------------

    def staging(self, item):
        return self.paths.repo / '.worktrees' / f"slot-{item['slot']}" / 'runs/staging'

    def slot_setup(self, item):
        ticket = read_json(Path(item['reservation']))['ticket']
        staging = self.staging(item)
        staging.mkdir(parents=True)
        source, lock = FRAMEWORK_SOURCE.encode(), b'lock'
        inherited = ticket.get('node_id') or ticket.get('parent_node_id')
        if inherited:
            archive = self.paths.run / 'nodes' / inherited
            source = (archive / 'optimize.py').read_bytes()
            if (archive / 'requirements.lock').is_file():
                lock = (archive / 'requirements.lock').read_bytes()
        (staging.parent.parent / 'optimize.py').write_bytes(source)
        (staging / 'requirements.lock').write_bytes(lock)
        (self.paths.slots / f"slot-{item['slot']}.state").write_text('building\n')

    def slot_smoke(self, item):
        gp.execution_started_command(self.paths, item['ticket_id'])
        (self.staging(item) / 'smoke').mkdir(exist_ok=True)
        failed = item['ticket_id'] in self.smoke_failures
        self.smoke_failures.discard(item['ticket_id'])
        (self.staging(item) / 'smoke/smoke.log').write_text('ImportError\n' if failed else 'smoke ok\n')
        (self.paths.slots / f"slot-{item['slot']}.state").write_text('smoke_failed\n' if failed else 'smoke_passed\n')

    def slot_seed(self, item):
        # slot_run.sh marks every launched seed as running, then each ends with its own receipt.
        (self.paths.slots / f"slot-{item['slot']}.state").write_text(loop.running_state(item['seeds']) + '\n')
        for seed in item['seeds']:
            self.finish_seed(item, seed)

    def finish_seed(self, item, seed):
        directory = self.staging(item) / f'seed-{seed}'
        directory.mkdir(parents=True, exist_ok=True)
        batch = read_json(Path(item['reservation']))['stage_profile']['suggestion_batch_size']
        failing = item['slot'] in self.failing_slots
        if not failing:
            self.serial += 1
            write_json(directory / 'summary.json', fixtures.evaluator_summary(
                seed=seed, macro=0.30 + 0.004 * self.serial, batch_size=batch))
            (directory / 'trajectories').mkdir(exist_ok=True)
            for task in fixtures.TASKS:
                rows = [{'smiles': smiles, 'score': 0.1 * (index + 1), 'evaluation': index + 1, 'source': 'optimizer'}
                        for index, smiles in enumerate(fixtures.CITABLE_SMILES)]
                (directory / 'trajectories' / f'{task}.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
        (directory / 'run.log').write_text(f'seed {seed}\n')
        slot_receipts.inspect_slot(self.paths.repo, self.paths.run_tag, item['slot'], seed=seed,
                                   exit_code=1 if failing else 0, ticket_id=item['ticket_id'])

    def slot_finalize(self, item):
        def git(repo, *args):
            if args[:2] == ('worktree', 'remove'):
                shutil.rmtree(Path(args[-1]))
            return 'fixture-source'
        with mock.patch.object(node_archive, 'git', side_effect=git):
            return node_archive._finalize(self.paths, item['slot'])


def events(paths, name):
    return [json.loads(line) for line in paths.events.read_text().splitlines() if json.loads(line).get('event') == name]


class AdvanceLoopTest(unittest.TestCase):
    def campaign(self, *, managed=False):
        if managed:
            harness = managed_fixture.ManagedCampaignTest(); harness.setUp(); self.addCleanup(harness.doCleanups)
            reviews.initialize(harness.h.paths.root)
            return harness.h
        harness = campaign_fixture.EndToEndCampaignTest(); harness.setUp(); self.addCleanup(harness.doCleanups)
        return harness

    # -- 1. advance → work → advance reaches each stage's human boundary ----------

    def test_task_refs_pin_parallel_proposals_and_role_visibility(self):
        h = self.campaign()
        write_json(h.paths.root / 'catalog/settings.json', {'anonymize_objectives': True})
        operator = Operator(h)
        ready = operator.drive_until(lambda r: sum(i.get('role') == 'idea' for i in r['work']) == 2)
        first, second = ready['work']
        spec = second['task_spec']
        def lookup(ref, field):
            return task_inputs.lookup(h.paths.root, ref, [field])[field]

        self.assertNotIn('context', spec)
        self.assertNotIn('focus', spec)
        self.assertEqual(lookup(spec['ref'], '/context/bound_methods'), [])
        tasks = lookup(spec['ref'], '/focus/global_objective/task_ids')
        self.assertEqual(tasks[0], 'objective-A')
        with self.assertRaises(ProtocolError):
            lookup(f"requests/{spec['ticket_id']}-idea.json", '/context')
        with self.assertRaises(ProtocolError):
            lookup('../policy/snapshot.json', '/settings/task_ids')

        operator.do(first)
        updated = operator.advance()['work']
        draft = next(i['task_spec'] for i in updated if i['role'] == 'draft')
        fresh = next(i['task_spec'] for i in updated if i['role'] == 'idea')
        name = lookup(draft['ref'], '/focus/method_proposal/method_name')
        self.assertEqual(lookup(fresh['ref'], '/context/bound_methods/0/method_name'), name)
        self.assertEqual(lookup(spec['ref'], '/context/bound_methods'), [])

    def test_the_outer_loop_reaches_the_discovery_gate_and_opens_depth(self):
        h = self.campaign()
        operator = Operator(h)
        gate = operator.drive({'human'})
        snapshot = gp.load_snapshot(h.paths)
        self.assertEqual((gate['campaign_status'], gate['human']['actions']), ('awaiting_human_selection', ['select_lineage']))
        self.assertTrue(gate['human']['dossiers'])
        rounds = [event['detail']['round'] for event in events(h.paths, 'round_planned')]
        self.assertEqual(rounds, list(range(1, snapshot['round'] + 1)), 'each round planned once, in order')
        self.assertEqual({r['stage'] for r in operator.history}, {'discovery'}, 'the finalists improve inside Discovery')
        self.assertTrue(any(i.get('mode') == 'anchor_selection' and i['role'] == 'search_policy'
                            for r in operator.history for i in r['work']),
                        'each improvement wave is closed by the Search Policy selecting the Anchor')
        recorded = Counter(event['detail']['ticket_id'] for event in events(h.paths, 'ticket_recorded'))
        self.assertTrue(recorded and set(recorded.values()) == {1}, 'every ticket recorded exactly once')
        # At the gate, advance waits and changes nothing.
        before = h.paths.snapshot.read_bytes()
        self.assertEqual(operator.advance()['status'], 'human')
        self.assertEqual(h.paths.snapshot.read_bytes(), before)

        lineage = gate['human']['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': Path(lineage).stem,
                            'selection_rationale': 'fixture choice'})
        gp.human_command(h.paths, action)
        opened = operator.drive_until(lambda r: (gp.load_snapshot(h.paths).get('profile_epoch') or {}).get('baselined')
                                      and any(i.get('role') == 'search_policy' for i in r['work']))
        snapshot = gp.load_snapshot(h.paths)
        self.assertEqual(snapshot['profile_epoch']['suggestion_batch_size'], 2, 'the Agent chose the profile')
        self.assertEqual(opened['window'], 1, 'the baselined Anchor opens the first window')

    def test_a_round_close_returns_the_site_publication_as_background_work(self):
        h = self.campaign()
        script = h.repo / 'gitpush' / 'publish_site.sh'
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text('touch "$(dirname "$0")/../published"\n')
        (h.repo / 'site' / '.git').mkdir(parents=True)
        with mock.patch.dict(os.environ, {'SPIRAL_SITE_PUBLISH': '1'}):
            os.environ.pop('SPIRAL_SITE_DIR', None)
            closed = Operator(h).drive_until(lambda r: any(p['step'] == 'close_round' for p in r['performed']))
        self.assertEqual([item['kind'] for item in closed['background']], ['background'])
        self.assertIn('bash gitpush/publish_site.sh', closed['background'][0]['commands'][0])
        self.assertFalse((h.repo / 'published').exists(), 'advance hands the publication back unrun')

    # -- 2. a missing response waits; a failed slot still closes -----------------

    def test_a_missing_response_waits_and_a_failed_slot_still_closes_the_round(self):
        h = self.campaign()
        operator = Operator(h, failing_slots={1})
        first = operator.advance()
        self.assertEqual([step['step'] for step in first['performed']], ['plan', 'reserve_slot', 'reserve_slot'])
        self.assertEqual(sorted(item['step'] for item in first['work']), ['setup', 'setup'])
        for item in first['work']:
            operator.do(item)
        ideas = operator.advance()
        self.assertEqual([(item['role'], item['phase']) for item in ideas['work']], [('idea', 'assess')] * 2)
        sequence = gp.load_snapshot(h.paths)['sequence']
        again = operator.advance()
        self.assertEqual([item['id'] for item in again['work']], [item['id'] for item in ideas['work']])
        self.assertEqual((again['performed'], gp.load_snapshot(h.paths)['sequence']), ([], sequence),
                         'an unanswered request is waited on under the same identity, changing nothing')
        held = ideas['work'][0]
        operator.do(ideas['work'][1])
        partial = operator.advance()
        self.assertEqual([step['step'] for step in partial['performed']], ['bind'])
        self.assertIn(held['id'], [item['id'] for item in partial['work']])
        operator.do(held)

        result = operator.drive_until(lambda r: any(step['step'] == 'close_round' for step in r['performed']))
        recorded = [event['detail'] for event in events(h.paths, 'ticket_recorded')]
        self.assertEqual(len(recorded), 4)
        self.assertEqual(Counter(item['execution_status'] == 'ok' for item in recorded), Counter({True: 2, False: 2}),
                         'failed runs are recorded results, not retried')
        self.assertEqual(gp.load_snapshot(h.paths)['round'], 1)
        self.assertEqual(result['stage'], 'discovery')

    def test_a_refused_response_returns_to_its_role_while_other_slots_proceed(self):
        h = self.campaign()
        operator = Operator(h)
        plans = operator.drive_until(lambda r: sum(i.get('phase') == 'plan' for i in r['work']) == 2)
        refused, valid = plans['work']
        write_json(Path(refused['response_path']), {'mechanism': 'incomplete intent'})
        operator.do(valid)
        result = operator.advance()
        self.assertEqual([(s['step'], s['target']) for s in result['performed']],
                         [('bind', f"{valid['ticket_id']}:draft:plan")])
        returned = next(item for item in result['work'] if item['id'] == refused['id'])
        self.assertIn('missing required field', returned['rejection'])
        self.assertIn(f"{valid['ticket_id']}:draft:apply", [item['id'] for item in result['work']])
        operator.do(refused)
        self.assertIn(('bind', f"{refused['ticket_id']}:draft:plan"),
                      [(s['step'], s['target']) for s in operator.advance()['performed']])

    def test_a_refused_analysis_returns_to_its_role_before_finalization(self):
        h = self.campaign()
        operator = Operator(h)
        asked = operator.drive_until(lambda r: any(i.get('role') == 'analyze' for i in r['work']))
        item = next(i for i in asked['work'] if i.get('role') == 'analyze')
        report = operator.ticket_answer(item, read_json(Path(item['request_path'])))
        write_json(Path(item['response_path']), {**report, 'node_id': 'n-000000000000'})
        returned = next(i for i in operator.advance()['work'] if i['ticket_id'] == item['ticket_id'])
        self.assertEqual((returned['id'], returned['kind']), (item['id'], 'agent'))
        self.assertTrue(returned['rejection'])
        write_json(Path(item['response_path']), report)
        finalize = next(i for i in operator.advance()['work'] if i['ticket_id'] == item['ticket_id'])
        self.assertEqual((finalize['kind'], finalize['step']), ('slot', 'finalize'))

    def test_non_search_audit_returns_to_analyze_before_archive(self):
        h = self.campaign()
        operator = Operator(h)
        asked = operator.drive_until(lambda r: any(i.get('role') == 'analyze' for i in r['work']))
        item = next(i for i in asked['work'] if i.get('role') == 'analyze')
        report = operator.ticket_answer(item, read_json(Path(item['request_path'])))
        source = 'policy/scratch/ticket/seed-99-task.json'
        write_json(h.paths.run / source, {'seed': 99})
        report['evidence_interpretation'] = {
            'claims': {'execution': {'status': 'supported', 'prediction': 'Fixture.',
                'observed': 'Fixture.', 'baseline_type': 'code_parent',
                'sources': [source], 'reason': 'Check rejection before archive.'}},
            'interpretation_status': 'needs_review'}
        write_json(Path(item['response_path']), report)
        returned = next(i for i in operator.advance()['work'] if i['ticket_id'] == item['ticket_id'])
        self.assertEqual((returned['id'], returned['kind']), (item['id'], 'agent'))
        self.assertIn('confirmation evidence is excluded', returned['rejection'])
        self.assertFalse((h.paths.root / 'recordings' / (item['ticket_id'] + '.json')).exists())
        source = 'policy/scratch/ticket/seed-0-task.json'
        write_json(h.paths.run / source, {'seed': 0})
        report['evidence_interpretation']['claims']['execution']['sources'] = [source]
        write_json(Path(item['response_path']), report)
        finalize = next(i for i in operator.advance()['work'] if i['ticket_id'] == item['ticket_id'])
        self.assertEqual((finalize['kind'], finalize['step']), ('slot', 'finalize'))

    def test_due_reviews_are_answered_in_turn_before_the_plan_and_a_refused_one_returns(self):
        h = self.campaign(managed=True)
        operator = Operator(h)
        real_due = reviews.review_due

        def backlog(policy, snapshot, *, manual=False):
            # Two bounded requests are due before anything else.
            if len(list((Path(policy) / 'catalog/reviews/completed').glob('*.json'))) >= 2:
                return real_due(policy, snapshot, manual=manual)
            return ['interpretations predate changed evidence'], {kind: [] for kind in reviews.SCOPE_KINDS}

        with mock.patch.object(reviews, 'review_due', side_effect=backlog):
            first = operator.advance()
            [review] = first['work']
            self.assertEqual((review['role'], review['mode']), ('curate', 'historical_review'))
            operator.do(review)
            second = operator.advance()
            [follow] = second['work']
            self.assertEqual((follow['mode'], second['performed']), ('historical_review', []))
            self.assertNotEqual(follow['id'], review['id'])
            self.assertFalse(events(h.paths, 'round_planned'), 'no plan between two due reviews')

            write_json(Path(follow['response_path']), {'reason': 'Cites a source that does not exist.',
                'base_version': read_json(Path(follow['request_path']))['context']['catalog_version'],
                'source_hashes': {'policy/absent.json': '0' * 64}})
            refused = operator.advance()
            self.assertEqual(refused['status'], 'work')
            [returned] = refused['work']
            self.assertEqual(returned['id'], follow['id'])
            self.assertIn('policy/absent.json is not a file inside the run', returned['rejection'])

            operator.do(follow)
            planned = operator.advance()
        self.assertEqual([step['step'] for step in planned['performed']][:1], ['plan'])
        self.assertEqual(len(events(h.paths, 'round_planned')), 1)

    def test_the_selector_is_waited_for_and_only_an_invalid_choice_falls_back(self):
        h = self.campaign()
        operator = Operator(h)
        pending = operator.drive_until(lambda r: any(i.get('mode') == 'anchor_selection' for i in r['work']))
        selector = next(i for i in pending['work'] if i.get('mode') == 'anchor_selection')
        self.assertEqual((selector['role'], selector['payload_kind']), ('search_policy', 'anchor_decision'))
        snapshot = gp.load_snapshot(h.paths)
        anchors = {lineage: state['anchor'] for lineage, state in snapshot['lineages'].items()}
        self.assertTrue(snapshot['pending_anchor_selection'])
        again = operator.advance()
        self.assertEqual(([i['id'] for i in again['work']], again['performed']), ([selector['id']], []))
        self.assertTrue(gp.load_snapshot(h.paths)['pending_anchor_selection'], 'no fallback while the answer is missing')
        self.assertEqual({k: v['anchor'] for k, v in gp.load_snapshot(h.paths)['lineages'].items()}, anchors)
        write_json(Path(selector['response_path']), fixtures.anchor_decision(
            action='select_anchor', selected_anchor='n-000000000000'))
        # Each pending lineage is asked in turn; the others answer validly.
        result = operator.drive_until(lambda r: any(step['step'] == 'close_round' for step in r['performed']))
        self.assertNotIn(selector['id'], [item['id'] for item in result['work']])
        rejected = [json.loads(line) for line in h.paths.events.read_text().splitlines()
                    if json.loads(line).get('event') == 'anchor_decision_rejected']
        self.assertEqual(len({event['lineage_id'] for event in rejected}), 1,
                         'the invalid choice is recorded, then the fallback applies')
        self.assertEqual(len(events(h.paths, 'round_closed')), 1)
        self.assertFalse(gp.load_snapshot(h.paths).get('pending_anchor_selection'))

    def test_a_failed_smoke_returns_to_apply_before_any_formal_run(self):
        h = self.campaign()
        operator = Operator(h)
        smoke = operator.drive_until(lambda r: any(i.get('step') == 'smoke' for i in r['work']))
        item = next(i for i in smoke['work'] if i['step'] == 'smoke')
        operator.smoke_failures.add(item['ticket_id'])
        operator.do(item)
        repair = next(i for i in operator.advance()['work'] if i['ticket_id'] == item['ticket_id'])
        self.assertEqual((repair['kind'], repair['phase']), ('agent', 'apply'))
        self.assertIn('smoke run failed', repair['note'])
        self.assertFalse(list((h.repo / '.worktrees' / f"slot-{item['slot']}" / 'runs/staging').glob('seed-*')))
        operator.do(repair)
        result = operator.advance()
        self.assertIn(('bind', f"{item['ticket_id']}:draft:apply"), [(s['step'], s['target']) for s in result['performed']])
        again = next(i for i in result['work'] if i['ticket_id'] == item['ticket_id'])
        self.assertEqual((again['kind'], again['step']), ('slot', 'smoke'), 'the repaired record is smoke-tested again')
        journal = read_json(h.paths.root / 'implementation_bindings' / f"{item['ticket_id']}.json")
        self.assertEqual((journal['revision'], len(journal['history'])), (2, 1))

    def test_an_inconsistent_reservation_is_reported_not_repaired(self):
        h = self.campaign()
        operator = Operator(h)
        operator.advance()
        for slot in (0, 1):
            (h.paths.slots / f'slot-{slot}.ticket.json').unlink()
        before = h.paths.snapshot.read_bytes()
        result = operator.advance()
        self.assertEqual((result['status'], result['performed'], result['work']), ('blocked', [], []))
        self.assertEqual(len(result['waiting']), 2)
        self.assertIn('holds no reserved ticket', result['reason'])
        self.assertEqual(h.paths.snapshot.read_bytes(), before)

    # -- 3. interruptions, repetition and concurrency ------------------------------

    def test_a_knowledge_tree_round_curates_each_node_before_it_closes(self):
        from src.protocol.policy_core import knowledge_campaign
        from tests.test_knowledge_tree import SCENARIO
        h = self.campaign(managed=True)
        write_json(h.paths.root / 'knowledge/settings.json', {'tree': 'knowledge/shared', 'scenario_id': SCENARIO['scenario_id'],
                                                              'read_foreign': True, 'write': True})
        knowledge_campaign.tree(h.paths.root).register_scenario(SCENARIO)
        operator = Operator(h)
        curated = []

        def answer(item):
            request = read_json(Path(item['request_path']))
            if item['role'] == 'curate':
                self.assertEqual(request['context'].get('mode'), 'node', 'no round-level Curate in a tree campaign')
                context = request['context']
                node_id = context['node']['node_id']
                if not curated:
                    response = {'tree_decision': 'recorded', 'reason': 'A new generative paradigm for the tree.',
                                'patch': {'reason': 'Record the first lineage root.', 'ops': [
                                    {'op': 'node.create', 'node': {'id': 'f-generation', 'parent': None,
                                                                   'name': 'Generative paradigms',
                                                                   'principle': 'How new molecules are proposed.'}},
                                    {'op': 'insight.add', 'insight': {
                                        'id': 'i-first-paradigm', 'node': 'f-generation',
                                        'statement': 'A latent generative paradigm ran end to end.',
                                        'polarity': 'open', 'situation': 'Starting a lineage from scratch.',
                                        'scenario': context['scenario_id'],
                                        'support': {'campaign': context['campaign'], 'round': context['round'],
                                                    'node_ids': [node_id]}}}]},
                                'findings': [{'kind': 'open_question', 'content': 'Which paradigm transfers best?',
                                              'source_node_ids': [node_id], 'conditions': ['fixture'], 'status': 'open'}]}
                else:
                    response = {'tree_decision': 'skipped', 'reason': 'Repeats a paradigm the tree already holds.'}
                curated.append(item['ticket_id'])
                write_json(Path(item['response_path']), response)
                return
            Operator.answer(operator, item)

        operator.answer = answer
        # A tree campaign's internal catalog needs no identity selection from improve or draft.
        real_ticket_answer = operator.ticket_answer

        def without_selection(item, brief):
            answer = real_ticket_answer(item, brief)
            if isinstance(answer, dict):
                answer.pop('catalog_selection', None)
            return answer

        operator.ticket_answer = without_selection
        closed = operator.drive_until(lambda result: events(h.paths, 'round_evidence_closed')
                                      or events(h.paths, 'round_closed'))
        snapshot = gp.load_snapshot(h.paths)
        # The close may already have planned round 2; the recorded round-1 tickets are in the event log.
        research = sorted({e['detail']['ticket_id'] for e in events(h.paths, 'ticket_recorded')
                           if e['detail']['ticket_id'].startswith('r0001-') and e['detail'].get('node_id')})
        self.assertTrue(research)
        self.assertEqual(sorted(curated), research, 'each research node curated once')
        closed_at = (events(h.paths, 'round_evidence_closed') or events(h.paths, 'round_closed'))[0]['at']
        for ticket_id in research:
            record = knowledge_campaign.record(h.paths.root, ticket_id)
            self.assertEqual(record['status'], 'accepted')
            self.assertLess(record['accepted_at'], closed_at, 'the round closed after every node was curated')
        performed = [step['step'] for result in operator.history for step in result['performed']]
        self.assertEqual(performed.count('curate_node'), len(research))
        self.assertFalse([p for p in (h.paths.root / 'requests').glob('curate-*.json') if 'curate-node-' not in p.name],
                         'no round-level Curate request was written')
        tree = knowledge_campaign.tree(h.paths.root).view()
        self.assertIn('i-first-paradigm', tree['insights'])
        self.assertEqual(knowledge_campaign.pinned(h.paths.root, 1), 0, 'round 1 planned against an empty tree')
        # The round's campaign findings still reach the internal catalog for Search Policy.
        handoffs = reviews.CatalogStore(h.paths.root).current()['handoffs']
        self.assertTrue(any(item.get('content') == 'Which paradigm transfers best?' for item in handoffs.values()))
        self.assertTrue(closed)

    def test_design_roles_read_labelled_objectives_and_the_round_still_closes(self):
        import re
        from src.protocol.policy_core import anonymity
        h = self.campaign(managed=True)
        write_json(h.paths.root / 'catalog/settings.json', {'anonymize_objectives': True})
        operator = Operator(h)
        operator.drive_until(lambda result: events(h.paths, 'round_evidence_closed') or events(h.paths, 'round_closed'))
        names = re.compile('|'.join(fixtures.TASKS))
        design = [p for p in (h.paths.root / 'requests').glob('r0001-*.json')
                  if read_json(p).get('role') in anonymity.DESIGN_ROLES]
        analysis = [p for p in (h.paths.root / 'requests').glob('r0001-*.json') if read_json(p).get('role') == 'analyze']
        self.assertTrue(design and analysis)
        for path in design:
            self.assertIsNone(names.search(path.read_text()), f'{path.name} names an Objective')
        self.assertTrue(any(names.search(path.read_text()) for path in analysis), 'Analyze keeps the real names')
        # Discovery roots have no Parent artifacts; any view written carries labels only.
        views = h.paths.root / 'views'
        self.assertFalse(views.is_dir() and any(names.search(p.name) for p in views.rglob('*')))

    def test_the_anchor_selection_reads_labelled_objectives_like_the_portfolio(self):
        """One role, one view of the benchmark: both of the Search Policy's requests carry labels."""
        import re
        h = self.campaign(managed=True)
        write_json(h.paths.root / 'catalog/settings.json', {'anonymize_objectives': True})
        operator = Operator(h)
        operator.drive_until(lambda result: events(h.paths, 'round_closed'), limit=1500)
        names = re.compile('|'.join(fixtures.TASKS))
        selections = [p for p in (h.paths.root / 'requests').glob('search_policy-*.json')
                      if read_json(p)['context'].get('mode') == 'anchor_selection']
        self.assertTrue(selections, 'the first free-improvement wave closed with an Anchor selection')
        for path in selections:
            request = read_json(path)
            self.assertEqual(request['payload_kind'], 'anchor_decision')
            self.assertIsNone(names.search(path.read_text()), f'{path.name} names an Objective')
            self.assertTrue(request['context']['eligible_shortlist']['candidates'])
        self.assertTrue(gp.load_snapshot(h.paths)['discovery_screen'])

    def test_a_single_phase_depth_ticket_is_planned_and_implemented_in_one_request(self):
        h = self.campaign(managed=True)
        operator = Operator(h)
        gate = operator.drive({'human'})
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': Path(gate['human']['dossiers'][0]).stem,
                            'selection_rationale': 'fixture choice'})
        gp.human_command(h.paths, action)
        write_json(h.paths.root / 'catalog/settings.json', {'single_phase_implement': True,
                                                            'compact_planning_context': True})
        first = operator.drive_until(lambda result: any(i.get('phase') == 'implement' for i in result['work']))
        # Planning read every experiment as a status row.
        planned = [read_json(p)['context'] for p in (h.paths.root / 'requests').glob('search_policy-*.json')]
        rows = [row for context in planned for row in (context.get('research_state') or {}).get('experiments', {}).values()]
        self.assertTrue(rows)
        self.assertTrue(all(set(row) <= {'status', 'node_id', 'goal_revision', 'goal_id', 'approach_id',
                                         'parent_node_id', 'question'} for row in rows))
        item = next(i for i in first['work'] if i.get('phase') == 'implement')
        brief = read_json(Path(item['request_path']))
        self.assertEqual(brief['payload_kind'], 'implement_response')
        self.assertTrue(item['response_path'].endswith('-improve-implement.json'))
        # A focused brief: no pending intents to reconcile, the Parent whole, other nodes compact.
        context, ticket = brief['context'], brief['ticket']
        self.assertEqual(context['pending_intents'], [])
        for node_id, summary in context['evidence_view']['nodes'].items():
            compact = summary.get('detail_note', '').startswith('Compact:')
            self.assertEqual(compact, node_id not in {ticket['parent_node_id'],
                                                      gp.load_snapshot(h.paths)['lineages'][ticket['lineage_id']]['anchor']})
        self.assertLessEqual(len(context['handoff']), 8)
        ticket_id = item['ticket_id']
        operator.drive_until(lambda result: any(e['detail']['ticket_id'] == ticket_id
                                                for e in events(h.paths, 'ticket_recorded')))
        requests = h.paths.root / 'requests'
        self.assertFalse(list(requests.glob(f'{ticket_id}-improve-plan-*.json')), 'no separate plan request')
        self.assertFalse(list(requests.glob(f'{ticket_id}-improve-apply-*.json')), 'no separate apply request')
        for name in ('intent_bound', 'implementation_recorded'):
            self.assertEqual(sum(e['detail']['ticket_id'] == ticket_id for e in events(h.paths, name)), 1, name)
        self.assertTrue((h.paths.root / 'implement_bindings' / f'{ticket_id}.json').is_file())
        performed = [(step['step'], step['target']) for result in operator.history for step in result['performed']]
        self.assertIn(('bind', f'{ticket_id}:improve:implement'), performed)

    def test_smoke_waits_for_a_background_environment_install_and_reports_a_failed_one(self):
        import os
        h = self.campaign()
        operator = Operator(h)
        due = operator.drive_until(lambda result: any(i.get('step') == 'smoke' for i in result['work']))
        smoke = next(i for i in due['work'] if i.get('step') == 'smoke')
        marker = h.paths.slots / f"slot-{smoke['slot']}.env"
        write_json(marker, {'status': 'installing', 'pid': os.getpid()})
        installing = operator.advance()
        self.assertNotIn(smoke['id'], [i['id'] for i in installing['work']])
        [waiting] = [i for i in installing['waiting'] if i['id'] == f"{smoke['ticket_id']}:environment"]
        self.assertIn('still installing', waiting['reason'])
        self.assertFalse(waiting.get('blocked'))
        for status in ({'status': 'failed'}, {'status': 'installing', 'pid': 2 ** 22 + 12345}):
            write_json(marker, status)
            stopped = operator.advance()
            [item] = [i for i in stopped['waiting'] if i['id'] == f"{smoke['ticket_id']}:environment"]
            self.assertTrue(item['blocked'], status)
        write_json(marker, {'status': 'ready'})
        self.assertIn(smoke['id'], [i['id'] for i in operator.advance()['work']])

    def test_a_refused_node_curation_returns_to_curate_under_the_same_id(self):
        from src.protocol.policy_core import knowledge_campaign
        from tests.test_knowledge_tree import SCENARIO
        h = self.campaign(managed=True)
        write_json(h.paths.root / 'knowledge/settings.json', {'tree': 'knowledge/shared', 'scenario_id': SCENARIO['scenario_id'],
                                                              'read_foreign': True, 'write': True})
        knowledge_campaign.tree(h.paths.root).register_scenario(SCENARIO)
        operator = Operator(h)
        first = operator.drive_until(lambda result: any(i.get('step') == 'knowledge' for i in result['work']))
        item = next(i for i in first['work'] if i.get('step') == 'knowledge')
        self.assertEqual((item['role'], item['mode']), ('curate', 'node'))
        write_json(Path(item['response_path']), {'tree_decision': 'skipped', 'reason': 'Skipped yet carries a patch.',
                                                 'patch': {'reason': 'Should not be here.', 'ops': [{'op': 'node.retire', 'id': 'f-x'}]}})
        refused = operator.advance()
        [returned] = [i for i in refused['work'] if i['id'] == item['id']]
        self.assertIn('skipped node writes nothing', returned['rejection'])
        self.assertEqual(returned['response_path'], item['response_path'])
        write_json(Path(item['response_path']), {'tree_decision': 'skipped', 'reason': 'Repeats what the tree holds.'})
        accepted = operator.advance()
        self.assertIn(('curate_node', item['id']), [(s['step'], s['target']) for s in accepted['performed']])
        self.assertEqual(knowledge_campaign.record(h.paths.root, item['ticket_id'])['decision'], 'skipped')

    def test_interrupted_cleanup_and_close_resume_once_with_or_without_a_catalog(self):
        for managed in (False, True):
            with self.subTest(catalog=managed):
                h = self.campaign(managed=managed)
                operator = Operator(h)
                before = h.paths.snapshot.read_bytes()
                with loop.exclusive(h.paths):
                    self.assertEqual(operator.advance()['status'], 'busy')
                self.assertEqual(h.paths.snapshot.read_bytes(), before, 'a concurrent advance changes nothing')
                interrupted = {'cleanup': False, 'close': False}
                real_remove, real_finish = node_archive._remove_finalized_worktree, gp._finish_round_close

                def remove_once(repo, slot):
                    if not interrupted['cleanup']:
                        interrupted['cleanup'] = True
                        raise RuntimeError('interrupted after record, before cleanup')
                    return real_remove(repo, slot)

                def finish_once(paths, transaction, view):
                    if not interrupted['close']:
                        interrupted['close'] = True
                        raise RuntimeError('interrupted after the round close committed')
                    return real_finish(paths, transaction, view)

                with mock.patch.object(node_archive, '_remove_finalized_worktree', side_effect=remove_once), \
                        mock.patch.object(gp, '_finish_round_close', side_effect=finish_once):
                    resumed = None
                    for _ in range(120):
                        try:
                            result = operator.advance()
                        except RuntimeError:
                            continue
                        if resumed:
                            self.assertIn(resumed, [item['id'] for item in result['work']],
                                          'unfinished cleanup is handed out again at once')
                            resumed = None
                        if gp.load_snapshot(h.paths)['round'] >= 2:
                            break
                        for item in result['work']:
                            try:
                                operator.do(item)
                            except RuntimeError:
                                resumed = item['id']
                self.assertTrue(all(interrupted.values()))
                self.assertEqual(set(Counter(e['detail']['round'] for e in events(h.paths, 'round_planned')).values()), {1},
                                 'no round planned twice')
                closes = Counter(e['round'] for e in events(h.paths, 'round_evidence_closed') + events(h.paths, 'round_closed')
                                 if e['event'] == 'round_closed' or not e['detail'].get('shortlists'))
                self.assertEqual(set(closes.values()), {1}, 'every round closed once')
                recorded = Counter(e['detail']['ticket_id'] for e in events(h.paths, 'ticket_recorded'))
                self.assertEqual(set(recorded.values()), {1}, 'no ticket recorded or evaluated twice')
                self.assertEqual(reviews.enabled(h.paths.root), managed)
                # Repeating advance at the same state performs nothing new.
                result = operator.advance()
                sequence = gp.load_snapshot(h.paths)['sequence']
                repeat = operator.advance()
                self.assertEqual((repeat['performed'], gp.load_snapshot(h.paths)['sequence']), ([], sequence))
                self.assertEqual([i['id'] for i in repeat['work']], [i['id'] for i in result['work']])


if __name__ == '__main__':
    unittest.main()
