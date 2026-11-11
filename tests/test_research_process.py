"""Persistent experimental goals: answers, revisions, admission and recovery."""
import tempfile
import copy
import unittest
from pathlib import Path
from src.protocol.policy_core import ProtocolError
from src.protocol.policy_core.research import ResearchStore


def goal(gid='g-main', kind='question'):
    return {'goal_id': gid, 'kind': kind, 'question': 'Does uncertainty help this Parent?',
            'global_relation': 'Explains allocation of the selected lineage budget.',
            'sources': ['n-aaaaaaaaaaaa'], 'criteria': [{'criterion_id': 'c-answer',
                'kind': 'evidence', 'evidence_layer': 'contribution', 'description': 'A matched removal answers the contribution question.',
                'mechanism_ids': ['m-one'], 'contribution_scope': 'component', 'conditions': ['matched Parent']}],
            'scope': 'current composition', 'understanding': 'Contribution not yet established.', 'obstacles': ['contribution unknown'],
            'depends_on': []}


def approach(aid='a-one', gid='g-main'):
    return {'approach_id': aid, 'goal_id': gid, 'idea': 'Remove the allocation residual.',
            'conditions': ['matched Parent'], 'depends_on': [], 'sources': ['n-aaaaaaaaaaaa'],
            'next_discriminator': 'Compare complete paired endpoints.', 'reason': 'Isolate contribution.'}


def stop_basis(category='core_mechanism_refuted', *nodes):
    return {'category': category, 'evidence_node_ids': list(nodes) or ['n-aaaaaaaaaaaa'],
            'reason': 'The residual did not move after the removal executed.',
            'scope': 'The route has one claim, that the residual carries the gain, and it failed.'}


class ResearchProcessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store = ResearchStore(Path(self.tmp.name), 'L01', {
            'stagnation_review_actions': 2, 'progress_review_interval_actions': 3})
        self.evidence = {'n-aaaaaaaaaaaa': {'source_hash': 'a', 'parent_id': 'n-parent',
            'mechanism_ids': ['m-one'], 'conditions': ['matched Parent'],
            'score': {'paired_complete': True, 'paired_mean_delta': -.01},
            'claims': {'direct_behavior': {'status': 'counterexample'},
                       'contribution': {'status': 'supported'}}}}

    def ticket(self, tid='t1', aid='a-one', gid='g-main', **extra):
        return {'ticket_id': tid, 'parent_node_id': 'n-parent', 'goal_id': gid, 'approach_id': aid,
            'kind': 'ablation', 'catalog_version': 'v-test', 'question': 'Does the residual help?',
            'mechanism_ids': ['m-one'], 'source_node_ids': ['n-aaaaaaaaaaaa'],
            'conditions': ['matched Parent'], 'rationale': 'An isolated contribution test.', **extra}

    def start(self):
        self.store.update({'goals': [goal()], 'approaches': [approach()]}, self.evidence, 'v-test')

    def test_a_goal_restated_through_objective_labels_keeps_its_frozen_text(self):
        named = goal()
        named['question'] = 'Does uncertainty help this Parent on deco_hop?'
        self.store.update({'goals': [named], 'approaches': [approach()]}, self.evidence, 'v-test')
        restated = copy.deepcopy(named)
        restated['question'] = 'Does uncertainty help this Parent on objective-B?'
        labels = {'zaleplon_mpo': 'objective-A', 'deco_hop': 'objective-B'}
        state = self.store.update({'goals': [restated]}, self.evidence, 'v-test', labels=labels)
        self.assertEqual(state['goals']['g-main']['question'], named['question'])
        self.assertEqual(state['goals']['g-main']['revision'], 1, 'a restatement is not a criteria revision')
        # A real change through the labels is still a revision that needs its reason.
        restated['question'] = 'Does uncertainty help this Parent on objective-A?'
        with self.assertRaisesRegex(ProtocolError, 'requires a reason'):
            self.store.update({'goals': [restated]}, self.evidence, 'v-test', labels=labels)

    def test_multiple_rounds_counterexample_alternative_and_resume(self):
        self.start(); self.store.admit([self.ticket()], oracle_per_ticket=300)
        self.store.absorb({'t1': {'status': 'completed', 'node_id': 'n-aaaaaaaaaaaa'}},
                          {'n-aaaaaaaaaaaa': {'oracle_usage': 270, 'mechanism_result': 'confirmed'}})
        state = self.store.update({'approaches': [approach('a-alt')],
            'transitions': [{'id': 'a-one', 'status': 'ended', 'reason': 'Intermediate prediction failed.',
                             'stop_basis': stop_basis()}],
            'progress': [{'kind': 'counterexample', 'source_nodes': ['n-aaaaaaaaaaaa'],
                          'finding': 'The intermediate benefit did not occur despite execution.'}],
            'review': {'decision': 'alternative', 'reason': 'Investigate calibration instead.'}}, self.evidence, 'v-test')
        self.assertEqual(state['goals']['g-main']['status'], 'open')
        self.assertEqual(state['approaches']['a-one']['investment']['oracle_spent'], 270)
        self.store.admit([self.ticket('t2', 'a-alt')], oracle_per_ticket=300)
        restored = ResearchStore(Path(self.tmp.name), 'L01').load()
        self.assertEqual(restored['account']['admitted_actions'], 2)
        self.assertEqual(restored['account']['oracle_spent'], 270)
        self.assertEqual(len(restored['progress']), 1)
        self.assertEqual(restored['experiments']['t2']['status'], 'admitted')

    def test_finished_goals_and_routes_never_block_new_ones(self):
        self.start()
        # Well past the former 16-goal and 64-approach caps, most of them finished.
        for index in range(80):
            gid, aid = f'g-extra-{index}', f'a-extra-{index}'
            self.store.update({'goals': [goal(gid)], 'approaches': [approach(aid, gid)],
                               'transitions': [{'id': aid, 'status': 'ended', 'reason': 'Recipe settled.',
                                                'stop_basis': stop_basis()}]},
                              self.evidence, 'v-test')
        state = self.store.update({'approaches': [{**approach('a-combined'),
                                                   'combines_approach_ids': ['a-extra-0', 'a-extra-79']}]},
                                  self.evidence, 'v-test')
        self.assertEqual((len(state['goals']), len(state['approaches'])), (81, 82))
        self.assertEqual(state['approaches']['a-combined']['status'], 'active')

    def test_a_ticket_cancelled_before_execution_is_not_a_completed_action(self):
        self.start(); self.store.admit([self.ticket(), self.ticket('t2', parallel_rationale='A second, independently started probe.')], oracle_per_ticket=300)
        state = self.store.absorb({'t1': {'status': 'cancelled', 'slot': None},
                                   't2': {'status': 'cancelled', 'slot': 0, 'execution_started': True}}, {})
        self.assertEqual(state['account']['completed_actions'], 1, 'only the started ticket tested anything')
        self.assertEqual(state['experiments']['t1']['oracle_spent'], 0)

    def test_ending_a_direction_needs_evidence_of_the_directions_scope(self):
        self.start()
        self.evidence['n-scoreonly'] = {'source_hash': 's', 'parent_id': 'n-parent', 'latest': {'mechanism_result': 'confirmed'},
            'score': {'paired_complete': True, 'paired_mean_delta': -.05},
            'claims': {'execution': {'status': 'supported'}, 'direct_behavior': {'status': 'supported'},
                       'score': {'status': 'counterexample'}}}
        self.evidence['n-crashed'] = {'source_hash': 'c', 'parent_id': 'n-parent', 'latest': {'mechanism_result': 'refuted'},
            'claims': {'execution': {'status': 'counterexample'}}}
        end = lambda target, basis=None: {'transitions': [{'id': target, 'status': 'ended', 'reason': 'One test failed.',
                                                          **({'stop_basis': basis} if basis else {})}]}
        for target in ('a-one', 'g-main'):
            with self.subTest(target=target), self.assertRaisesRegex(ProtocolError, 'needs a stop_basis'):
                self.store.update(end(target), self.evidence, 'v-test')
        unscoped = {k: v for k, v in stop_basis().items() if k != 'scope'}
        with self.assertRaisesRegex(ProtocolError, 'scope'):
            self.store.update(end('a-one', unscoped), self.evidence, 'v-test')
        # A score shortfall and a technical failure are other outcomes, not a refuted mechanism.
        for node in ('n-scoreonly', 'n-crashed'):
            with self.subTest(node=node), self.assertRaisesRegex(ProtocolError, 'mechanism ran and the evidence contradicts it'):
                self.store.update(end('a-one', stop_basis('core_mechanism_refuted', node)), self.evidence, 'v-test')
        # A goal is completed by answering it, and a route by its goal's answer.
        with self.assertRaisesRegex(ProtocolError, 'needs a stop_basis'):
            self.store.update(end('g-main', stop_basis('goal_completed')), self.evidence, 'v-test')
        with self.assertRaisesRegex(ProtocolError, 'not answered or achieved'):
            self.store.update(end('a-one', stop_basis('goal_completed')), self.evidence, 'v-test')
        # Waiting is not ending: suspending needs only a reason.
        state = self.store.update({'transitions': [{'id': 'a-one', 'status': 'suspended', 'reason': 'Awaits a prerequisite.'}]},
                                  self.evidence, 'v-test')
        self.assertEqual(state['approaches']['a-one']['status'], 'suspended')
        state = self.store.update(end('g-main', stop_basis('hard_constraint_unsatisfiable', 'n-scoreonly')), self.evidence, 'v-test')
        self.assertEqual((state['goals']['g-main']['status'], state['goals']['g-main']['stop_basis']['category']),
                         ('ended', 'hard_constraint_unsatisfiable'))

    def test_contingent_followups_are_recorded_and_authorize_nothing(self):
        followup = {'trigger': 'The removal executes but the residual still rises in late batches.',
                    'next_mechanism': 'Damp the residual through a schedule rather than removing it.',
                    'expected_observable': 'Late-batch residual variance falls below the Parent value.',
                    'stop_condition': 'Late-batch residual variance does not fall on any seed.'}
        state = self.store.update({'goals': [goal()], 'approaches': [{**approach(), 'contingent_followups': [followup]}]},
                                  self.evidence, 'v-test')
        self.assertEqual(state['approaches']['a-one']['contingent_followups'], [followup])
        self.assertEqual(state['experiments'], {}, 'a recorded follow-up schedules nothing')
        with self.assertRaises(ProtocolError):
            from src.protocol.policy_core import validate_payload
            validate_payload('research_updates', {'approaches': [{**approach(), 'contingent_followups': [{'trigger': 'too short'}]}]})

    def test_prerequisite_combination_and_no_parent_completion_cascade(self):
        self.start()
        pre = goal('g-measure'); pre['question'] = 'Is the residual measurable?'
        pre['criteria'][0]['evidence_layer'] = 'direct_behavior'
        main = goal(); main['depends_on'] = [{'id': 'g-measure', 'obstacle': 'Missing residual baseline.',
            'decision_effect': 'A resolved counterexample permits the alternative combined control.',
            'relation': 'requires', 'acceptance': {'criterion_id': 'c-answer', 'conclusions': ['counterexample']}}]
        self.evidence['n-bbbbbbbbbbbb'] = {**self.evidence['n-aaaaaaaaaaaa'], 'source_hash': 'b'}
        self.store.update({'goals': [pre, main], 'approaches': [approach('a-measure', 'g-measure')]}, self.evidence, 'v-test')
        combo = {'source_node_ids': list(self.evidence), 'compatibility': 'Same frozen generator interface.',
            'known_interactions': 'Calibration may modify uncertainty ranking; untested.',
            'predicted_behavior': 'Calibrated allocation with unchanged generation.',
            'validation': 'Evaluate one new node against its single code Parent; joint attribution only.'}
        with self.assertRaisesRegex(ProtocolError, 'prerequisite outcome'):
            self.store.admit([self.ticket(combination=combo)], oracle_per_ticket=300)
        assessment = {'criteria_revision': 1, 'criteria': [{'criterion_id': 'c-answer',
            'source_nodes': ['n-aaaaaaaaaaaa'], 'reason': 'Registered direct prediction has a counterexample.',
            'evidence_layer': 'direct_behavior', 'conclusion': 'counterexample'}]}
        self.store.update({'transitions': [{'id': 'g-measure', 'status': 'answered',
            'reason': 'Question answered within this composition.', 'assessment': assessment}]}, self.evidence, 'v-test')
        self.store.admit([self.ticket(combination=combo)], oracle_per_ticket=300)
        state = self.store.load()
        self.assertEqual(state['goals']['g-measure']['status'], 'answered')
        self.assertEqual(state['goals']['g-main']['status'], 'open')
        self.assertIn('combination', state['experiments']['t1']['ticket'])

    def test_cycles_irrelevant_prerequisites_and_unsourced_completion_rejected(self):
        self.start()
        g = goal(); g['depends_on'] = [{'id': 'g-main', 'obstacle': 'cycle', 'decision_effect': 'none',
            'acceptance': {'criterion_id':'c-answer','conclusions':['supported']}}]
        with self.assertRaisesRegex(ProtocolError, 'cycle'):
            self.store.update({'goals': [g]}, self.evidence, 'v-test')
        g['depends_on'] = [{'id': 'a-one'}]
        with self.assertRaisesRegex(ProtocolError, 'obstacle'):
            self.store.update({'goals': [g]}, self.evidence, 'v-test')
        with self.assertRaisesRegex(ProtocolError, 'direct evidence'):
            self.store.update({'transitions': [{'id': 'g-main', 'status': 'answered', 'reason': 'Subgoal passed.',
                'assessment': {'criteria_revision': 1, 'criteria': []}}]}, self.evidence, 'v-test')

    def test_revision_or_counterexample_cannot_achieve_performance(self):
        g = goal(kind='performance'); g['criteria'] = [{'criterion_id': 'c-score', 'kind': 'score',
            'description': 'Improve .02 against the specified Parent.', 'parent_id': 'n-parent', 'minimum_delta': .02}]
        self.store.update({'goals': [g]}, self.evidence, 'v-test')
        transition = {'id': 'g-main', 'status': 'achieved', 'reason': 'A counterexample was found.',
            'assessment': {'criteria_revision': 1, 'criteria': [{'criterion_id': 'c-score',
                'source_nodes': ['n-aaaaaaaaaaaa'], 'reason': 'Execution was confirmed.'}]}}
        with self.assertRaisesRegex(ProtocolError, 'matched scores'):
            self.store.update({'transitions': [transition]}, self.evidence, 'v-test')
        g['criteria'][0]['minimum_delta'] = -.02
        with self.assertRaisesRegex(ProtocolError, 'revising criteria'):
            self.store.update({'goals': [g], 'reason': 'Lower threshold.', 'transitions': [transition]}, self.evidence, 'v-test')
        self.assertEqual(self.store.load()['goals']['g-main']['revision'], 1)

    def test_scientific_completion_uses_registered_layer_and_current_interpretation(self):
        self.start()
        row = {'criterion_id': 'c-answer', 'source_nodes': ['n-aaaaaaaaaaaa'],
               'reason': 'Direct behavior was measured.', 'evidence_layer': 'direct_behavior',
               'conclusion': 'counterexample'}
        transition = {'id': 'g-main', 'status': 'answered', 'reason': 'Answer the registered question.',
                      'assessment': {'criteria_revision': 1, 'criteria': [row]}}
        with self.assertRaisesRegex(ProtocolError, 'registered criterion'):
            self.store.update({'transitions': [transition]}, self.evidence, 'v-test')
        row.update(evidence_layer='contribution', conclusion='supported')
        self.evidence['n-aaaaaaaaaaaa']['interpretation_stale'] = True
        with self.assertRaisesRegex(ProtocolError, 'stale interpretations'):
            self.store.update({'transitions': [transition]}, self.evidence, 'v-test')
        with self.assertRaisesRegex(ProtocolError, 'stale interpretations'):
            self.store.update({'progress': [{'kind': 'counterexample',
                'source_nodes': ['n-aaaaaaaaaaaa'], 'finding': 'Repeat the superseded interpretation.'}]},
                self.evidence, 'v-test')
        self.assertEqual(self.store.load()['goals']['g-main']['status'], 'open')

    def test_stagnation_budget_parallel_conflicts_and_ticket_immutability(self):
        self.start()
        with self.assertRaisesRegex(ProtocolError, 'parallel'):
            self.store.admit([self.ticket(), self.ticket('t2')], oracle_per_ticket=300)
        self.store.admit([self.ticket(), self.ticket('t2', parallel_rationale='Different pre-registered observable under the same component.')], oracle_per_ticket=300)
        with self.assertRaisesRegex(ProtocolError, 'immutable'):
            self.store.admit([self.ticket(question='A renamed question')], oracle_per_ticket=300)
        self.store.absorb({tid: {'status': 'failed'} for tid in ['t1', 't2']}, {})
        self.assertIn('no new supported learning or performance progress', self.store.review_due())
        self.assertEqual(self.store.load()['account']['oracle_spent'], 600)
        with self.assertRaisesRegex(ProtocolError, 'review required'):
            self.store.admit([self.ticket('t3')], oracle_per_ticket=300)
        self.store.update({'review': {'decision': 'validate', 'reason': 'Fix measurement before a new allocation variant.'}}, self.evidence, 'v-test')
        self.store.admit([self.ticket('t3')], oracle_per_ticket=300)
        self.assertEqual(self.store.load()['account']['admitted_actions'], 3)

    def test_progress_uses_evidence_revisions_without_recounting_old_source_combinations(self):
        self.start()
        other = 'n-bbbbbbbbbbbb'
        self.evidence[other] = {**copy.deepcopy(self.evidence['n-aaaaaaaaaaaa']), 'source_hash': 'b'}
        def report(refs, finding):
            return {'progress': [{'kind': 'counterexample', 'source_nodes': refs, 'finding': finding}]}
        self.store.update(report(list(self.evidence), 'Both registered intermediate predictions failed.'), self.evidence, 'v-test')
        self.store.update(report([other], 'The same second result with different wording.'), self.evidence, 'v-next')
        self.assertEqual(len(self.store.load()['progress']), 1)
        # A new Parent panel or audit interpretation can change the evidence
        # without modifying the child's historical node record.
        self.evidence[other]['evidence_revision'] = 'new-parent-panel'
        self.store.update(report([other], 'New paired evidence bounds the previous explanation.'), self.evidence, 'v-new')
        self.assertEqual(len(self.store.load()['progress']), 2)

    def test_interaction_only_evidence_cannot_complete_a_component_question(self):
        self.start()
        g = goal()
        g['criteria'][0]['mechanism_ids'] = ['m-one']
        self.store.update({'goals': [g], 'reason': 'Register the component identity.'}, self.evidence, 'v-test')
        self.evidence['n-aaaaaaaaaaaa']['contribution'] = {
            'conclusion': 'interaction', 'target_mechanism_ids': ['m-one', 'm-two']}
        with self.assertRaisesRegex(ProtocolError, 'joint|component'):
            self.store.update({'transitions': [{'id': 'g-main', 'status': 'answered', 'reason': 'The combination worked.',
                'assessment': {'criteria_revision': 1, 'criteria': [{'criterion_id': 'c-answer',
                    'source_nodes': ['n-aaaaaaaaaaaa'], 'reason': 'Joint evidence only.',
                    'evidence_layer': 'contribution', 'conclusion': 'supported'}]}}]}, self.evidence, 'v-test')

    def test_revisions_and_renaming_do_not_complete_or_reset_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ResearchStore(Path(tmp), 'L01', {'research_action_limit': 1})
            state = store.update({'goals': [goal()], 'approaches': [approach()]},
                                 {'n-aaaaaaaaaaaa': {}}, 'v-test')
            ticket = {'ticket_id': 't1', 'kind': 'ablation', 'goal_id': 'g-main',
                      'approach_id': 'a-one', 'catalog_version': 'v-test', 'seeds': [0],
                      'question': 'Does the residual contribute?', 'mechanism_ids': ['m-one'],
                      'source_node_ids': ['n-aaaaaaaaaaaa'], 'conditions': ['matched Parent'],
                      'rationale': 'A matched removal distinguishes contribution.'}
            store.admit([ticket], oracle_per_ticket=300)
            store.admit([ticket], oracle_per_ticket=300)
            self.assertEqual(store.load()['account']['admitted_actions'], 1)
            changed = goal(); changed['criteria'][0]['description'] = 'A weaker question.'
            store.update({'goals': [changed], 'reason': 'Narrow the question.',
                          'review': {'decision': 'suspend', 'reason': 'No remaining admission budget.'}},
                         {'n-aaaaaaaaaaaa': {}}, 'v-test')
            self.assertEqual(store.load()['goals']['g-main']['status'], 'open')
            self.assertEqual(store.load()['goals']['g-main']['revision'], 2)
            self.assertEqual(ResearchStore(Path(tmp), 'L01').load()['account']['admitted_actions'], 1)
            state = store.load()
            state['account'].update(admitted_actions=97, oracle_spent=432001)
            admitted = store.admit([{**ticket, 'ticket_id': 't2'}], oracle_per_ticket=300, state=state)
            self.assertEqual(admitted['account']['admitted_actions'], 98)
