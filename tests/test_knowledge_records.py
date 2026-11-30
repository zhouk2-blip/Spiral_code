"""Analyze is cited, Curate revises explicitly, and findings keep one ID into planning."""
import copy
import unittest

from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, agents, canonical_hash, contexts, handoffs, read_json
from src.protocol.policy_core.catalog import CatalogStore, maintenance
from src.protocol.policy_core.research import ResearchStore
from tests import test_research_campaign_integration as managed_fixture
from tests.test_research_process import approach, goal

QUESTION = {'kind': 'open_question', 'content': 'Does the allocation residual matter once variance is calibrated?',
            'conditions': ['fixed profile'], 'status': 'open'}


class KnowledgeRecordTest(unittest.TestCase):
    def setUp(self):
        managed = managed_fixture.ManagedCampaignTest(); managed.setUp(); self.addCleanup(managed.doCleanups)
        self.h, self.paths = managed.h, managed.h.paths
        self.store = CatalogStore(self.paths.root); self.store.publish(self.store.stage(self.store.build()))
        self.ordinary, self.extra = managed.decide, {}
        managed.decide = self.decide

    def decide(self, role, context):
        payload = self.ordinary(role, context)
        if role == 'curate' and context.get('mode') != 'historical_review':
            payload.pop('cluster_updates', None)  # the catalog is the one knowledge record
            nodes = [o['node_id'] for o in context['new_observations']]
            payload['findings'] = [dict(QUESTION, source_node_ids=nodes)] if nodes else []
            payload['catalog_review'].update(copy.deepcopy(self.extra))
        return payload

    def round(self):
        self.h.run_rounds(1)
        return [t['node_id'] for t in gp.load_snapshot(self.paths)['tickets'].values() if t.get('node_id')]

    def test_analyze_is_cited_and_a_cross_experiment_revision_keeps_the_original(self):
        first = self.round()
        target = first[0]
        node = read_json(self.paths.root / 'nodes' / f'{target}.json')
        entry = self.store.current()['entries'][target]
        self.assertEqual(entry['claims']['execution'], node['activation_evidence']['evidence_interpretation']['claims']['execution'])
        self.assertEqual(entry['revisions'], [])
        original = (self.paths.root / 'nodes' / f'{target}.json').read_bytes()

        revision = {'node_id': target, 'layer': 'direct_behavior', 'previous_status': 'undetermined',
                    'revised': {'status': 'counterexample', 'prediction': 'Entropy rises.', 'observed': 'A sibling shows no rise.',
                                'baseline_type': 'code_parent', 'sources': [f'policy/nodes/{target}.json'],
                                'reason': 'Read against the later sibling.'},
                    'evidence': [f'policy/nodes/{target}.json'], 'reason': 'A later sibling contradicts the earlier reading.',
                    'conditions': ['same Parent, fixed profile']}
        self.extra = {'revisions': [revision]}
        self.round()
        entry = self.store.current()['entries'][target]
        self.assertEqual(entry['claims']['direct_behavior']['status'], 'counterexample')
        history = entry['revisions']
        self.assertEqual(len(history), 1)
        self.assertEqual((history[0]['previous']['status'], history[0]['reason'], history[0]['conditions']),
                         ('undetermined', revision['reason'], revision['conditions']))
        self.assertEqual((self.paths.root / 'nodes' / f'{target}.json').read_bytes(), original, 'the Analyze report is untouched')
        self.extra = {}
        self.round()
        self.assertEqual(len(self.store.current()['entries'][target]['revisions']), 1, 'later builds carry it once')

    def test_a_finding_keeps_one_id_through_handoff_and_research_goal(self):
        nodes = self.round()
        identifier = handoffs.finding_id(dict(QUESTION, source_node_ids=nodes))
        release = self.store.current()
        stored = release['handoffs'][identifier]
        self.assertEqual((stored['kind'], stored['content']), ('open_question', QUESTION['content']))
        snapshot = gp.load_snapshot(self.paths); view = self.paths.ledger().view('campaign', snapshot)
        context = contexts.compact_context('search_policy', agents.context_for('search_policy', evidence_view=view),
                                           self.paths.root, snapshot, view=view)
        self.assertEqual(context['handoff'][identifier]['finding_id'], identifier)
        self.assertIn(identifier, context['evidence_index']['handoff_ids'])
        policy = self.h.depth_policy(nodes[0]); policy['curate_findings_used'] = [identifier]
        agents.validate('search_policy', policy, context)
        policy['curate_findings_used'] = ['h-' + '0' * 16]
        with self.assertRaisesRegex(agents.AgentContractError, 'unknown Curate findings'):
            agents.validate('search_policy', policy, context)

        research = ResearchStore(self.paths.root, 'L01')
        planned = dict(goal(), sources=nodes[:1], finding_ids=[identifier])
        state = research.update({'goals': [planned], 'approaches': [dict(approach(), sources=nodes[:1])]},
                                 release['entries'], release['version'], persist=False, findings=release['handoffs'])
        self.assertEqual(state['goals']['g-main']['finding_ids'], [identifier])
        with self.assertRaisesRegex(ProtocolError, 'unknown Curate finding'):
            research.update({'goals': [dict(planned, finding_ids=['h-' + 'f' * 16])]}, release['entries'],
                            release['version'], persist=False, findings=release['handoffs'])

    def test_repeating_a_close_neither_reingests_nor_overwrites(self):
        self.round()
        versions = sorted((self.store.root / 'versions').iterdir())
        receipts = sorted((self.store.root / 'ingestions').iterdir())
        result = gp.close_round_command(self.paths)
        self.assertEqual(gp.close_round_command(self.paths), result)
        self.assertEqual((sorted((self.store.root / 'versions').iterdir()), sorted((self.store.root / 'ingestions').iterdir())),
                         (versions, receipts))


