"""Maintenance receipts are coverage claims, never proofs of semantic identity."""
import copy
import unittest
from unittest import mock

from src.protocol.policy_core import ProtocolError, read_json, write_json
from src.protocol.policy_core import contexts, agents
from src.protocol.policy_core.catalog import maintenance, reviews
from tests import test_research_catalog as catalog_fixtures
from tests import test_research_process as research_fixtures
from tests.test_research_process import goal, approach


class MaintenanceTest(unittest.TestCase):
    setUp = catalog_fixtures.CatalogTest.setUp
    node = catalog_fixtures.CatalogTest.node

    def baseline(self):
        release = self.store.build()
        self.store.publish(self.store.stage(release))
        return release

    def test_initialize_retries_stage_without_campaign_change(self):
        original = (self.root / 'snapshot.json').read_bytes()
        with mock.patch.object(type(self.store), 'publish', side_effect=RuntimeError('network-free interruption')):
            with self.assertRaises(RuntimeError):
                reviews.initialize(self.root)
        self.assertIsNone(self.store.current())
        result = reviews.initialize(self.root)
        self.assertEqual(result['status'], 'initialized')
        self.assertEqual(reviews.initialize(self.root)['version'], result['version'])
        self.assertEqual(len(list((self.root / 'catalog/versions').iterdir())), 1)
        self.assertEqual((self.root / 'snapshot.json').read_bytes(), original)
        self.assertEqual(self.store.current()['coverage_summary']['counts']['nodes']['unread'], 2)

    def test_identity_search_required_and_variants_reuse_identity(self):
        release = self.baseline()
        with self.assertRaisesRegex(ProtocolError, 'search decision'):
            maintenance.validate_selection(release, None, ['m-new'])
        selection = {'catalog_version': release['version'], 'choice': 'variant',
            'nearest_mechanism_ids': ['m-aaaaaaaaaaaa'], 'nearest_family_ids': [],
            'reason': 'Synthetic fixture reviewed the same intervention.',
            'distinction': 'Only a numeric parameter changes.', 'variant_description': 'New threshold.'}
        maintenance.validate_selection(release, selection, ['m-aaaaaaaaaaaa'])
        with self.assertRaisesRegex(ProtocolError, 'existing mechanism'):
            maintenance.validate_selection(release, selection, ['m-new'])
        with self.assertRaisesRegex(ProtocolError, 'nearest'):
            maintenance.validate_selection(release, {**selection, 'nearest_mechanism_ids': []}, ['m-new'])
        # Equal text did not merge independently registered interventions.
        self.assertEqual(len(self.store.resolve('test principle')), 2)
        new = {'mechanism_id': 'm-new', 'name': 'rephrased principle',
               'source_nodes': ['n-bbbbbbbbbbbb'], 'reason': 'Fixture'}
        with self.assertRaisesRegex(ProtocolError, 'search decision'):
            maintenance.validate_review_admission(release, {'mechanisms': [new]})

    def test_merge_then_split_preserves_versions_and_active_counts(self):
        first = self.baseline()
        merged = self.store.build({'reason': 'Explicit synthetic code comparison.',
            'retirements': {'mechanisms': {'m-bbbbbbbbbbbb': ['m-aaaaaaaaaaaa']}}})
        self.store.publish(self.store.stage(merged))
        self.assertEqual(merged['statistics']['active_mechanisms'], 1)
        self.assertEqual(merged['statistics']['historical_mechanisms'], 1)
        self.assertEqual(self.store.resolve('n-bbbbbbbbbbbb'), ['m-aaaaaaaaaaaa'])
        self.assertEqual(self.store.resolve('n-bbbbbbbbbbbb', first['version']), ['m-bbbbbbbbbbbb'])
        split = self.store.build({'reason': 'Fixture discovers two distinct interventions.',
            'mechanisms': [{'mechanism_id': m, 'name': m, 'source_nodes': ['n-aaaaaaaaaaaa'],
                            'reason': 'Distinct fixture principle.'} for m in ('m-one','m-two')],
            'retirements': {'mechanisms': {'m-aaaaaaaaaaaa': ['m-one','m-two']}}})
        self.store.publish(self.store.stage(split))
        self.assertEqual(self.store.resolve('m-bbbbbbbbbbbb'), ['m-one','m-two'])
        self.assertEqual(split['statistics']['active_mechanisms'], 2)
        self.assertEqual(self.store.build()['version'], split['version'])

    def test_partial_review_receipt_cannot_claim_historical_coverage(self):
        release = self.baseline()
        response = {'reason': 'Read one fixture; missing matched seeds remain scientific work.',
            'coverage': {'nodes': {'n-bbbbbbbbbbbb': {'status': 'inspected_unresolved',
                'sources': ['policy/nodes/n-bbbbbbbbbbbb.json'], 'reason': 'Inspected actual fixture report.',
                'gaps': [{'kind': 'new_experiment', 'question': 'Is the missing Parent seed consistent?',
                          'next_action': 'Evaluate the missing Parent control when authorized.'}]}}}}
        result = self.store.build(response)
        self.assertTrue(result['review_sessions'][-1]['workflow_completed'])
        self.assertFalse(result['coverage_summary']['full_history_processed'])
        self.assertEqual(result['coverage_summary']['unprocessed']['nodes'], ['n-aaaaaaaaaaaa'])
        self.assertEqual(result['coverage_summary']['evidence_gaps']['nodes'], ['n-bbbbbbbbbbbb'])
        self.store.publish(self.store.stage(result))
        self.assertEqual(self.store.build(response)['version'], result['version'])
        self.assertIn('n-aaaaaaaaaaaa', self.store.build()['coverage_summary']['unprocessed']['nodes'])
        response['coverage']['nodes']['n-bbbbbbbbbbbb']['status'] = 'interpreted'
        with self.assertRaisesRegex(ProtocolError, 'current sourced interpretation'):
            self.store.build(response)

    def test_new_result_reopens_mechanism_and_family_synthesis(self):
        self.baseline()
        receipt = {'status': 'interpreted', 'reason': 'Read fixture membership and principle.',
                   'sources': ['policy/nodes/n-aaaaaaaaaaaa.json'], 'gaps': []}
        review = {'reason': 'Fixture reviewed a family.',
            'families': [{'family_id': 'f-test', 'name': 'Test', 'principle': 'Fixture principle', 'reason': 'Fixture'}],
            'mechanisms': [{'mechanism_id': 'm-aaaaaaaaaaaa', 'name': 'Test', 'source_nodes': ['n-aaaaaaaaaaaa'],
                           'family_ids': ['f-test'], 'reason': 'Fixture'}],
            'coverage': {'families': {'f-test': receipt}, 'mechanisms': {'m-aaaaaaaaaaaa': receipt}}}
        self.store.publish(self.store.stage(self.store.build(review)))
        self.node('n-cccccccccccc', 'n-aaaaaaaaaaaa', [0], .2)
        path = self.root / 'nodes/n-cccccccccccc.json'
        node = read_json(path); node['research_intent']['mechanism_ids'] = ['m-aaaaaaaaaaaa']; write_json(path,node)
        fresh = self.store.build()
        self.assertEqual(fresh['review_coverage']['mechanisms']['m-aaaaaaaaaaaa']['status'], 'needs_recheck')
        self.assertEqual(fresh['review_coverage']['families']['f-test']['status'], 'needs_recheck')
        self.assertIn('n-cccccccccccc', fresh['mechanisms']['m-aaaaaaaaaaaa']['source_nodes'])
        self.assertTrue(any(v['node_id'] == 'n-cccccccccccc'
                            for v in fresh['mechanisms']['m-aaaaaaaaaaaa']['variants']))

    def test_curate_cannot_omit_new_node_processing_receipts(self):
        from tests import fixtures
        nid='n-aaaaaaaaaaaa';payload=fixtures.curate_report('Fixture principle',node_ids=[nid])
        context={'new_observations':[{'node_id':nid}],'catalog':{'version':'v-test'}}
        with self.assertRaisesRegex(agents.AgentContractError,'processing coverage'):
            agents.validate('curate',payload,context)
        payload['catalog_review']={'reason':'Explicitly carry unread fixture work.', 'coverage':{'nodes':{
            nid:{'status':'unread','reason':'No inspection claimed; stays in the next review scope.','sources':[],'gaps':[]}}}}
        agents.validate('curate',payload,context)

    def test_unknown_anchor_has_an_actionable_composition_task(self):
        self.baseline()
        view = {'nodes': {p.stem: read_json(p) for p in (self.root/'nodes').glob('*.json')}}
        context = contexts.compact_context('search_policy', {'current_anchor':'n-aaaaaaaaaaaa'},
                                          self.root,self.snapshot,view=view)
        gap = context['catalog']['contribution_gaps'][0]
        self.assertEqual(gap['kind'], 'composition_review')
        self.assertTrue(gap['needs_evidence'])
        self.assertEqual(gap['owner'], 'curate')

    def test_composition_alias_merge_and_split_require_different_followup(self):
        baseline = self.baseline()
        nid = 'n-aaaaaaaaaaaa'
        variant = baseline['entries'][nid]['variant']
        receipt = {'status': 'interpreted', 'reason': 'Inspected fixture source.',
                   'sources': ['policy/nodes/' + nid + '.json'], 'gaps': []}
        composed = self.store.build({'reason': 'Fixture composition inspection.',
            'composition_reviews': {nid: {'status': 'complete', 'code_hash': variant['code_hash'],
                'source_sha256': variant['source_sha256'], 'reason': 'Fixture source.',
                'sources': receipt['sources'], 'unknowns': [], 'components': [
                    {'mechanism_id': 'm-aaaaaaaaaaaa', 'state': 'retained', 'variant_id': 'fixture-v1',
                     'reason': 'Fixture code inspection.', 'sources': receipt['sources']}]}},
            'coverage': {'compositions': {nid: receipt}}})
        self.store.publish(self.store.stage(composed))
        uncertain = copy.deepcopy(composed['composition_reviews'][nid])
        uncertain['components'][0]['state'] = 'uncertain'
        with self.assertRaisesRegex(ProtocolError, 'complete Anchor composition'):
            self.store.build({'reason': 'Cannot silently omit an uncertain component.',
                              'composition_reviews': {nid: uncertain}})
        merged = self.store.build({'reason': 'Fixture explicit same-principle merge.',
            'retirements': {'mechanisms': {'m-aaaaaaaaaaaa': ['m-bbbbbbbbbbbb']}}})
        self.assertEqual(merged['retained_compositions'][nid], ['m-bbbbbbbbbbbb'])
        self.store.publish(self.store.stage(merged))
        split = self.store.build({'reason': 'Fixture discovers distinct components.',
            'mechanisms': [{'mechanism_id': m, 'name': m, 'source_nodes': [nid],
                            'reason': 'Distinct fixture principle.'} for m in ('m-one','m-two')],
            'retirements': {'mechanisms': {'m-bbbbbbbbbbbb': ['m-one','m-two']}}})
        self.assertNotIn(nid, split['retained_compositions'])
        self.assertEqual(split['review_coverage']['compositions'][nid]['status'], 'needs_recheck')
        self.assertTrue(split['composition_reviews'][nid]['unknowns'])

    def test_manual_partial_review_can_continue_and_carries_unread_work(self):
        self.baseline()
        view = {'nodes': {p.stem:read_json(p) for p in (self.root/'nodes').glob('*.json')}}
        with self.assertRaises(agents.PendingAgentDecision) as first:
            reviews.request_review(self.root,self.snapshot,view,manual=True)
        write_json(first.exception.response_path, {'reason':'Fixture partial workflow completed.'})
        done = reviews.request_review(self.root,self.snapshot,view,manual=True)
        self.assertFalse(done['full_history_processed'])
        with self.assertRaises(agents.PendingAgentDecision) as second:
            reviews.request_review(self.root,self.snapshot,view,manual=True)
        self.assertNotEqual(first.exception.request_path, second.exception.request_path)
        pending = read_json(self.root/'catalog/reviews/PENDING.json')
        self.assertEqual(len(pending['context']['review_scope']['carryover']['unprocessed']['nodes']),2)


