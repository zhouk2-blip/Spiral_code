"""Bounded break-in reservations for an externally introduced method, inside the window's twenty."""
import copy
import unittest

from src.protocol.policy_core import ProtocolError, campaign, exploration
from tests import test_exploration_windows as window_fixture
from tests import test_research_process as research_fixture

ROUTE, URL = 'a-external', 'https://example.org/pretrained-decoder'


def introduction(reserved=2, url=URL):
    return {'source_urls': [url], 'basis': 'A published pretrained decoder addresses invalid proposals.',
            'adaptation_issues': ['Tokenizer differs from the Parent representation.'],
            'current_capability': 'The decoder loads and reconstructs public molecules offline.',
            'discriminating_questions': ['Does decoder validity, not sampling, limit proposals?'],
            'observables': ['decoded validity rate'], 'stop_conditions': ['Validity stays below the Parent.'],
            'reserved_followups': reserved, 'reservation_reason': 'Two adaptation steps cover tokenizer and sampling temperature.'}


class ReservationTest(unittest.TestCase):
    def setUp(self):
        self.w = window_fixture.ExplorationWindowTest(); self.w.setUp()

    def policy(self, parents=None, route=ROUTE, intro=None, transitions=()):
        policy = self.w.policy(parents or [self.w.anchor])
        updates = {'approaches': [], 'transitions': list(transitions)}
        for position in policy['portfolio']:
            if route:
                position['approach_id'] = route
            if position['parent_node_id'] != self.w.anchor:
                position['continuation'] = self.w.continuation(position['parent_node_id'])
        if intro:
            updates['approaches'].append({'approach_id': route, 'goal_id': 'g-main', 'idea': 'Adapt the decoder.',
                                          'next_discriminator': 'Decoder validity on Parent proposals.',
                                          'reason': 'Literature reports stronger decoders.', 'external_introduction': intro})
        policy['research_updates'] = updates
        return policy

    def fill(self, positions):
        """Spend positions with other completed work outside the route."""
        while positions >= 2:
            self.w.batch(self.policy([self.w.anchor, self.w.anchor], route=None)); positions -= 2
        if positions:
            self.w.batch(self.policy(route=None))

    def window(self):
        return campaign.research_anchor_context(self.w.snapshot, self.w.view, 'L01')

    def test_initial_and_reserved_followups_must_fit_and_hold_their_capacity(self):
        self.fill(18)
        with self.assertRaisesRegex(campaign.CampaignError, 'remaining positions'):
            campaign.plan(self.w.snapshot, self.w.view, self.policy(intro=introduction(2)))
        self.w = window_fixture.ExplorationWindowTest(); self.w.setUp()
        self.fill(17)
        first = self.w.batch(self.policy(intro=introduction(2)))[0]['node_id']
        window = self.window()
        self.assertEqual((window['used'], window['remaining'], window['reserved_followups'][ROUTE]['outstanding']), (18, 0, 2))
        with self.assertRaisesRegex(campaign.CampaignError, 'remaining positions'):
            campaign.plan(self.w.snapshot, self.w.view, self.policy(route=None))  # another route
        self.w.batch(self.policy([first]))  # the route's follow-up redeems a reservation
        self.assertEqual((self.window()['used'], self.window()['remaining']), (19, 0))

    def test_an_outstanding_contribution_probe_does_not_hold_a_position(self):
        self.w.view['nodes'][self.w.anchor]['retained_mechanisms'] = ['stale-mechanism']
        self.fill(17)
        # The probe is suggested, not reserved: the planner may spend the last positions elsewhere.
        campaign.plan(self.w.snapshot, self.w.view, self.policy(intro=introduction(2)))

    def test_redeem_cancel_fail_replay_and_end_are_each_charged_once(self):
        first = self.w.batch(self.policy(intro=introduction(3)))[0]['node_id']
        self.assertEqual((self.window()['used'], self.window()['remaining']), (1, 16))
        self.w.batch(self.policy([first]))
        self.assertEqual(self.window()['reserved_followups'][ROUTE], {'reserved': 3, 'redeemed': 1, 'outstanding': 2, 'status': 'active'})
        self.assertEqual(self.window()['remaining'], 16)

        plan = campaign.plan(self.w.snapshot, self.w.view, self.policy([first]))
        registered = campaign.register_plan(self.w.snapshot, plan)
        self.assertEqual(campaign.register_plan(registered, plan), registered, 'replaying a registration charges nothing')
        ticket = next(iter(registered['tickets'].values()))
        ticket.update(status='cancelled', execution_started=False)
        self.w.snapshot = campaign.close_round(registered, [], evidence_view=self.w.view)
        self.assertEqual(self.window()['reserved_followups'][ROUTE]['outstanding'], 2, 'unstarted cancellation returns it')
        self.w.batch(self.policy([first]), status='buggy')
        self.assertEqual((self.window()['used'], self.window()['reserved_followups'][ROUTE]['outstanding']), (3, 1))

        stop = {'id': ROUTE, 'status': 'ended', 'reason': 'The decoder cannot meet the memory limit.',
                'stop_basis': {'category': 'hard_constraint_unsatisfiable', 'evidence_node_ids': [first],
                               'reason': 'Peak memory exceeds the frozen node limit on every seed.',
                               'scope': 'Every decoder this route can load needs more memory than the node limit.'}}
        self.w.batch(self.policy(route=None, transitions=[stop]))
        self.assertEqual(self.window()['reserved_followups'][ROUTE]['status'], 'released')
        self.assertEqual(self.window()['remaining'], 20 - self.window()['used'])

    def test_remaining_is_already_net_of_held_positions_and_a_release_shows_none_held(self):
        """A planner read four remaining as the four held, and left two slots idle.

        ``remaining`` excludes what active reservations hold; the window says how
        many that is, and a released route shows nothing still held.
        """
        first = self.w.batch(self.policy(intro=introduction(3)))[0]['node_id']
        window = self.window()
        self.assertEqual((window['used'], window['outstanding'], window['remaining']), (1, 3, 16))
        self.assertEqual(window['remaining'], 20 - window['used'] - window['outstanding'])
        stop = {'id': ROUTE, 'status': 'ended', 'reason': 'The decoder cannot meet the memory limit.',
                'stop_basis': {'category': 'hard_constraint_unsatisfiable', 'evidence_node_ids': [first],
                               'reason': 'Peak memory exceeds the frozen node limit on every seed.',
                               'scope': 'Every decoder this route can load needs more memory than the node limit.'}}
        self.w.batch(self.policy(route=None, transitions=[stop]))
        window = self.window()
        self.assertEqual(window['reserved_followups'][ROUTE],
                         {'reserved': 3, 'redeemed': 0, 'outstanding': 0, 'status': 'released'})
        self.assertEqual((window['used'], window['outstanding'], window['remaining']), (2, 0, 18),
                         'the three released positions came back in full, less the one this round spent')

    def test_renaming_or_reintroducing_never_resets_the_opportunity(self):
        self.w.batch(self.policy(intro=introduction(2)))
        with self.assertRaisesRegex(campaign.CampaignError, 'already received its break-in reservation'):
            campaign.plan(self.w.snapshot, self.w.view, self.policy(route='a-renamed', intro=introduction(3, URL + '/')))
        ended = campaign.end_exploration_window(self.w.snapshot, self.w.view, self.w.end_decision())
        shortlist = campaign.build_shortlist(ended, self.w.view, lineage_id='L01', scope_node_ids=[])
        from tests import fixtures
        self.w.snapshot = campaign.reselect_anchor(ended, self.w.view, shortlist,
                                                   fixtures.window_decision(self.w.anchor, action='keep_anchor'))
        history = self.w.snapshot['lineages']['L01']['exploration_history'][-1]
        self.assertEqual(history['reservations'][ROUTE]['status'], 'settled_at_close')
        self.assertEqual(history['reservation_settlement'], {ROUTE: 2})
        self.w.batch(self.policy(intro=introduction(3)))  # the same route in a new window gets no new reservation
        self.assertEqual(self.window()['reserved_followups'], {})
        with self.assertRaisesRegex(campaign.CampaignError, 'already received its break-in reservation'):
            campaign.plan(self.w.snapshot, self.w.view, self.policy(route='a-rebuilt', intro=introduction(2)))

    def test_low_scores_continue_while_constraints_stop_and_the_anchor_bar_holds(self):
        first = self.w.batch(self.policy(intro=introduction(2)))[0]['node_id']
        self.w.view['nodes'][first]['aggregate_score']['macro_mean'] = 0.30
        self.w.batch(self.policy([first]))  # a weak intermediate continues with its continuation
        policy = self.policy([first])
        policy['portfolio'][0]['continuation']['hard_constraints_satisfied'] = False
        with self.assertRaisesRegex(campaign.CampaignError, 'no testable adjustment'):
            campaign.plan(self.w.snapshot, self.w.view, policy)
        self.w.view['nodes'][first]['mechanism_result'] = 'refuted'
        campaign.plan(self.w.snapshot, self.w.view, self.policy([first]))   # a refuted prediction may still be built on
        shortlist = campaign.build_shortlist(self.w.snapshot, self.w.view, lineage_id='L01', scope_node_ids=[])
        self.assertNotIn(first, shortlist['candidates'], 'the score floor still holds')
        self.assertAlmostEqual(shortlist['score_floor'], 0.6 - campaign.DEPTH_SCORE_TOLERANCE)

    def test_ending_an_external_route_needs_evidence_not_a_low_score(self):
        research = research_fixture.ResearchProcessTest(); research.setUp(); self.addCleanup(research.doCleanups)
        route = dict(research_fixture.approach(ROUTE), external_introduction=introduction())
        research.store.update({'goals': [research_fixture.goal()], 'approaches': [route]}, research.evidence, 'v-test')
        ending = {'id': ROUTE, 'status': 'ended', 'reason': 'The first score was low.'}
        with self.assertRaisesRegex(ProtocolError, 'a low score'):
            research.store.update({'transitions': [ending]}, research.evidence, 'v-test')
        ending['stop_basis'] = {'category': 'core_mechanism_refuted', 'evidence_node_ids': ['n-aaaaaaaaaaaa'],
                                'reason': 'The decoder change produced no validity gain under matched controls.'}
        with self.assertRaisesRegex(ProtocolError, 'scope'):
            research.store.update({'transitions': [ending]}, research.evidence, 'v-test')
        ending['stop_basis']['scope'] = 'Validity did not move for the decoder itself, which every follow-up reuses.'
        state = research.store.update({'transitions': [ending]}, research.evidence, 'v-test')
        self.assertEqual(state['approaches'][ROUTE]['stop_basis']['category'], 'core_mechanism_refuted')


if __name__ == '__main__':
    unittest.main()
