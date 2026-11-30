"""Contract checks at the authoring boundary, including old immutable record readers."""
import json
from pathlib import Path
import re
import tempfile
import unittest

from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, agent_outputs, agents, campaign, hypotheses
from src.protocol.policy_core import output_example, read_json, validate_payload, write_json
from tests import fixtures
from tests.test_documents import AGENT_DIR, filled


def example(role):
    """Instantiate the same example the role receives in its prompt."""
    output = (AGENT_DIR / (role + '.md')).read_text(encoding='utf-8').split('# Output — STRICT')[1]
    return filled(json.loads(re.search(r'```json\n(.*?)```', output, re.S).group(1)))


class AuthoringContractTest(unittest.TestCase):
    def test_designs_preserve_the_authored_comparison_once(self):
        for role in ('draft', 'improve'):
            answer = example(role)
            design = answer.get('design') or answer['change']
            stable = agents.validate(role, answer, {})
            self.assertEqual(stable['approach']['method_basis'], design['baseline']['summary'])
            self.assertEqual(stable['design_comparison']['source_computation'], design['baseline']['loop'])
            self.assertEqual(stable['design_comparison']['alternative_design'], design['choice']['alternative'])
            self.assertEqual(stable['design_comparison']['decision_rationale'], design['choice']['reason'])
            self.assertEqual(stable['activation_observables'], answer['test']['observables'])
            self.assertEqual(agents.validate(role, stable, {}), stable)
        self.assertEqual(stable['design_comparison']['numerical_basis'], answer['evidence']['measurements'])
        answer['change']['unregistered_field'] = 'extra'
        with self.assertRaisesRegex(ProtocolError, 'unregistered_field'):
            agents.validate('improve', answer, {})

    def test_repair_and_analysis_keep_their_scientific_evidence(self):
        repair = example('debug')
        bound = agent_outputs.bind('debug', 'recovery_repair', repair)
        validate_payload('recovery_repair', bound)
        self.assertTrue(bound['preserves_mechanism'])
        self.assertEqual(bound['mechanism_preserved'], repair['scope']['why'])
        analyze = example('analyze')
        bound = agents.validate('analyze', analyze, {'node_id': analyze['verdict']['node_id']})
        self.assertEqual(bound['finding_summary']['headline'], analyze['verdict']['headline'])
        self.assertEqual(bound['observable_measurements'], analyze['evidence']['observables'])
        self.assertEqual(bound['hypothesis_implications'], analyze['interpretation']['hypotheses'])

    def test_each_search_mode_dispatches_only_its_schema_and_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = agents.FileAdapter(Path(tmp))
            for mode, kind in [('method_research', 'method_research'), ('experiment_planning', 'portfolio_output'),
                               ('anchor_selection', 'anchor_output')]:
                context = {'mode': mode}
                with self.assertRaises(agents.PendingAgentDecision) as waiting:
                    adapter('search_policy', context)
                request = read_json(waiting.exception.request_path)
                self.assertEqual(request['output_schema'], kind)
                self.assertEqual(request['output_example'], output_example(kind))
                answer = filled(request['output_example'])
                payload = agent_outputs.bind('search_policy', request['payload_kind'], answer)
                validate_payload(request['payload_kind'], payload)
                if mode == 'experiment_planning':
                    self.assertEqual(payload['portfolio'][0]['parent_node_id'], answer['portfolio'][0]['parent'])
                if mode == 'anchor_selection':
                    self.assertEqual(payload['selection_evidence'], answer['evidence']['selection_evidence'])

    def test_method_account_reuse_depends_on_the_current_campaign_revision(self):
        revision = 'a' * 64
        state = {'account_revision': revision}
        self.assertEqual(output_example('method_research', {'hypotheses': state})['reuse_revision'], revision)
        state['review_due'] = 'New evidence challenges the ranking assumption.'
        self.assertIn('account', output_example('method_research', {'hypotheses': state}))

    def test_analyze_allows_an_empty_target_set_and_still_checks_registered_hypotheses(self):
        value = example('analyze')
        value['interpretation']['hypotheses'] = []
        result = agents.validate('analyze', value, {'hypothesis_targets': []})
        self.assertNotIn('hypothesis_implications', result)
        with self.assertRaisesRegex(ProtocolError, 'registered hypothesis'):
            agents.validate('analyze', value, {'hypothesis_targets': ['h-registered']})

    def test_blueprint_derives_neighbours_and_rejects_invalid_schedules(self):
        value = example('blueprint')
        layer = value['layers'][0]
        layer.update(id='proposal', kind='architecture')
        value.update(layers=[layer, {**layer, 'id': 'ranking', 'kind': 'component'}],
                     edges=[['proposal', 'ranking']], schedule=[{'layer': 'proposal', 'waves': 1}, {'layer': 'ranking', 'waves': 1}])

        def bind(plan):
            record = agents.validate('blueprint', plan, {})
            return campaign.validate_blueprint(record, fixtures.settings())
        plan = bind(value)
        self.assertEqual(plan['workflow_layers'][0]['downstream_consumers'], ['ranking'])
        self.assertEqual(plan['workflow_layers'][1]['upstream_dependencies'], ['proposal'])
        self.assertEqual(plan['planned_waves_by_layer'], {'proposal': 1, 'ranking': 1})
        for changes in ({'edges': [['proposal', 'ranking'], ['ranking', 'proposal']]}, {'edges': [['proposal', 'unknown']]},
                        {'schedule': [value['schedule'][0]] * 2},
                        {'schedule': [{'layer': 'proposal', 'waves': 10000}, value['schedule'][1]]}):
            with self.assertRaises(ProtocolError):
                bind({**value, **changes})

    def test_same_hypothesis_id_is_local_across_restart_and_evidence_queries(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            runs = []
            for tag in ('alpha', 'beta'):
                paths = gp.Paths(repo, tag)
                settings = repo / (tag + '.json')
                write_json(settings, fixtures.settings(run_tag=tag, research_question=f'What does {tag} test?'))
                gp.init_command(paths, settings)
                runs.append(paths)
            for slot, paths in enumerate(runs):
                gp.plan_command(paths)
                ticket = gp.next_command(paths, slot)['ticket']
                answer = example('idea')
                answer['initial_hypothesis'].update(id='h-shared', question=f'Question from {paths.run_tag}?')
                response = repo / (paths.run_tag + '-idea.json')
                write_json(response, answer)
                gp.bind_idea_command(paths, ticket['ticket_id'], response)
                proposal = gp.load_snapshot(paths)['lineages'][ticket['lineage_id']]['method_proposal']
                self.assertEqual(proposal['references'][0]['citation'], answer['sources'][0]['citation'])
                self.assertIn(answer['sources'][0]['evidence'], proposal['source_evidence'])
            paths = runs[0]
            snapshot = gp.load_snapshot(paths)
            task = next(t for t in snapshot['tickets'].values() if 'hypothesis_ids' in t)
            node = 'n-000000000001'
            hypotheses.record(snapshot, task, node, {'replicas': [{'seed': 0}]})
            gp.commit(paths, snapshot, 'test_evidence', {})
            for paths in runs:
                fresh = gp.Paths(repo, paths.run_tag)
                self.assertEqual(gp.hypotheses_command(fresh, 'root')['question'], f'What does {paths.run_tag} test?')
                card = gp.hypotheses_command(fresh, 'h-shared')
                self.assertEqual(card['question'], f'Question from {paths.run_tag}?')
                self.assertEqual(node in json.dumps(card['experiments']), paths.run_tag == 'alpha')
