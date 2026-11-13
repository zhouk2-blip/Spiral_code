"""advance drives Research in Depth: rounds, window selection, human gates and confirmation."""
from __future__ import annotations

import fcntl
import json
import unittest
from pathlib import Path
from unittest import mock

from src.protocol import graph_policy as gp
from src.protocol.policy_core import campaign, exploration, heldout, read_json, write_json
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests.test_advance_loop import Operator


def selector(result):
    return next((item for item in result['work'] if item.get('mode') == 'anchor_selection'), None)


class DepthOperator(Operator):
    """Ends each window early after its first batch when ``early_end`` is set."""

    early_end = False

    def answer(self, item):
        request = read_json(Path(item['request_path']))
        context = request['context']
        if item['step'] != 'ticket' and item['role'] == 'search_policy' and self.early_end \
                and context.get('mode') != 'anchor_selection' and context['exploration_window'].get('used'):
            anchor = context['current_anchor']
            policy = fixtures.Campaign.depth_policy(None, anchor, portfolio=[])
            policy['window_end'] = {
                'reason': 'evidence_sufficient', 'evidence_node_ids': [anchor],
                'candidate_comparisons': [{'node_id': anchor, 'comparison': 'Complete paired evidence, not one seed.'}],
                'evidence_sufficiency': 'The window answered its registered question on the full seed panel.',
                'deferred_questions': 'Larger changes belong in a separately planned window.',
                'remaining_uncertainty': 'Three seeds leave residual sampling uncertainty.'}
            write_json(Path(item['response_path']), policy)
            return
        super().answer(item)


class HeldoutOperator(DepthOperator):
    """Runs each held-out seed by writing its summary; one seed fails."""

    def __init__(self, harness):
        super().__init__(harness)
        self.heldout_runs: list[tuple] = []

    def slot_heldout(self, item):
        snapshot = gp.load_snapshot(self.paths)
        self.heldout_runs.append((snapshot['campaign_status'], snapshot['round'], item['node_id'], item['seed']))
        failed = item['seed'] == 3
        write_json(heldout.root(self.paths.repo, self.paths.run_tag) / item['node_id'] / f"seed-{item['seed']}"
                   / 'summary.json', {'status': 'failed' if failed else 'ok', 'tasks': [
                       {'task': task, 'status': 'failed' if failed and index else 'ok',
                        'final_top1': None if failed and index else 0.7123456 + item['seed'] / 1000}
                       for index, task in enumerate(heldout.tasks(self.paths.repo))]})


def heldout_work(result):
    return [item for item in result['work'] if item.get('step') == 'heldout']


