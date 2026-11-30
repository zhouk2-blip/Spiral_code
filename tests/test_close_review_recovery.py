"""Frozen research evidence and additive recovery of legacy close reports."""
import copy
import unittest
from pathlib import Path
from unittest import mock

from src.protocol import graph_policy
from src.protocol.policy_core import ProtocolError, agents, contexts, read_json, write_json
from src.protocol.policy_core import file_sha256
from src.protocol.policy_core.research import ResearchStore
from src.protocol.policy_core import transactions
from src.protocol.policy_core.catalog import reviews
from tests import test_research_reviews as fixtures
from tests import test_research_catalog as catalog_fixture
from tests import test_research_campaign_integration as integration_fixture


class CloseReviewRecoveryTest(unittest.TestCase):
    node = catalog_fixture.CatalogTest.node

    def setUp(self):
        fixtures.ReviewContextTest.setUp(self)
        self.snapshot.update(stage='research_in_depth', campaign_status='research_in_depth',
                             research_direction={'selected_lineage': 'L01'})
        write_json(self.root / 'snapshot.json', self.snapshot)
        self.research = ResearchStore(self.root, 'L01')
        self.state = self.research.load()
        self.version = self.research.save(self.state)

    def report(self, source):
        return {'cluster_updates': [], 'saturation': {'status': 'open',
                'reason': 'Fixture only.'}, 'catalog_review': {
                    'reason': 'Read frozen research evidence.',
                    'base_version': self.store.current()['version'],
                    'source_hashes': {str(source.relative_to(self.root.parent)): file_sha256(source)}}}

    def test_context_revision_survives_completed_ticket_accounting(self):
        context = contexts.compact_context('curate', {'new_observations': []},
                                          self.root, self.snapshot, view=self.view)
        source = Path(context['research_state']['history_path'])
        report = self.report(source)
        self.state['account']['completed_actions'] += 1
        self.research.save(self.state)
        reviews.finish_round(self.root, self.snapshot, self.view, report)
        self.assertEqual(source, self.research.root / 'versions' / f'{self.version}.json')

    def test_curate_rejects_mutable_research_pointer_before_transaction(self):
        pointer = self.research.root / 'CURRENT.json'
        for name in ['policy/research/L01/CURRENT.json', './policy/research/L01/CURRENT.json', str(pointer)]:
            with self.subTest(source=name):
                report = self.report(pointer)
                report['catalog_review']['source_hashes'] = {name: file_sha256(pointer)}
                with self.assertRaisesRegex(agents.AgentContractError, 'immutable research revision'):
                    agents.validate('curate', report, {})

    def legacy_transaction(self):
        report = self.report(self.research.root / 'CURRENT.json')
        immutable = self.research.root / 'versions' / f'{self.version}.json'
        node = self.root / 'nodes/n-bbbbbbbbbbbb.json'
        report['catalog_review']['source_hashes'].update({
            str(p.relative_to(self.root.parent)): file_sha256(p) for p in (immutable, node)})
        self.snapshot['active_plan'] = {'round': self.snapshot['round']}
        write_json(self.root / 'snapshot.json', self.snapshot)
        transaction = {'snapshot': self.snapshot, 'curate': report, 'results': [],
                       'shortlists': {}, 'anchors': {}, 'base_sequence': 1}
        path = self.root / 'catalog/round_transactions/round-0003.json'
        write_json(path, transaction)
        self.state['account']['completed_actions'] += 1
        self.research.save(self.state)
        corrected = copy.deepcopy(report)
        del corrected['catalog_review']['source_hashes']['policy/research/L01/CURRENT.json']
        return path, transaction, corrected

    def request_repair(self, path):
        return transactions.repair(self.root, path, self.snapshot, self.view, 'Correct a legacy source pin.')

    def test_recovery_requires_frozen_typed_response_and_is_additive_idempotent(self):
        path, transaction, corrected = self.legacy_transaction()
        original = path.read_bytes()
        account = (self.research.root / 'CURRENT.json').read_bytes()
        with self.assertRaises(agents.PendingAgentDecision) as pending:
            self.request_repair(path)
        request_bytes = pending.exception.request_path.read_bytes()
        with self.assertRaises(agents.PendingAgentDecision) as repeated:
            self.request_repair(path)
        self.assertEqual(repeated.exception.request_path, pending.exception.request_path)
        self.assertEqual(request_bytes, pending.exception.request_path.read_bytes())
        write_json(pending.exception.response_path, corrected)
        result = self.request_repair(path)
        report, receipt = transactions.resolved_report(self.root, transaction)
        self.assertEqual(report, corrected)
        self.assertEqual(result['recovery'], str(receipt))
        self.assertEqual(self.request_repair(path)['status'], 'already_repaired')
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual((self.research.root / 'CURRENT.json').read_bytes(), account)
        write_json(pending.exception.response_path, {**corrected, 'lessons': []})
        with self.assertRaisesRegex(ProtocolError, 'provenance mismatch'):
            transactions.resolved_report(self.root, transaction)

    def test_changed_real_evidence_cannot_be_repaired(self):
        path, _, _ = self.legacy_transaction()
        node = self.root / 'nodes/n-bbbbbbbbbbbb.json'
        data = read_json(node); data['mechanism_result'] = 'refuted'; write_json(node, data)
        with self.assertRaisesRegex(ProtocolError, 'non-pointer evidence changed'):
            self.request_repair(path)
        self.assertFalse((self.root / 'catalog/round_recoveries').exists())

    def test_recovery_refuses_scientific_report_edits(self):
        path, _, corrected = self.legacy_transaction()
        with self.assertRaises(agents.PendingAgentDecision) as pending:
            self.request_repair(path)
        corrected['saturation']['reason'] = 'Different scientific conclusion.'
        write_json(pending.exception.response_path, corrected)
        with self.assertRaisesRegex(ProtocolError, 'may only remove'):
            self.request_repair(path)
        self.assertEqual(list((self.root / 'catalog/round_recoveries').rglob('accepted.json')), [])

    def test_recovery_requires_exact_immutable_counterpart(self):
        path, transaction, _ = self.legacy_transaction()
        del transaction['curate']['catalog_review']['source_hashes'][
            f'policy/research/L01/versions/{self.version}.json']
        write_json(path, transaction)
        with self.assertRaisesRegex(ProtocolError, 'exact pinned immutable'):
            self.request_repair(path)

    def test_recovery_refuses_completed_or_unsettled_round(self):
        path, transaction, _ = self.legacy_transaction()
        for field, value in [('result', {'round': 3}), ('shortlists', {'L01': {}})]:
            with self.subTest(field=field):
                write_json(path, {**transaction, field: value})
                with self.assertRaisesRegex(ProtocolError, 'unfinished, committed'):
                    self.request_repair(path)

    def test_recovery_cannot_restore_a_missing_research_pointer(self):
        path, _, _ = self.legacy_transaction()
        (self.research.root / 'CURRENT.json').unlink()
        with self.assertRaisesRegex(ProtocolError, 'cannot restore research state'):
            self.request_repair(path)