class CurateContractTest(unittest.TestCase):
    def report(self):
        return {'saturation': {'status': 'open', 'reason': 'The fixture keeps the evidence state open.'}}

    def test_one_knowledge_record_per_mode_and_no_silent_reinterpretation(self):
        managed = {'catalog': {'version': 'v-test'}, 'new_observations': [
            {'node_id': 'n-000000000001', 'analysis_interpreted': True}]}
        with self.assertRaisesRegex(agents.AgentContractError, 'return cluster_updates'):
            agents.validate('curate', self.report(), {'new_observations': []})
        report = self.report()
        report['catalog_review'] = {'reason': 'Fixture.', 'coverage': {'nodes': {'n-000000000001': {
            'status': 'interpreted', 'reason': 'Cites the Analyze report.', 'sources': ['policy/nodes/n-000000000001.json'],
            'gaps': []}}}}
        agents.validate('curate', report, managed)
        report['catalog_review']['interpretations'] = {'n-000000000001': {'claims': {}}}
        with self.assertRaisesRegex(agents.AgentContractError, 'already carry an Analyze interpretation'):
            agents.validate('curate', report, managed)

    def test_legacy_lists_keep_their_ids_and_stored_records_read_as_findings(self):
        lesson = {'statement': 'A matched control remains necessary.', 'source_node_ids': ['n-000000000001'],
                  'conditions': ['fixed profile'], 'status': 'open'}
        expected = 'h-' + canonical_hash({'kind': 'lessons', 'item': {k: v for k, v in lesson.items() if k != 'status'}})[:16]
        findings = handoffs.findings_from_report({'lessons': [lesson], 'open_questions': ['Is the residual needed here?']})
        self.assertIn(expected, findings)
        self.assertEqual((findings[expected]['kind'], findings[expected]['content']), ('lesson', lesson['statement']))
        legacy = handoffs.as_finding(expected, {'kind': 'lessons', 'content': lesson, 'status': 'open',
                                                 'source_node_ids': ['n-000000000001']})
        self.assertEqual((legacy['kind'], legacy['content'], legacy['conditions']), ('lesson', lesson['statement'], ['fixed profile']))

    def test_a_revision_must_name_the_claim_it_replaces(self):
        entries = {'n-000000000001': {'claims': {'score': {'status': 'supported', 'sources': ['a'], 'reason': 'r'}}}}
        revision = {'node_id': 'n-000000000001', 'layer': 'score', 'previous_status': 'undetermined',
                    'revised': {'status': 'mixed', 'reason': 'r'}, 'evidence': ['b'], 'reason': 'A stale view.', 'conditions': []}
        with self.assertRaisesRegex(ProtocolError, 'current claim is supported'):
            maintenance.apply_revisions(entries, {'revisions': [revision]}, 'h1')
        revision['previous_status'] = 'supported'
        maintenance.apply_revisions(entries, {'revisions': [revision]}, 'h1')
        maintenance.apply_revisions(entries, {'revisions': [revision]}, 'h1')
        self.assertEqual(len(entries['n-000000000001']['revisions']), 1)
        self.assertEqual(entries['n-000000000001']['claims']['score']['sources'], ['b'])


if __name__ == '__main__':
    unittest.main()