class PrerequisiteTest(unittest.TestCase):
    setUp = research_fixtures.ResearchProcessTest.setUp
    ticket = research_fixtures.ResearchProcessTest.ticket

    def prepare(self, relation='requires'):
        pre = goal('g-pre'); pre['criteria'][0]['evidence_layer']='direct_behavior'
        route = approach(); route['depends_on'] = [{'id':'g-pre','relation':relation,
            'obstacle':'A positive activation is necessary to use this route.',
            'decision_effect':'If negative, choose a different route.',
            'acceptance':{'criterion_id':'c-answer','conclusions':['supported']}}]
        self.store.update({'goals':[goal(),pre],'approaches':[route]},self.evidence,'v-test')
        self.store.update({'transitions':[{'id':'g-pre','status':'answered','reason':'Measured counterexample.',
            'assessment':{'criteria_revision':1,'criteria':[{'criterion_id':'c-answer',
            'source_nodes':['n-aaaaaaaaaaaa'],'reason':'Direct fixture measurement.',
            'evidence_layer':'direct_behavior','conclusion':'counterexample'}]}}]},self.evidence,'v-test')

    def test_answered_counterexample_does_not_satisfy_positive_prerequisite(self):
        self.prepare()
        with self.assertRaisesRegex(ProtocolError,'prerequisite outcome'):
            self.store.admit([self.ticket()],oracle_per_ticket=300)
        self.assertEqual(self.store.load()['account']['admitted_actions'],0)

    def test_reference_relation_is_not_a_required_prerequisite(self):
        self.prepare('reference')
        self.store.admit([self.ticket()],oracle_per_ticket=300)

    def test_revised_evidence_invalidates_an_otherwise_acceptable_prerequisite(self):
        self.prepare()
        route = approach(); route['depends_on'] = [{'id':'g-pre','relation':'requires',
            'obstacle':'Need the measured negative result before this alternative.',
            'decision_effect':'Negative support changes the experiment.',
            'acceptance':{'criterion_id':'c-answer','conclusions':['counterexample']}}]
        self.store.update({'approaches':[route]},self.evidence,'v-test')
        self.evidence['n-aaaaaaaaaaaa']['evidence_revision']='additional-control'
        self.store.update({'review':{'decision':'validate','reason':'A new control changed evidence.'}},self.evidence,'v-next')
        with self.assertRaisesRegex(ProtocolError,'evidence changed'):
            self.store.admit([self.ticket(catalog_version='v-next')],oracle_per_ticket=300)

    def test_goal_sources_and_counterexamples_enter_search_context(self):
        self.prepare('reference')
        from src.protocol.policy_core.research import ResearchStore
        import shutil
        policy = self.store.policy / 'runs/TEST/policy'
        shutil.copytree(self.store.policy / 'research', policy / 'research')
        write_json(policy/'snapshot.json',{'round':0,'stage':'research_in_depth'})
        snapshot={'stage':'research_in_depth','settings':{'search_seeds':[0]},
                  'research_direction':{'selected_lineage':'L01'}, 'lineages':{}}
        context=contexts.compact_context('search_policy',{},policy,snapshot,view={
            'nodes':{'n-aaaaaaaaaaaa':{'node_id':'n-aaaaaaaaaaaa','lineage_id':'L01'}}})
        self.assertIn('n-aaaaaaaaaaaa',context['evidence_view']['nodes'])
        self.assertIn('g-main',context['research_state']['goals'])
        self.assertEqual(ResearchStore(policy,'L01').load()['goals']['g-pre']['status'],'answered')

    def test_missing_contribution_identity_conditions_or_scope_rejected(self):
        for key in ('mechanism_ids','conditions','contribution_scope'):
            g=goal(); del g['criteria'][0][key]
            with self.subTest(key=key), self.assertRaisesRegex(ProtocolError,'contribution criterion'):
                self.store.update({'goals':[g]},self.evidence,'v-test')

    def test_identity_remapping_alone_does_not_count_as_new_learning(self):
        entry = self.evidence['n-aaaaaaaaaaaa']
        entry['contribution'] = {'conclusion':'positive', 'target_mechanism_ids':['m-one'],
            'resolved_target_mechanism_ids':['m-one'], 'target_identity_unresolved':False}
        finding = {'kind':'counterexample','source_nodes':['n-aaaaaaaaaaaa'], 'finding':'The measured direct prediction failed.'}
        self.store.update({'progress':[finding]},self.evidence,'v-test')
        entry['contribution']['resolved_target_mechanism_ids'] = ['m-canonical']
        result = self.store.update({'progress':[{**finding,'finding':'A new alias for the same result.'}]},self.evidence,'v-next')
        self.assertEqual(len(result['progress']),1)

    def test_split_contribution_invalidates_prerequisite_without_new_progress(self):
        self.evidence['n-aaaaaaaaaaaa']['contribution'] = {
            'conclusion':'positive','target_mechanism_ids':['m-one'],'resolved_target_mechanism_ids':['m-one']}
        pre=goal('g-pre');route=approach()
        route['depends_on']=[{'id':'g-pre','relation':'requires','obstacle':'Need this component.',
            'decision_effect':'Only proceed with supported component contribution.',
            'acceptance':{'criterion_id':'c-answer','conclusions':['supported']}}]
        self.store.update({'goals':[goal(),pre],'approaches':[route]},self.evidence,'v-test')
        self.store.update({'transitions':[{'id':'g-pre','status':'answered','reason':'Fixture controlled contribution.',
            'assessment':{'criteria_revision':1,'criteria':[{'criterion_id':'c-answer','source_nodes':['n-aaaaaaaaaaaa'],
                'reason':'Fixture control.','evidence_layer':'contribution','conclusion':'supported'}]}}]},self.evidence,'v-test')
        self.evidence['n-aaaaaaaaaaaa']['contribution'].update(
            resolved_target_mechanism_ids=['m-one-a','m-one-b'],target_identity_unresolved=True)
        self.store.update({},self.evidence,'v-next')
        with self.assertRaisesRegex(ProtocolError,'identity needs review'):
            self.store.admit([self.ticket(catalog_version='v-next')],oracle_per_ticket=300)

    def test_unrelated_contribution_cannot_answer_registered_question(self):
        self.store.update({'goals':[goal()]},self.evidence,'v-test')
        self.evidence['n-aaaaaaaaaaaa']['contribution']={'conclusion':'positive','target_mechanism_ids':['m-other']}
        with self.assertRaisesRegex(ProtocolError,'registered mechanisms'):
            self.store.update({'transitions':[{'id':'g-main','status':'answered','reason':'Wrong component.',
                'assessment':{'criteria_revision':1,'criteria':[{'criterion_id':'c-answer',
                'source_nodes':['n-aaaaaaaaaaaa'],'reason':'Unrelated ablation.',
                'evidence_layer':'contribution','conclusion':'supported'}]}}]},self.evidence,'v-test')