class LegacyCloseIntegrationTest(unittest.TestCase):
    def test_failed_close_repairs_then_retries_without_repeating_accounting(self):
        managed = integration_fixture.ManagedCampaignTest()
        managed.setUp(); self.addCleanup(managed.doCleanups)
        h = managed.h
        h.run_rounds(12, until='awaiting_human_selection')
        store = catalog_fixture.CatalogStore(h.paths.root)
        store.publish(store.stage(store.build()))
        lineage = graph_policy.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                            'selection_rationale': 'Temporary fixture only.'})
        graph_policy.human_command(h.paths, action)
        h.run_rounds(1)
        research = ResearchStore(h.paths.root, lineage)
        decide = managed.decide

        def legacy_decide(role, context):
            result = decide(role, context)
            if role == 'curate' and context.get('mode') != 'historical_review':
                pointer = research.root / 'CURRENT.json'
                version = read_json(pointer)['version']
                immutable = research.root / 'versions' / (version + '.json')
                result['catalog_review']['source_hashes'] = {
                    str(p.relative_to(h.paths.run)): file_sha256(p) for p in (pointer, immutable)}
            return result

        # Reproduce a pre-fix accepted Curate response, without weakening the
        # actual catalog source validation or round-close/accounting code.
        check = agents._check_curate
        def legacy_check(payload, context):
            copy_payload = copy.deepcopy(payload)
            copy_payload.get('catalog_review', {}).pop('source_hashes', None)
            check(copy_payload, context)

        managed.decide = legacy_decide
        with mock.patch.object(agents, '_check_curate', side_effect=legacy_check):
            with self.assertRaisesRegex(ProtocolError, 'review source changed.*CURRENT'):
                h.run_rounds(1)
        managed.decide = decide
        snapshot = read_json(h.paths.snapshot)
        number = snapshot['round']
        path = transactions.locate(h.paths.root, 'close', number)
        original = read_json(path)
        original_bytes = path.read_bytes()
        state = research.load()
        self.assertEqual(state['account']['completed_actions'], 3)
        before_snapshot, before_events = h.paths.snapshot.read_bytes(), h.paths.events.read_bytes()
        with self.assertRaises(agents.PendingAgentDecision) as pending:
            graph_policy.repair_close_review_command(h.paths, number, 'Restore immutable evidence pins.')
        corrected = copy.deepcopy(original['curate'])
        del corrected['catalog_review']['source_hashes'][f'policy/research/{lineage}/CURRENT.json']
        write_json(pending.exception.response_path, corrected)
        repair = graph_policy.repair_close_review_command(h.paths, number, 'Restore immutable evidence pins.')
        self.assertEqual(path.read_bytes(), original_bytes)
        result = graph_policy.close_round_command(h.paths)
        self.assertEqual(result['curate_recovery'], repair['recovery'])
        self.assertEqual(research.load(), state)
        self.assertEqual(h.paths.snapshot.read_bytes(), before_snapshot)
        self.assertEqual(h.paths.events.read_bytes(), before_events)
        final = read_json(path); final.pop('result')
        self.assertEqual(final, original)
        self.assertEqual(graph_policy.close_round_command(h.paths), result)
        self.assertEqual(research.load(), state)
