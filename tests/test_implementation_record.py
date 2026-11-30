"""Verified implementation records reach Analyze and the node archive, never another ticket."""
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from src.protocol import graph_policy as gp

from gitpush import node_archive

from server import slot_receipts
from src.protocol.policy_core import ProtocolError, canonical_hash, read_json, write_json
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture

SOURCE = "import optimizer\n\ndef layer_signal(batch):\n    return entropy(batch)\n"


class ImplementationRecordTest(unittest.TestCase):
    def setUp(self):
        self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths
        self.h.reach_finetune()
        self.h.run_rounds(1)  # the Blueprint round; the next plan is a Layer-scoped wave
        self.h.settle(gp.plan_command)
        self.reservation = gp.next_command(self.paths, 0)
        self.ticket = self.reservation['ticket']
        self.assertEqual((self.ticket['kind'], self.ticket['stage']), ('improve', 'finetune'))
        self.observable = f"{self.ticket['layer_id']}_entropy"
        intent = fixtures.intent(observables=(self.observable,),
                                 batch_size=self.reservation['stage_profile']['suggestion_batch_size'])
        self.intent = gp.bind_intent_command(self.paths, self.ticket['ticket_id'], self.write('intent.json', intent))['research_intent']
        self.worktree = self.h.repo / '.worktrees/slot-0'
        (self.worktree / 'runs/staging').mkdir(parents=True)
        (self.worktree / 'optimize.py').write_text(SOURCE)
        (self.worktree / 'runs/staging/requirements.lock').write_bytes(b'lock')

    def write(self, name, payload):
        path = self.h.repo / name; write_json(path, payload); return path

    def record(self, **overrides):
        payload = {'ticket_id': self.ticket['ticket_id'], 'intent_hash': canonical_hash(self.intent),
                   'status': 'implemented',
                   'changes': [{'path': 'optimize.py', 'locator': 'def layer_signal',
                                'summary': 'Adds the batch entropy signal the intent registered.'}],
                   'observable_sources': [{'observable': self.observable, 'path': 'optimize.py',
                                           'locator': 'return entropy(batch)'}],
                   'deviations': [], 'missing': []}
        payload.update(overrides)
        return payload

    def bind(self, name='record.json', **overrides):
        return gp.bind_implementation_command(self.paths, self.ticket['ticket_id'], self.write(name, self.record(**overrides)))

    def stage_seeds(self, status='ok'):
        staging = self.worktree / 'runs/staging'
        for seed in self.ticket['seeds']:
            (staging / f'seed-{seed}').mkdir(exist_ok=True)
            write_json(staging / f'seed-{seed}/summary.json', fixtures.evaluator_summary(
                seed=seed, status=status, batch_size=self.reservation['stage_profile']['suggestion_batch_size']))

    def analyze(self):
        brief = read_json(Path(gp.brief_command(self.paths, 0, 'analyze')['brief']))
        write_json(Path(brief['response_path']), fixtures.analysis(brief['context']['node_id'], observables=(self.observable,)))
        return brief

    def finish(self):
        def git(repo, *args):
            if args[:2] == ('worktree', 'remove'):
                shutil.rmtree(Path(args[-1]))
            return 'fixture-source'
        with patch.object(node_archive, 'git', side_effect=git):
            return node_archive._finalize(self.paths, 0)

    # -- 1. Analyze can locate registered observables; false claims are caught ----

    def test_claims_are_checked_against_the_actual_candidate_and_reach_analyze(self):
        for overrides, message in (
                ({'changes': [{'path': 'external/helper.py', 'summary': 'Claims a helper that does not exist.'}]},
                 'not changed relative to the code Parent'),
                ({'observable_sources': [{'observable': self.observable, 'path': 'optimize.py', 'locator': 'def missing_probe'}]},
                 'is not at optimize.py'),
                ({'observable_sources': []}, 'without a source location'),
                ({'intent_hash': '0' * 64}, 'another bound intent')):
            with self.subTest(message=message), self.assertRaisesRegex(ProtocolError, message):
                self.bind(**overrides)
        bound = self.bind()
        self.assertEqual(bound['changed_files']['modified'], ['optimize.py'])
        asked = next(item for item in gp.advance_command(self.paths)['work'] if item['ticket_id'] == self.ticket['ticket_id'])
        self.assertEqual((asked['kind'], asked['step']), ('slot', 'smoke'), 'an implemented ticket awaits evaluation, not an agent')
        self.stage_seeds()
        record = self.analyze()['context']['implementation_record']
        self.assertEqual(record['record']['observable_sources'][0]['locator'], 'return entropy(batch)')
        self.assertEqual(record['verified']['changed_files']['modified'], ['optimize.py'])
        self.assertTrue(Path(record['path']).is_file())

    # -- 2. Legacy acknowledgements and unfinished work are explicit ---------------

    def test_legacy_gap_is_explicit_and_unfinished_work_cannot_be_evaluated(self):
        slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)  # legacy: no record
        self.stage_seeds()
        legacy = self.analyze()['context']['implementation_record']
        self.assertEqual(legacy['status'], 'missing')
        self.assertIn('not evidence of failure', legacy['note'])
        for seed_dir in (self.worktree / 'runs/staging').glob('seed-*'):
            shutil.rmtree(seed_dir)  # back before formal evaluation
        self.bind('blocked.json', status='blocked', changes=[], observable_sources=[],
                  obstacle='The pretrained decoder cannot load under the frozen memory limit.')
        with self.assertRaisesRegex(ProtocolError, 'reports blocked'):
            slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)
        self.bind('incomplete.json', status='incomplete', missing=['The entropy probe is not yet wired in.'])
        with self.assertRaisesRegex(ProtocolError, 'reports incomplete'):
            slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)

    def test_revised_intent_requires_a_new_apply_before_sealing(self):
        self.bind()
        tid = self.ticket['ticket_id']
        revised = dict(self.intent, falsifier='The registered signal leaves the measured choices unchanged.')
        self.intent = gp.bind_intent_command(self.paths, tid, self.write('revision.json', revised))['research_intent']
        work = next(w for w in gp.advance_command(self.paths)['work'] if w.get('ticket_id') == tid)
        self.assertEqual((work['role'], work['phase']), ('improve', 'apply'))
        with self.assertRaisesRegex(ProtocolError, 'current intent'):
            slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, seal=True)
        seal = self.worktree / 'runs/staging/candidate-seal.json'
        self.assertFalse(seal.exists())
        self.bind('new-implementation.json')
        slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, seal=True)
        self.assertTrue(seal.is_file())
        changed = dict(self.intent, falsifier='This design has a different falsifier after the seal.')
        with self.assertRaisesRegex(ProtocolError, 'after evaluation'):
            gp.bind_intent_command(self.paths, tid, self.write('too-late.json', changed))

    def test_an_implemented_claim_never_turns_a_failed_run_into_success(self):
        self.bind()
        self.stage_seeds(status='buggy')
        self.analyze()
        outcome = self.finish()
        node = read_json(self.paths.root / 'nodes' / f"{outcome['node_id']}.json")
        self.assertEqual(node['implementation_record']['status'], 'implemented')
        self.assertNotEqual(node['execution_status'], 'ok')

    # -- 3. Archive, retry and slot reuse never mix records ------------------------

    def test_archive_retry_and_slot_reuse_keep_records_with_their_ticket(self):
        bound = self.bind()
        self.assertTrue(gp.bind_implementation_command(self.paths, self.ticket['ticket_id'], self.h.repo / 'record.json')['already_bound'])
        slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)
        (self.worktree / 'optimize.py').write_text(SOURCE + '# a later edit\n')
        with self.assertRaisesRegex(ProtocolError, 'changed after its implementation record'):
            slot_receipts.inspect_slot(self.h.repo, 'campaign', 0, ready=True, changes=True)
        (self.worktree / 'optimize.py').write_text(SOURCE)
        self.stage_seeds(); self.analyze()
        staged = read_json(self.worktree / 'runs/staging/implementation.json')
        outcome = self.finish()
        node = read_json(self.paths.root / 'nodes' / f"{outcome['node_id']}.json")
        archived = self.paths.run / node['implementation_record']['path']
        self.assertEqual(read_json(archived), staged)
        self.assertEqual(node['implementation_record']['bundle_digest'], bound['bundle_digest'])

        reservation = gp.next_command(self.paths, 0)
        self.assertNotEqual(reservation['ticket']['ticket_id'], self.ticket['ticket_id'])
        worktree = self.h.repo / '.worktrees/slot-0'
        (worktree / 'runs/staging').mkdir(parents=True)
        (worktree / 'optimize.py').write_text(SOURCE)
        (worktree / 'runs/staging/requirements.lock').write_bytes(b'lock')
        write_json(worktree / 'runs/staging/implementation.json', staged)  # a previous ticket's record
        layer = reservation['ticket']['layer_id']
        intent = fixtures.intent(observables=(f'{layer}_entropy',), batch_size=reservation['stage_profile']['suggestion_batch_size'],
                                 parallel_rationale='Independent fixture ticket.')
        gp.bind_intent_command(self.paths, reservation['ticket']['ticket_id'], self.write('intent-2.json', intent))
        self.ticket, self.reservation = reservation['ticket'], reservation
        self.stage_seeds()
        brief = read_json(Path(gp.brief_command(self.paths, 0, 'analyze')['brief']))
        self.assertEqual(brief['context']['implementation_record']['status'], 'missing')
        write_json(Path(brief['response_path']), fixtures.analysis(brief['context']['node_id'], observables=(f'{layer}_entropy',)))
        with self.assertRaisesRegex(ProtocolError, 'not the one this ticket bound'):
            gp.assemble_command(self.paths, 0)


if __name__ == '__main__':
    unittest.main()