class AdvanceDepthTest(unittest.TestCase):
    def depth(self, operator_type=Operator, *, heldout_suite=False):
        harness = campaign_fixture.EndToEndCampaignTest(); harness.setUp(); self.addCleanup(harness.doCleanups)
        if heldout_suite:
            write_json(harness.repo / heldout.CONFIG, {'tasks': [{'slug': 'heldout_a'}, {'slug': 'heldout_b'}]})
        operator = operator_type(harness)
        gate = operator.drive({'human'})
        action = harness.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': Path(gate['human']['dossiers'][0]).stem,
                            'selection_rationale': 'fixture choice'})
        gp.human_command(harness.paths, action)
        return harness, operator

    def lineage(self, h):
        snapshot = gp.load_snapshot(h.paths)
        return snapshot, snapshot['lineages'][snapshot['research_direction']['selected_lineage']]

    def human(self, h, **action):
        path = h.repo / 'human.json'
        write_json(path, action)
        return gp.human_command(h.paths, path)

    # -- 1. ordinary closes, capacity and early end each move round/window/stage correctly --

    def test_ordinary_closes_keep_the_window_and_capacity_hands_it_to_the_selector(self):
        h, operator = self.depth()
        pending = operator.drive_until(selector, limit=3000)
        snapshot, lineage = self.lineage(h)
        window = lineage['exploration_window']
        self.assertEqual((window['window_id'], window['status'], window['end_decision']['reason']),
                         (1, 'awaiting_selection', 'capacity_exhausted'))
        self.assertEqual(exploration.used(window), exploration.WINDOW_LIMIT)
        depth_rounds = range(window['opened_round'] + 1, snapshot['round'] + 1)
        self.assertGreaterEqual(len(depth_rounds), 10, 'twenty positions took ordinary batches')
        self.assertFalse([entry for entry in lineage['anchor_history'] if entry.get('boundary_reselection')],
                         'no ordinary close changed the Anchor')
        self.assertTrue(all(r['window'] == 1 for r in operator.history if r['stage'] == 'research_in_depth'
                            and r['window'] is not None), 'ordinary closes never reset the window')

        # A missing selector answer is waited for; nothing is charged or reselected meanwhile.
        request = selector(pending)
        again = operator.advance()
        self.assertEqual((selector(again)['id'], again['performed']), (request['id'], []))
        self.assertEqual(exploration.used(self.lineage(h)[1]['exploration_window']), exploration.WINDOW_LIMIT)

        # Reselection is interrupted before it commits, then applied exactly once.
        write_json(Path(request['response_path']), fixtures.window_decision(lineage['anchor'], action='keep_anchor'))
        frozen = gp._window_selection_path(h.paths, snapshot)
        before = frozen.read_bytes()
        real = gp.commit
        def crash(paths, snap, event, detail):
            if event == 'anchor_reselected':
                raise RuntimeError('interrupted before the selection committed')
            return real(paths, snap, event, detail)
        with mock.patch.object(gp, 'commit', side_effect=crash):
            with self.assertRaises(RuntimeError):
                operator.advance()
        self.assertEqual(frozen.read_bytes(), before)
        result = operator.advance()
        self.assertEqual([s['step'] for s in result['performed']], ['reselect_anchor'])
        self.assertEqual([i['role'] for i in result['work']], ['search_policy'], 'the next window is planned')
        snapshot, lineage = self.lineage(h)
        self.assertEqual((snapshot['round'], lineage['exploration_window']['window_id']),
                         (window['opened_round'] + len(depth_rounds), 2), 'selection opens a window, not a round')
        self.assertEqual(len([e for e in lineage['anchor_history'] if e.get('boundary_reselection')]), 1)
        self.assertTrue(gp.reselect_anchor_command(h.paths)['already_applied'])

        # A late answer to the consumed request changes nothing.
        write_json(Path(request['response_path']), fixtures.window_decision(
            lineage['anchor'], action='select_anchor', selected_anchor='n-000000000000'))
        operator.advance()
        snapshot, after = self.lineage(h)
        self.assertEqual((after['anchor'], after['exploration_window']['window_id']), (lineage['anchor'], 2))

    def test_early_end_and_every_selector_outcome(self):
        h, operator = self.depth(DepthOperator)
        operator.early_end = True
        outcomes = []
        for decide in ('abstain', 'invalid', 'select'):
            pending = operator.drive_until(selector, limit=1000)
            snapshot, lineage = self.lineage(h)
            window = lineage['exploration_window']
            self.assertEqual((window['status'], window['end_decision']['reason']), ('awaiting_selection', 'evidence_sufficient'))
            request, context = selector(pending), read_json(Path(selector(pending)['request_path']))['context']
            candidates = context['eligible_shortlist']['candidates']
            anchor = lineage['anchor']
            if decide == 'abstain':
                answer = fixtures.window_decision(anchor)
            elif decide == 'invalid':
                answer = fixtures.window_decision(anchor, action='select_anchor', selected_anchor='n-000000000000')
            else:
                # The highest-scoring candidate needs no score trade-off to be a legal choice.
                nodes = h.paths.ledger().view('campaign', snapshot)['nodes']
                best = max((c for c in candidates if c != anchor),
                           key=lambda c: nodes[c]['aggregate_score']['macro_mean'])
                answer = fixtures.window_decision(best, action='select_anchor', selected_anchor=best)
            write_json(Path(request['response_path']), answer)
            round_before = snapshot['round']
            operator.drive_until(lambda r: any(s['step'] == 'reselect_anchor' for s in r['performed']))
            snapshot, lineage = self.lineage(h)
            entry = lineage['anchor_history'][-1]
            outcomes.append((decide, entry['resolution_source'], entry['anchor'] == anchor))
            self.assertEqual((snapshot['round'], lineage['exploration_window']['window_id']),
                             (round_before, window['window_id'] + 1))
        rejected = [json.loads(line) for line in h.paths.events.read_text().splitlines()
                    if json.loads(line).get('event') == 'anchor_decision_rejected']
        self.assertEqual(len(rejected), 1, 'only the invalid choice is recorded as rejected')
        sources = {decide: source for decide, source, _ in outcomes}
        self.assertNotEqual(sources['select'], sources['abstain'])
        self.assertEqual(sources['abstain'], sources['invalid'], 'abstention and an invalid choice share the fallback')
        self.assertFalse(outcomes[-1][2], 'a legal selection changes the Anchor')

    def test_a_fresh_window_can_change_the_oracle_batch_through_a_new_baselined_epoch(self):
        h, operator = self.depth(DepthOperator)
        operator.early_end = True
        chosen = {}
        real_answer = operator.answer

        def answer(item):
            request = read_json(Path(item['request_path']))
            context = request['context']
            if (item['step'] != 'ticket' and item['role'] == 'search_policy' and context.get('open_profile_epoch')
                    and (gp.load_snapshot(h.paths).get('profile_epoch') or {}).get('baselined')
                    and context['exploration_window'].get('window_id', 1) > 1 and not chosen):
                policy = h.decide('search_policy', context)
                policy['oracle_suggestion_batch_size'] = 5
                chosen['window'] = context['exploration_window'].get('window_id')
                write_json(Path(item['response_path']), policy)
                return
            real_answer(item)
        operator.answer = answer
        operator.drive_until(lambda r: (gp.load_snapshot(h.paths).get('profile_epoch') or {}).get('epoch') == 2,
                             limit=3000)
        snapshot, lineage = self.lineage(h)
        self.assertEqual((snapshot['profile_epoch']['suggestion_batch_size'], snapshot['profile_epoch']['baselined']),
                         (5, False))
        planned = [t for t in snapshot['tickets'].values() if t['round'] == snapshot['active_plan']['round']]
        self.assertEqual([t['kind'] for t in planned], ['baseline'], 'the new epoch first re-baselines the Anchor')
        operator.drive_until(lambda r: gp.load_snapshot(h.paths)['profile_epoch'].get('baselined'), limit=500)
        snapshot, lineage = self.lineage(h)
        window = lineage['exploration_window']
        self.assertEqual(lineage['anchor'], snapshot['profile_epoch']['baseline_node'])
        self.assertEqual((window['anchor'], window['profile_epoch'], window['window_id']),
                         (lineage['anchor'], 2, chosen['window']), 'the fresh window continues from the new baseline')

    # -- held-out suite: every new Anchor is measured with all slots before the next plan -----

    def test_each_new_anchor_is_measured_on_the_heldout_suite_before_the_next_round(self):
        h, operator = self.depth(HeldoutOperator, heldout_suite=True)
        self.assertEqual(operator.heldout_runs, [], 'Discovery never runs the held-out suite')
        first = operator.drive_until(heldout_work, limit=1500)
        snapshot, lineage = self.lineage(h)
        anchor, slots = lineage['anchor'], snapshot['settings']['execution_slot_count']
        self.assertTrue(campaign.round_closed(snapshot))
        self.assertTrue(snapshot['profile_epoch']['baselined'])
        self.assertTrue((h.paths.run / 'nodes' / anchor / 'optimize.py').is_file())
        self.assertEqual([item['id'] for item in heldout_work(first)],
                         [f'heldout:{anchor}:seed-{seed}' for seed in range(slots)], 'one seed per slot')
        self.assertEqual(first['work'], heldout_work(first), 'nothing else runs beside it')
        self.assertIn(f'heldout_eval.sh {h.paths.run_tag} {anchor} 0', first['work'][0]['commands'][0])

        # A seed whose run holds its lock is waited for, and its slot is not given away twice.
        node_root = heldout.root(h.repo, h.paths.run_tag) / anchor
        node_root.mkdir(parents=True, exist_ok=True)
        with (node_root / 'seed-0.lock').open('w') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            held = operator.advance()
        self.assertEqual([item['id'] for item in held['waiting']], [f'heldout:{anchor}:seed-0'])
        self.assertEqual([(item['seed'], item['slot']) for item in heldout_work(held)],
                         [(seed, seed) for seed in range(1, slots)], 'the running seed keeps its slot')
        self.assertEqual(held['performed'], [])
        self.assertEqual(gp.load_snapshot(h.paths)['round'], snapshot['round'], 'no round is planned meanwhile')

        # All eight seeds run before planning; the failed seed is a result and is not run again.
        planned = operator.drive_until(lambda r: not heldout_work(r), limit=50)
        record = heldout.record(node_root, heldout.tasks(h.repo))
        self.assertEqual((sorted(record['seeds']), record['failed_seeds'], record['complete']),
                         (list(heldout.SEEDS), [3], True))
        self.assertEqual((record['tasks']['heldout_a']['n'], record['tasks']['heldout_b']['n'], record['overall']['n']),
                         (8, 7, 7), 'a failed run keeps the tasks it finished')
        self.assertEqual(sorted(seed for *_, node, seed in operator.heldout_runs if node == anchor),
                         list(heldout.SEEDS))
        self.assertEqual([(item['kind'], item.get('role')) for item in planned['work']],
                         [('agent', 'search_policy')], 'then the next round is planned')
        self.assertEqual({status for status, *_ in operator.heldout_runs}, {'research_in_depth'})

        # The next Anchor is measured in turn, each seed once, and no agent ever sees the results.
        operator.early_end = True
        operator.drive_until(lambda r: len({node for *_, node, seed in operator.heldout_runs}) == 2
                             and not heldout_work(r), limit=1500)
        second = self.lineage(h)[1]['anchor']
        self.assertNotEqual(second, anchor)
        self.assertEqual(sorted((node, seed) for *_, node, seed in operator.heldout_runs),
                         sorted((node, seed) for node in (anchor, second) for seed in heldout.SEEDS))
        for path in list((h.paths.root / 'requests').glob('*.json')) + list(h.paths.run.rglob('*context*.json')):
            text = path.read_text()
            self.assertNotIn('0.7123', text, path)
            self.assertNotIn('heldout', text, path)

    def test_without_a_heldout_suite_the_next_round_is_planned_directly(self):
        h, operator = self.depth(HeldoutOperator)
        def depth_rounds(_):
            snapshot, lineage = self.lineage(h)
            window = lineage.get('exploration_window') or {}
            return ((snapshot.get('profile_epoch') or {}).get('baselined')
                    and snapshot['round'] > window.get('opened_round', snapshot['round']) + 2)
        operator.drive_until(depth_rounds, limit=1500)
        self.assertEqual(operator.heldout_runs, [])
        self.assertFalse(heldout.root(h.repo, h.paths.run_tag).exists())

    # -- 2/3. an empty pool, human gates, confirmation and the finished campaign ----------

    def test_empty_pool_waits_for_a_human_then_confirmation_completes_the_campaign(self):
        h, operator = self.depth(DepthOperator)
        operator.early_end = True
        real = campaign.build_shortlist
        with mock.patch.object(gp.campaign, 'build_shortlist',
                               side_effect=lambda *a, **k: {**real(*a, **k), 'candidates': []}):
            gate = operator.drive({'human'}, limit=1000)
        self.assertEqual((gate['human']['gate'], gate['human']['actions']),
                         ('empty_candidate_pool', ['select_anchor', 'stop_research_in_depth']))
        snapshot, lineage = self.lineage(h)
        before = h.paths.snapshot.read_bytes()
        self.assertEqual(operator.advance()['human']['gate'], 'empty_candidate_pool')
        self.assertEqual(h.paths.snapshot.read_bytes(), before, 'advance never decides for the human')

        self.human(h, action='stop_research_in_depth')
        selection = operator.advance()
        self.assertEqual((selection['status'], selection['human']['gate'], selection['human']['actions']),
                         ('human', 'finetune_selection', ['select_finetune_node']))
        self.assertEqual(selection['human']['formal_anchor'], lineage['anchor'])
        self.human(h, action='select_finetune_node', selected_node=lineage['anchor'],
                   selection_rationale='fixture choice')
        # advance drives Finetune like any stage: the Blueprint, then each Layer's wave and its Anchor selection.
        nomination = operator.drive({'human'}, limit=2000)
        self.assertEqual((nomination['stage'], nomination['human']['gate']), ('finetune', 'final_nomination'))
        self.assertEqual(nomination['human']['finetune_base_node'], lineage['anchor'])
        self.assertTrue(any(i.get('role') == 'blueprint' for r in operator.history for i in r['work']))
        self.human(h, action='nominate_final_node', nominated_node=lineage['anchor'])
        done = operator.drive({'complete'}, limit=200)
        snapshot = gp.load_snapshot(h.paths)
        self.assertTrue(snapshot['locked'])
        report = read_json(Path(done['confirmation']))
        self.assertEqual(report['node_id'], lineage['anchor'])
        hidden = snapshot['settings']['confirmation_seeds']
        self.assertEqual(sorted(int(seed) for seed in report['seed_results']), hidden)
        confirmation = [t for t in snapshot['tickets'].values() if set(t['seeds']) & set(hidden)]
        self.assertTrue(confirmation)
        for ticket in confirmation:
            self.assertFalse(list((h.paths.root / 'requests').glob(f"{ticket['ticket_id']}-*")),
                             'no research agent saw a hidden confirmation run')
        before = h.paths.snapshot.read_bytes()
        again = operator.advance()
        self.assertEqual((again['status'], again['performed']), ('complete', []))
        self.assertEqual(h.paths.snapshot.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
