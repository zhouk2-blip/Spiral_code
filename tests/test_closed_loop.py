"""One managed campaign, driven only through advance, from first goal to locked confirmation."""
from __future__ import annotations

import json
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from scripts import graph_policy as gp
from scripts.policy_core import contexts, read_json, reviews, write_json
from scripts.policy_core.catalog import CatalogStore
from scripts.policy_core.research import ResearchStore
from tests import fixtures
from tests import test_research_campaign_integration as managed_fixture
from tests.test_advance_depth import DepthOperator, selector
from tests.test_advance_loop import events


class ClosedLoopTest(unittest.TestCase):
    def test_goal_binding_evaluation_knowledge_planning_window_and_confirmation(self):
        harness = managed_fixture.ManagedCampaignTest(); harness.setUp(); self.addCleanup(harness.doCleanups)
        h = harness.h
        reviews.initialize(h.paths.root)
        operator = DepthOperator(h, failing_slots={1})
        start = CatalogStore(h.paths.root).current()['version']

        # Discovery and Development, with one of two parallel slots failing in the first round.
        operator.drive_until(lambda r: r['round'] >= 1)
        operator.failing_slots = set()
        gate = operator.drive({'human'})
        self.assertEqual(gate['human']['gate'], 'lineage_selection')

        # A review frozen before Curate's two modes is still pending; it completes
        # under its own role once planning resumes.
        current = CatalogStore(h.paths.root).current()
        snapshot = gp.load_snapshot(h.paths)
        view = h.paths.ledger().view('campaign', snapshot)
        raw = {'role': 'catalog_review', 'round': snapshot['round'], 'review_reasons': ['periodic review'],
               'catalog_version': current['version'],
               'review_scope': {'all_node_ids': sorted(view['nodes']), 'purpose': 'Legacy review.',
                                **reviews.maintenance.scope(current, snapshot)}}
        write_json(h.paths.root / 'catalog/reviews/PENDING.json', {
            'context': contexts.compact_context('catalog_review', raw, h.paths.root, snapshot, view=view),
            'round': snapshot['round'], 'reasons': ['periodic review'], 'boundary': 'development:awaiting_human_selection'})

        lineage = Path(gate['human']['dossiers'][0]).stem
        action = h.repo / 'human.json'
        write_json(action, {'action': 'select_lineage', 'selected_lineage': lineage, 'selection_rationale': 'fixture'})
        gp.human_command(h.paths, action)

        # Depth: the profile baseline, then ordinary windowed rounds; a round
        # close is interrupted after it commits and is finished by the next call.
        operator.drive_until(lambda r: (gp.load_snapshot(h.paths).get('profile_epoch') or {}).get('baselined')
                             and r['window'] == 1)
        real, crashed = gp._finish_round_close, []
        def crash_once(paths, transaction, view):
            if not crashed:
                crashed.append(True)
                raise RuntimeError('interrupted after the close committed')
            return real(paths, transaction, view)
        with mock.patch.object(gp, '_finish_round_close', side_effect=crash_once):
            for _ in range(200):
                try:
                    result = operator.advance()
                except RuntimeError:
                    continue
                if crashed and any(step['step'] == 'resume_round_close' for step in result['performed']):
                    break
                for item in result['work']:
                    operator.do(item)
        self.assertTrue(crashed)

        # The Search Policy ends the window at a settled boundary; the Selector
        # keeps the Anchor; a late answer to the consumed request changes nothing.
        operator.early_end = True
        pending = operator.drive_until(selector, limit=1000)
        snapshot = gp.load_snapshot(h.paths)
        anchor = snapshot['lineages'][lineage]['anchor']
        round_at_selection = snapshot['round']
        request = selector(pending)
        write_json(Path(request['response_path']), fixtures.window_decision(anchor, action='keep_anchor'))
        operator.drive_until(lambda r: any(step['step'] == 'reselect_anchor' for step in r['performed']))
        # Whatever the protocol applied (the choice, or the fallback when the
        # choice lacks a required trade-off), a late answer cannot change it.
        anchor = gp.load_snapshot(h.paths)['lineages'][lineage]['anchor']
        write_json(Path(request['response_path']), fixtures.window_decision(
            anchor, action='select_anchor', selected_anchor='n-000000000000'))
        operator.advance()
        snapshot = gp.load_snapshot(h.paths)
        window = snapshot['lineages'][lineage]['exploration_window']
        self.assertEqual((snapshot['round'], window['window_id'], snapshot['lineages'][lineage]['anchor']),
                         (round_at_selection, 2, anchor))

        # A human stops the stage and nominates; advance confirms on the hidden seeds.
        operator.early_end = False
        write_json(action, {'action': 'stop_research_in_depth'}); gp.human_command(h.paths, action)
        self.assertEqual(operator.drive({'human'})['human']['gate'], 'final_nomination')
        write_json(action, {'action': 'nominate_final_node', 'nominated_node': anchor}); gp.human_command(h.paths, action)
        # The first confirmation run fails on every hidden seed: the round still
        # closes and the next plan reruns it.
        operator.failing_slots = {0, 1}
        failed = operator.drive_until(lambda r: any(step['step'] == 'close_round' for step in r['performed']), limit=300)
        self.assertEqual(failed['campaign_status'], 'confirmation_pending')
        operator.failing_slots = set()
        done = operator.drive({'complete'}, limit=300)
        confirmations = [t for t in events(h.paths, 'round_planned')]
        self.assertGreaterEqual(len(confirmations), 2)
        report = read_json(Path(done['confirmation']))
        self.assertEqual(report['node_id'], anchor)
        hidden = gp.load_snapshot(h.paths)['settings']['confirmation_seeds']
        self.assertEqual(sorted(int(seed) for seed in report['seed_results']), hidden)
        self.assertTrue(gp.load_snapshot(h.paths)['locked'])

        # The loop closed: goals were planned and carried, knowledge accumulated,
        # every ticket and round settled exactly once.
        state = ResearchStore(h.paths.root, lineage).load()
        self.assertIn('g-main', state['goals'])
        depth_tickets = [json.loads(line)['detail']['ticket_id'] for line in h.paths.events.read_text().splitlines()
                         if json.loads(line).get('event') == 'ticket_recorded']
        self.assertEqual(set(Counter(depth_tickets).values()), {1}, 'no ticket recorded twice')
        self.assertEqual(set(Counter(e['detail']['round'] for e in events(h.paths, 'round_planned')).values()), {1})
        self.assertTrue(any(e['detail']['execution_status'] != 'ok' for e in events(h.paths, 'ticket_recorded')),
                        'failed runs were settled as results')
        release = CatalogStore(h.paths.root).current()
        self.assertNotEqual(release['version'], start)
        self.assertTrue(release['handoffs'], 'Curate findings reached the catalog')
        completed = [read_json(path) for path in (h.paths.root / 'catalog/reviews/completed').glob('*.json')]
        self.assertIn(['periodic review'], [record['context'].get('review_reasons') for record in completed],
                      'the legacy review completed under its original role')
        self.assertTrue(all(record['context'].get('role') in {'catalog_review', 'curate'} for record in completed))
        recorded = [read_json(path) for path in (h.paths.root / 'nodes').glob('*.json')]
        self.assertTrue(any((node.get('activation_evidence') or {}).get('evidence_interpretation') for node in recorded),
                        'Analyze interpretations are the node records')


if __name__ == '__main__':
    unittest.main()
