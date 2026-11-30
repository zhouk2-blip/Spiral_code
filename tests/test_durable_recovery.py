"""Run-control recovery with and without a knowledge catalog.

Every scenario interrupts a real command in a temporary campaign, then repeats
the normal command. No evaluator, oracle or real run is touched.
"""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from src.protocol import graph_policy as gp

from gitpush import node_archive
from src.protocol.policy_core import ProtocolError, read_json, write_json
from src.protocol.policy_core import handoffs, transactions
from src.protocol.policy_core.catalog import maintenance as catalog_maintenance, reviews
from src.protocol.policy_core.catalog import CatalogStore
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests import test_research_campaign_integration as managed_fixture
from tests.test_shared_handoffs import PROPOSAL


class Interrupted(RuntimeError):
    pass


class RecoveryScenarios:
    """Shared scenarios; subclasses choose whether a catalog is enabled."""

    managed = False

    def setUp(self):
        if self.managed:
            managed = managed_fixture.ManagedCampaignTest(); managed.setUp(); self.addCleanup(managed.doCleanups)
            self.h = managed.h
            store = CatalogStore(self.h.paths.root); store.publish(store.stage(store.build()))
        else:
            self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths
        self.assertEqual(reviews.enabled(self.paths.root), self.managed)

    # -- helpers ------------------------------------------------------------

    def snapshot(self):
        return gp.load_snapshot(self.paths)

    def events(self, name):
        return [json.loads(line) for line in self.paths.events.read_text().splitlines()
                if json.loads(line)['event'] == name]

    def durable(self):
        return self.paths.snapshot.read_bytes(), self.paths.events.read_bytes()

    def crash_on(self, event):
        real = gp.commit
        def commit(paths, snapshot, name, detail):
            if name == event:
                raise Interrupted(f'interrupted before {name}')
            return real(paths, snapshot, name, detail)
        return patch.object(gp, 'commit', side_effect=commit)

    def evaluate_round(self, offset=.4):
        work = self.h.settle(gp.plan_command)
        for position, _ in enumerate(work['tickets']):
            gp.next_command(self.paths, position % 2); self.h.evaluate(position % 2, offset)
        return work

    def pending(self):
        return [(item['kind'], item['state']) for item in gp.status_command(self.paths)['pending_transactions']]

    # -- round close --------------------------------------------------------

    def test_a_closed_round_is_never_closed_again(self):
        self.assertTrue(gp.close_round_command(self.paths)['already_closed'], 'no plan, nothing to close')
        self.h.run_rounds(2)
        before, result = self.durable(), gp.close_round_command(self.paths)
        self.assertEqual(self.durable(), before)
        self.assertEqual(result['round'], 2)
        self.assertEqual(gp.close_round_command(self.paths), result)
        self.assertEqual(self.snapshot()['round'], 2)

    def test_close_interrupted_before_commit_applies_the_anchor_once(self):
        self.h.run_rounds(4)
        self.evaluate_round()
        stage, round_number = self.snapshot()['stage'], self.snapshot()['round']
        self.assertEqual(stage, 'discovery')
        self.assertTrue(self.snapshot()['discovery_screen'], 'a free-improvement wave, closed by an Anchor selection')
        closed_before = len(self.events('round_closed'))
        with self.crash_on('round_closed'), self.assertRaises(Interrupted):
            self.h.settle(gp.close_round_command)
        self.assertEqual(self.pending(), [('round_close', handoffs.ACCEPTED)])
        self.assertEqual(self.snapshot()['round'], round_number)
        result = gp.close_round_command(self.paths)
        snapshot = self.snapshot()
        self.assertEqual(snapshot['round'], round_number + 1)
        self.assertEqual(len(self.events('round_closed')), closed_before + 1)
        for lineage in snapshot['lineages'].values():
            entries = [e for e in lineage.get('anchor_history', []) if e.get('round') == round_number]
            self.assertLessEqual(len(entries), 1)
        self.assertTrue(Path(result['report']).is_file())
        self.assertEqual(self.pending(), [])
        before = self.durable()
        self.assertEqual(gp.close_round_command(self.paths), result)
        self.assertEqual(self.durable(), before)

    def test_close_committed_before_its_report_is_finished_before_the_next_plan(self):
        self.h.run_rounds(1)
        self.evaluate_round()
        round_number = self.snapshot()['round']
        with patch.object(gp, '_write_report', side_effect=Interrupted('interrupted after commit')):
            with self.assertRaises(Interrupted):
                self.h.settle(gp.close_round_command)
        self.assertEqual(self.snapshot()['round'], round_number + 1)
        self.assertEqual(self.pending(), [('round_close', handoffs.COMMITTED)])
        work = self.h.settle(gp.plan_command)
        self.assertEqual(work['round'], round_number + 2)
        closed = transactions.read(self.paths.root, 'close', round_number + 1)
        self.assertTrue(Path(closed['result']['report']).is_file())
        self.assertEqual(self.snapshot()['round'], round_number + 1, 'resume never advances the round')
        self.assertEqual(self.pending(), [])

    # -- plan -----------------------------------------------------------------

    def test_saved_plan_is_registered_as_saved(self):
        self.h.run_rounds(1)
        with self.crash_on('round_planned'), self.assertRaises(Interrupted):
            self.h.settle(gp.plan_command)
        self.assertEqual(self.pending(), [('plan', handoffs.ACCEPTED)])
        saved = transactions.read(self.paths.root, 'plan', 2)['plan']
        work = gp.plan_command(self.paths)
        self.assertEqual(work, saved, 'the saved plan, including its creation time, is not recomputed')
        self.assertEqual(self.snapshot()['active_plan']['plan_hash'], saved['plan_hash'])
        self.assertEqual([e['detail']['round'] for e in self.events('round_planned')], [1, 2])
        self.assertEqual(self.pending(), [])

    # -- node completion ------------------------------------------------------

    def test_recorded_node_finishes_cleanup_without_recording_again(self):
        self.h.settle(gp.plan_command)
        reservation = gp.next_command(self.paths, 0); ticket = reservation['ticket']
        gp.bind_idea_command(self.paths, ticket['ticket_id'], self.write('idea.json', PROPOSAL))
        intent = fixtures.intent(batch_size=reservation['stage_profile']['suggestion_batch_size'])
        if ticket.get('catalog_version'):
            release = CatalogStore(self.paths.root).load(ticket['catalog_version'])
            families = sorted(catalog_maintenance.active(release['families']))
            intent['catalog_selection'] = {
                'choice': 'new_mechanism' if families else 'new_family', 'catalog_version': release['version'],
                'nearest_mechanism_ids': [], 'nearest_family_ids': families[:1],
                'family_ids': families[:1] or ['f-fixture'], 'reason': 'Synthetic identity admission.',
                'distinction': 'Independent fixture intervention.', 'family_reason': 'Fixture grouping.'}
        gp.bind_intent_command(self.paths, ticket['ticket_id'], self.write('intent.json', intent))
        worktree = self.h.repo / '.worktrees/slot-0'; staging = worktree / 'runs/staging'
        staging.mkdir(parents=True); (worktree / 'optimize.py').write_bytes(b'variant = 902\n')
        (staging / 'requirements.lock').write_bytes(b'lock')
        for seed in ticket['seeds']:
            (staging / f'seed-{seed}').mkdir()
            write_json(staging / f'seed-{seed}/summary.json', fixtures.evaluator_summary(
                seed=seed, batch_size=reservation['stage_profile']['suggestion_batch_size']))
        analyze = read_json(Path(gp.brief_command(self.paths, 0, 'analyze')['brief']))
        analysis = fixtures.analysis(analyze['context']['node_id'])
        if analyze['context'].get('require_layered_evidence'):
            analysis['evidence_interpretation'] = {
                'claims': {layer: {'status': 'undetermined', 'prediction': 'Fixture prediction.',
                                   'observed': 'Synthetic fixture output.', 'baseline_type': 'code_parent',
                                   'sources': [f"policy/nodes/{analysis['node_id']}.json"],
                                   'reason': 'Protocol only.'}
                           for layer in ('execution', 'direct_behavior', 'downstream_behavior', 'score', 'contribution')},
                'falsifier_layers': ['direct_behavior'], 'interpretation_status': 'needs_review'}
        write_json(Path(analyze['response_path']), analysis)

        def git(repo, *args):
            return 'fixture-source'
        with patch.object(node_archive, 'git', side_effect=git), \
             patch.object(node_archive, '_remove_finalized_worktree',
                          side_effect=ProtocolError('simulated cleanup interruption')):
            with self.assertRaisesRegex(ProtocolError, 'cleanup interruption'):
                node_archive._finalize(self.paths, 0)
        self.assertEqual(self.pending(), [('finalization', handoffs.COMMITTED)])
        self.assertTrue(worktree.exists())
        before = self.durable()
        with patch.object(node_archive, 'git', side_effect=git), \
             patch.object(gp, 'assemble_command') as assembler:
            outcome = node_archive._finalize(self.paths, 0)
        assembler.assert_not_called()
        self.assertTrue(outcome['already_recorded'])
        self.assertEqual(self.durable(), before)
        self.assertEqual(len(self.events('ticket_recorded')), 1)
        self.assertFalse(worktree.exists())
        self.assertEqual(self.pending(), [])

    def write(self, name, payload):
        path = self.h.repo / name; write_json(path, payload); return path

    # -- records written before run control left the catalog -------------------

    def test_historical_transactions_resume_without_being_rewritten(self):
        self.h.run_rounds(1)
        with self.crash_on('round_planned'), self.assertRaises(Interrupted):
            self.h.settle(gp.plan_command)
        legacy_plan = self.legacy('plan', 2)
        saved = read_json(legacy_plan)
        self.assertEqual(gp.plan_command(self.paths), saved['plan'])
        self.assertEqual(read_json(legacy_plan), saved)
        for position, _ in enumerate(saved['plan']['tickets']):
            gp.next_command(self.paths, position % 2); self.h.evaluate(position % 2, .4)
        with patch.object(gp, '_write_report', side_effect=Interrupted('interrupted after commit')):
            with self.assertRaises(Interrupted):
                self.h.settle(gp.close_round_command)
        legacy_close = self.legacy('close', 2)
        original = legacy_close.read_bytes()
        result = gp.close_round_command(self.paths)
        self.assertEqual(legacy_close.read_bytes(), original, 'a historical record is never rewritten')
        completed = read_json(transactions.path(self.paths.root, 'close', 2))
        self.assertEqual(completed.pop('result'), result)
        self.assertEqual(completed, read_json(legacy_close))
        self.assertEqual(transactions.locate(self.paths.root, 'close', 2), transactions.path(self.paths.root, 'close', 2))
        self.assertEqual(gp.close_round_command(self.paths), result)

    def test_conflicting_historical_close_is_refused(self):
        self.h.run_rounds(1)
        self.evaluate_round()
        with self.crash_on(self.close_event()), self.assertRaises(Interrupted):
            self.h.settle(gp.close_round_command)
        legacy = self.legacy('close', 2)
        record = read_json(legacy); record['base_sequence'] -= 1; write_json(legacy, record)
        before = self.durable()
        with self.assertRaisesRegex(ProtocolError, 'conflicts with campaign state'):
            gp.close_round_command(self.paths)
        self.assertEqual(self.durable(), before)

    def close_event(self):
        return 'round_evidence_closed'

    def legacy(self, kind, round_number):
        """Move a new transaction to where pre-separation runs kept it."""
        current = transactions.path(self.paths.root, kind, round_number)
        legacy = self.paths.root / transactions.LOCATIONS[kind][1] / current.name
        legacy.parent.mkdir(parents=True, exist_ok=True)
        current.rename(legacy)
        self.assertEqual(transactions.locate(self.paths.root, kind, round_number), legacy)
        return legacy


