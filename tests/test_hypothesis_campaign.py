"""Production file handoffs with synthetic evidence and disk-only restart."""
import unittest
from unittest import mock
from pathlib import Path

from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, agents, canonical_hash, hypotheses, read_json, write_json
from tests import fixtures, hypothesis_fixtures as science, test_campaign_end_to_end as harness
from tests.test_research_process import goal, approach


class HypothesisCampaignTest(unittest.TestCase):
    def setUp(self):
        self.h = harness.EndToEndCampaignTest()
        self.h.setUp(historical_contracts=False)
        self.addCleanup(self.h.doCleanups)
        self.ordinary = self.h.decide
        self.h.decide = self.decide
        self.low_parent = None
        self.evaluate = self.h.evaluate
        self.h.evaluate = self.synthetic_evaluation

    def synthetic_evaluation(self, slot, offset):
        reservation = read_json(self.h.paths.slot_file(slot, 'ticket.json'))
        ticket = reservation['ticket']
        low = not self.low_parent and ticket['stage'] == 'research_in_depth' and ticket['kind'] == 'improve'
        self.evaluate(slot, 0.02 if low else offset)
        if low:
            self.low_parent = read_json(self.h.paths.snapshot)['tickets'][ticket['ticket_id']]['node_id']

    def decide(self, role, context):
        if role == 'curate':
            report = science.synthesis(context)
            if context['hypotheses']['round_scope']:
                self.assertTrue(any(o['hypothesis_implications'] for o in context['new_observations']))
            return report
        if context.get('mode') == 'method_research':
            return science.account(context)
        payload = self.ordinary(role, context)
        if context.get('mode') == 'experiment_planning':
            tree = context['hypotheses']
            self.assertIsNotNone(tree['paths']['root']['summary'])
            self.assertEqual(tree['account_revision'], canonical_hash(tree['method_account']))
            anchor = context['current_anchor']
            updates = {'review': {'decision': 'continue', 'reason': 'Measure the feedback path.'}}
            if not context['research_state']['goals']:
                g, a = goal(), approach()
                g['sources'] = a['sources'] = [anchor]
                updates.update(goals=[g], approaches=[a])
            payload.update(method_account_revision=tree['account_revision'], research_updates=updates)
            for i, position in enumerate(payload['portfolio']):
                position.update(goal_id='g-main', approach_id='a-one', hypothesis_ids=tree['targets'],
                    question='Does ranking retain redirected samples?', rationale='The earlier switch survived.',
                    parent_capabilities='The Parent logs and retains the sampled neighborhoods.',
                    outcome_decisions='If ranking discards switches, condition ranking on sampler memory.',
                    source_node_ids=[anchor], conditions=['Synthetic matched profile'],
                    catalog_version=context['catalog']['version'], mechanism_ids=[f'm-fixture-{i}'])
            if self.low_parent:
                parent = self.low_parent
                node = context['evidence_view']['nodes'][parent]
                self.assertLess(node['aggregate_score']['macro_mean'],
                                context['evidence_view']['nodes'][anchor]['aggregate_score']['macro_mean'])
                position = payload['portfolio'][0]
                position.update(parent_node_id=parent, source_node_ids=[parent], continuation={
                    'result_node_ids': [parent], 'interpretation': 'The switch activated but late choices were redundant.',
                    'unresolved_obstacle': 'The ranker discards diverse proposals in tied neighborhoods.',
                    'change': 'Condition joint ranking on sampled neighborhoods and reject correlated batch members.',
                    'expected_observable': 'Pairwise proposal similarity decreases after reranking.',
                    'falsifier': 'Batch similarity stays unchanged despite tied posterior ranks.',
                    'testable_adjustment': True, 'hard_constraints_satisfied': True,
                    'constraint_basis': 'The existing ranker can reuse memory before returning the same batch size.',
                    'mechanism_change': fixtures.mechanism_change('obstacle_intervention', parent)})
                payload['cited_evidence_node_ids'].append(parent)
        return payload

    def test_discovery_debug_returns_redesign_to_draft(self):
        h = self.h
        plan = gp.plan_command(h.paths)
        source_summary = fixtures.summary
        for index, _ in enumerate(plan['tickets']):
            ticket = gp.next_command(h.paths, 0)['ticket']
            if index == 0:
                lid = ticket['lineage_id']
                with mock.patch.object(fixtures, 'summary', side_effect=lambda **fields:
                                       source_summary(**fields, status='buggy')):
                    self.evaluate(0, .2)
            else:
                self.evaluate(0, .4)
        h.settle(gp.close_round_command)
        plan = gp.plan_command(h.paths)
        for _ in plan['tickets']:
            ticket = gp.next_command(h.paths, 0)['ticket']
            if ticket['kind'] != 'recovery':
                self.evaluate(0, .4)
                continue
            failed = ticket['parent_node_id']
            brief = read_json(Path(gp.brief_command(h.paths, 0, 'debug')['brief']))
            self.assertEqual(brief['payload_kind'], 'recovery_repair')
            response = h.repo / 'redesign.json'
            write_json(response, {'obstacle': 'requires_scope_change',
                'explanation': 'The sampler requires an unavailable representation; a new realization must be planned.',
                'evidence_node_ids': [failed], 'requested_change': 'Use the draft role to design a different realization.',
                'blocked_fields': ['mechanism_targets']})
            gp.bind_intent_command(h.paths, ticket['ticket_id'], response)
        h.settle(gp.close_round_command)
        following = gp.plan_command(h.paths)
        replacement = next(t for t in following['tickets'] if t['lineage_id'] == lid)
        self.assertEqual(replacement['kind'], 'draft')
        self.assertIsNone(replacement['parent_node_id'])
        self.assertEqual(replacement['follow_up_of'], failed)
        self.assertEqual(replacement['hypothesis_ids'], ['h-' + lid])
        self.assertEqual(gp.hypotheses_command(h.paths, 'h-' + lid)['obstacles'][-1]['evidence_node_ids'], [failed])

    def test_labelled_hypothesis_history(self):
        h = self.h
        write_json(h.paths.root / 'catalog/settings.json', {'anonymize_objectives': True})
        name = fixtures.TASKS[0]
        ordinary = h.decide
        def decide(role, context):
            payload = ordinary(role, context)
            if role == 'curate':
                for row in payload['hypothesis_summaries']:
                    row['conclusion'] += ' Observed on ' + name + '.'
            return payload
        h.decide = decide
        h.run_rounds(1)
        gp.plan_command(h.paths)
        gp.next_command(h.paths, 0)
        brief = read_json(Path(gp.brief_command(h.paths, 0, 'improve')['brief']))
        tree = brief['context']['hypotheses']
        self.assertNotIn(name, str(tree))
        self.assertNotIn(name, Path(tree['history_path']).read_text())
        self.assertIn(name, read_json(h.paths.snapshot)['hypothesis_tree']['nodes']['root']['summaries'][0]['conclusion'])

    def test_interrupted_synthesis_is_committed_once(self):
        h = self.h
        plan = gp.plan_command(h.paths)
        for _ in plan['tickets']:
            gp.next_command(h.paths, 0)
            self.evaluate(0, .4)
        with self.assertRaises(agents.PendingAgentDecision) as pending:
            gp.close_round_command(h.paths)
        ctx = read_json(pending.exception.request_path)['context']
        report = science.synthesis(ctx)
        write_json(pending.exception.response_path, dict(report, strategy_proposal={}))
        with self.assertRaisesRegex(ProtocolError, 'unknown fields.*strategy_proposal'):
            gp.close_round_command(h.paths)
        incomplete = dict(report, hypothesis_summaries=report['hypothesis_summaries'][1:])
        write_json(pending.exception.response_path, incomplete)
        with self.assertRaisesRegex(ProtocolError, 'ancestor'):
            gp.close_round_command(h.paths)
        self.assertFalse(read_json(h.paths.snapshot)['hypothesis_tree']['nodes']['root']['summaries'])
        write_json(pending.exception.response_path, report)
        with mock.patch.object(gp, '_finish_round_close', side_effect=RuntimeError('interrupted after commit')):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                gp.close_round_command(h.paths)
        tree = read_json(h.paths.snapshot)['hypothesis_tree']
        self.assertEqual(len(tree['nodes']['root']['summaries']), 1)
        reopened = gp.Paths(h.repo, 'campaign')
        gp.plan_command(reopened)
        self.assertEqual(read_json(reopened.snapshot)['hypothesis_tree'], tree)

    def test_stage_boundaries_through_synthetic_confirmation(self):
        self.h.test_a_whole_campaign_reaches_a_locked_confirmation()

    def test_researcher_question_reaches_the_root_and_idea_brief(self):
        paths = gp.Paths(self.h.repo, 'custom-question')
        settings = self.h.repo / 'custom-settings.json'
        question = 'How should early feedback change the next batch of proposals?'
        write_json(settings, fixtures.settings(run_tag=paths.run_tag, research_question=question))
        gp.init_command(paths, settings)
        gp.plan_command(paths)
        gp.next_command(paths, 0)
        spec = gp.brief_command(paths, 0, 'idea')['task_spec']
        fields = ['/focus/global_objective/research_question', '/context/hypotheses/paths/root/question']
        args = gp.build_parser().parse_args(['task-input', '--run-tag', spec['run_tag'], '--ref', spec['ref'], *fields])
        self.assertEqual(args.run(paths, args), {field: question for field in fields})

    def test_idea_design_and_repair_identity(self):
        h = self.h
        gp.plan_command(h.paths)
        ticket = gp.next_command(h.paths, 0)['ticket']
        tid, lid = ticket['ticket_id'], ticket['lineage_id']
        from tests.test_shared_handoffs import PROPOSAL
        file = h.repo / 'proposal.json'
        write_json(file, PROPOSAL)
        with self.assertRaisesRegex(ProtocolError, 'Idea requires'):
            gp.bind_idea_command(h.paths, tid, file)
        authored = {**PROPOSAL, **science.idea(lid)}
        write_json(file, authored)
        result = gp.bind_idea_command(h.paths, tid, file)
        brief = read_json(Path(result['next_request']['brief']))
        self.assertEqual(brief['focus']['method_proposal'], authored)
        self.assertEqual(brief['context']['hypotheses']['paths']['h-' + lid]['claim'], authored['initial_hypothesis'])
        self.assertEqual(list(h.paths.ledger().nodes_dir.glob('*.json')), [])
        intent = {**fixtures.intent(), **science.design(['h-' + lid])}
        del intent['design_comparison']['numerical_basis']
        write_json(file, intent)
        gp.bind_intent_command(h.paths, tid, file)
        snapshot = read_json(h.paths.snapshot)
        self.assertIn(tid, snapshot['hypothesis_tree']['nodes']['h-' + lid]['experiments'])
        self.assertTrue(gp.bind_intent_command(h.paths, tid, file)['already_bound'])
        seal = h.paths.worktree(0) / 'runs/staging/candidate-seal.json'
        write_json(seal, {})
        revised = read_json(file)
        revised['design_comparison']['candidate_computation'] = 'A new downstream controller.'
        write_json(file, revised)
        with self.assertRaisesRegex(ProtocolError, 'after evaluation'):
            gp.bind_intent_command(h.paths, tid, file)
        # Exercise recording associations independently of the evaluator. Both
        # code IDs remain addressable through the original design after repair.
        original = snapshot['tickets'][tid]
        origin, repaired = 'n-' + 'a' * 12, 'n-' + 'b' * 12
        result = {'replicas': [{'seed': 0, 'artifact_ref': 'nodes/' + origin + '/seed-0'}]}
        hypotheses.record(snapshot, original, origin, result)
        repair = dict(original, ticket_id='repair', kind='recovery', parent_node_id=origin,
                      recovery_intent=original['research_intent'])
        hypotheses.bind_design(snapshot, repair, original['research_intent'], [origin])
        hypotheses.record(snapshot, repair, repaired, result)
        replica = dict(repair, kind='replication', ticket_id='more-seeds', parent_node_id=None, node_id=repaired)
        hypotheses.record(snapshot, replica, repaired, result)
        edges = snapshot['hypothesis_tree']['nodes']['h-' + lid]['experiments']
        self.assertEqual(list(edges), [tid])
        self.assertEqual(set(edges[tid]['attempts']), {tid, 'repair', 'more-seeds'})

    def test_discovery_and_depth_restart(self):
        h = self.h
        self.assertEqual(list(read_json(h.paths.snapshot)['hypothesis_tree']['nodes']), ['root'])
        lesson = 'Different proposal mechanisms can lose diversity in the same ranking step.'

        def first_round(role, context):
            report = self.decide(role, context)
            if role == 'curate':
                report['findings'] = [{'kind': 'lesson', 'content': lesson, 'status': 'open',
                    'conditions': ['Tied posterior scores'],
                    'source_node_ids': context['hypotheses']['round_scope']['root']}]
            return report

        with mock.patch.object(h, 'decide', first_round):
            h.run_rounds(1)
        h.run_rounds(12, until='awaiting_human_selection')
        tree = read_json(h.paths.snapshot)['hypothesis_tree']
        self.assertGreater(len(tree['nodes']['root']['summaries']), 1)
        # Every synthetic lineage tests its original claim across multiple designs.
        for lid, lineage in read_json(h.paths.snapshot)['lineages'].items():
            record = tree['nodes']['h-' + lid]
            self.assertEqual(len(record['revisions']), 1)
            self.assertEqual(record['revisions'][0]['claim'], lineage['method_proposal']['initial_hypothesis'])
            self.assertGreaterEqual(len(record['experiments']), 2)
        lineage = gp.dossiers_command(h.paths)['dossiers'][0]
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage,
                            'selection_rationale': 'Temporary synthetic test.'})
        gp.human_command(h.paths, action)
        with self.assertRaises(agents.PendingAgentDecision) as pa:
            gp.plan_command(h.paths)
        self.assertEqual(read_json(pa.exception.request_path)['context']['mode'], 'method_research')
        work = gp.advance_command(h.paths)['work']
        self.assertIn(('method_research', str(pa.exception.request_path)),
                      [(w.get('mode'), w.get('request_path')) for w in work])
        h.answer_requests()
        with self.assertRaises(agents.PendingAgentDecision) as pb:
            gp.plan_command(h.paths)
        first = read_json(h.paths.snapshot)['hypothesis_tree']
        self.assertEqual(len(first['handoffs']), 1)
        restarted = gp.Paths(h.repo, 'campaign')
        with self.assertRaises(agents.PendingAgentDecision) as retry:
            gp.plan_command(restarted)
        self.assertEqual(pb.exception.request_path, retry.exception.request_path)
        planning = read_json(pb.exception.request_path)['context']
        self.assertEqual(planning['mode'], 'experiment_planning')
        root_summary = tree['nodes']['root']['summaries'][-1]
        self.assertEqual(planning['hypotheses']['paths']['root']['summary']['next_test'], root_summary['next_test'])
        finding = next(f for f in planning['handoff'].values() if f['content'] == lesson)
        self.assertEqual(finding['conditions'], ['Tied posterior scores'])
        self.assertCountEqual(finding['source_node_ids'], tree['nodes']['root']['summaries'][0]['source_node_ids'])
        self.assertNotIn('strategy_proposal', planning['hypotheses'])
        self.assertNotIn('strategy_proposals', tree)
        stale = dict(self.decide('search_policy', planning), method_account_revision='0' * 64)
        write_json(pb.exception.response_path, stale)
        with self.assertRaisesRegex(ProtocolError, 'revision'):
            gp.plan_command(restarted)
        self.assertEqual(read_json(restarted.snapshot)['hypothesis_tree'], first)
        write_json(pb.exception.response_path, self.decide('search_policy', planning))
        h.run_rounds(3)
        tree = read_json(restarted.snapshot)['hypothesis_tree']
        self.assertEqual(len(tree['accounts'][lineage]), 1)
        self.assertGreaterEqual(len(tree['handoffs']), 3)
        self.assertEqual(len(tree['nodes']), len(first['nodes']))
        tickets = read_json(restarted.snapshot)['tickets'].values()
        continuation = next(t for t in tickets if t.get('continuation'))
        self.assertEqual(continuation['parent_node_id'], self.low_parent)
        original = next(tid for tid, link in tree['nodes']['h-' + lineage]['experiments'].items()
                        if any(a['node_id'] == self.low_parent for a in link['attempts'].values()))
        self.assertNotEqual(original, continuation['ticket_id'])
        self.assertEqual(len(continuation['research_intent']['hypothesis_ids']), 2)
        self.assertTrue(gp.close_round_command(restarted))
        self.assertEqual(read_json(restarted.snapshot)['hypothesis_tree'], tree)