class CatalogDisabledRecoveryTest(RecoveryScenarios, unittest.TestCase):
    managed = False


class CatalogEnabledRecoveryTest(RecoveryScenarios, unittest.TestCase):
    managed = True

    def test_published_ingestion_without_its_receipt_is_finished_once(self):
        self.h.run_rounds(1)
        self.evaluate_round()
        real = reviews.write_json
        def write(path, payload):
            if '/ingestions/' in str(path):
                raise Interrupted('interrupted after catalog publication')
            return real(path, payload)
        store = CatalogStore(self.paths.root)
        earlier = set((store.root / 'ingestions').glob('*.json'))
        with patch.object(reviews, 'write_json', side_effect=write), self.assertRaises(Interrupted):
            self.h.settle(gp.close_round_command)
        published = store.current()
        self.assertEqual(self.pending(), [('round_close', handoffs.COMMITTED)])
        self.assertEqual(set((store.root / 'ingestions').glob('*.json')), earlier)
        self.h.settle(gp.close_round_command)
        receipts = [read_json(p) for p in set((store.root / 'ingestions').glob('*.json')) - earlier]
        self.assertEqual([r['version'] for r in receipts], [published['version']])
        hashes = [c['review_hash'] for c in store.load(published['version'])['changes']]
        self.assertEqual(len(hashes), len(set(hashes)), 'the ingestion is published once')
        self.assertEqual(self.pending(), [])

    def test_published_review_without_its_completion_receipt_is_finished_once(self):
        self.h.run_rounds(1)
        snapshot = self.snapshot(); view = self.paths.ledger().view('campaign', snapshot)
        with self.assertRaises(gp.agents.PendingAgentDecision):
            reviews.request_review(self.paths.root, snapshot, view, manual=True)
        self.h.answer_requests()
        with patch.object(reviews, '_complete_review', side_effect=Interrupted('interrupted after review publication')):
            with self.assertRaises(Interrupted):
                reviews.request_review(self.paths.root, snapshot, view, manual=True)
        store = CatalogStore(self.paths.root)
        published, versions = store.current()['version'], sorted((store.root / 'versions').iterdir())
        self.assertIsNone(read_json(store.root / 'reviews/LAST.json'))
        result = reviews.request_review(self.paths.root, snapshot, view, manual=True)
        self.assertEqual(result['version'], published)
        self.assertEqual(sorted((store.root / 'versions').iterdir()), versions)
        self.assertEqual(read_json(store.root / 'reviews/LAST.json')['version'], published)


if __name__ == '__main__':
    unittest.main()
