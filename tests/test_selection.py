"""Eligible Shortlist construction, Anchor Selector validation, and fallback."""
from __future__ import annotations

import unittest

from src.protocol.policy_core import campaign
from tests import fixtures


class WaveHarness(unittest.TestCase):
    """Build one Development wave by hand so each selection case is exact."""

    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)
        self.campaign.run_discovery()
        for ticket in self.campaign.plan()["tickets"]:
            self.campaign.bind_blueprint(ticket)
        self.campaign.close()
        self.work_plan = self.campaign.plan()
        self.lineage_id = self.work_plan["tickets"][0]["lineage_id"]
        self.tickets = [
            ticket for ticket in self.work_plan["tickets"] if ticket["lineage_id"] == self.lineage_id
        ]
        self.anchor = self.campaign.snapshot["lineages"][self.lineage_id]["anchor"]

    def shortlist(self, node_ids):
        return campaign.build_shortlist(
            self.campaign.snapshot,
            self.campaign.view(),
            lineage_id=self.lineage_id,
            scope_node_ids=list(node_ids),
        )

    def test_shortlist_admits_statistically_equivalent_nodes(self) -> None:
        first = self.campaign.complete(self.tickets[0], macro=0.700)
        second = self.campaign.complete(self.tickets[1], macro=0.695)
        shortlist = self.shortlist([first, second])
        self.assertEqual(shortlist["mean_leader"], first)
        self.assertEqual(set(shortlist["candidates"]), {first, second})
        self.assertEqual(
            shortlist["candidates"], sorted(shortlist["candidates"]),
            "the shortlist is presented in identity order, never score order",
        )

    def test_shortlist_excludes_a_node_beyond_the_equivalence_margin(self) -> None:
        leader = self.campaign.complete(self.tickets[0], macro=0.70)
        trailing = self.campaign.complete(self.tickets[1], macro=0.55)
        shortlist = self.shortlist([leader, trailing])
        self.assertEqual(shortlist["candidates"], [leader])
        reasons = {item["node_id"]: item["reason"] for item in shortlist["excluded"]}
        self.assertIn("below the wave leader", reasons[trailing])

    def test_mean_leader_with_a_task_regression_is_not_eligible(self) -> None:
        regressed = dict.fromkeys(fixtures.TASKS, 0.80)
        regressed["deco_hop"] = 0.10
        leader = self.campaign.complete(self.tickets[0], macro=0.66, per_task=regressed)
        clean = self.campaign.complete(self.tickets[1], macro=0.60)
        shortlist = self.shortlist([leader, clean])
        self.assertNotIn(leader, shortlist["candidates"])
        self.assertEqual(self.campaign.node(leader)["anchor_eligibility"], "rejected")
        reasons = {item["node_id"]: item["reason"] for item in shortlist["excluded"]}
        self.assertIn("regression on a non-degenerate task", reasons[leader])

    def test_incomplete_replicas_never_reach_the_shortlist(self) -> None:
        partial = self.campaign.complete(self.tickets[0], macro=0.90, seeds=[0])
        shortlist = self.shortlist([partial])
        self.assertNotIn(partial, shortlist["candidates"])
        self.assertEqual(shortlist["candidates"], [self.anchor])
        reasons = {item["node_id"]: item["reason"] for item in shortlist["excluded"]}
        self.assertIn("incomplete", reasons[partial])

    def test_a_noncompliant_oracle_receipt_is_ineligible(self) -> None:
        cheat = self.campaign.complete(self.tickets[0], macro=0.99, compliant=False)
        self.assertFalse(self.campaign.node(cheat)["receipts_valid"])
        self.assertEqual(self.campaign.node(cheat)["anchor_eligibility"], "ineligible")
        shortlist = self.shortlist([cheat])
        self.assertNotIn(cheat, shortlist["candidates"])
        reasons = {item["node_id"]: item["reason"] for item in shortlist["excluded"]}
        self.assertIn("receipt", reasons[cheat])

    def test_highest_point_score_is_not_the_highest_mean(self) -> None:
        spiky = self.campaign.complete(self.tickets[0], macro=0.50)
        steady = self.campaign.complete(self.tickets[1], macro=0.62)
        view = self.campaign.view()
        self.assertLess(
            view["nodes"][spiky]["aggregate_score"]["macro_mean"],
            view["nodes"][steady]["aggregate_score"]["macro_mean"],
        )
        self.assertEqual(self.shortlist([spiky, steady])["mean_leader"], steady)


class ShortlistTest(WaveHarness):
    pass


class AnchorDecisionTest(WaveHarness):
    def setUp(self) -> None:
        super().setUp()
        self.first = self.campaign.complete(self.tickets[0], macro=0.700)
        self.second = self.campaign.complete(self.tickets[1], macro=0.698)
        self.list = self.shortlist([self.first, self.second])

    def resolve(self, decision):
        return campaign.resolve_anchor(
            self.campaign.snapshot, self.campaign.view(), self.list, decision
        )

    def test_selector_may_choose_a_lower_mean_equivalent_node(self) -> None:
        lower = min(self.list["candidates"], key=lambda node: self.campaign.node(node)["aggregate_score"]["macro_mean"])
        outcome = self.resolve(
            fixtures.anchor_decision(
                action="select_anchor",
                selected_anchor=lower,
                rationale="the equivalent simpler node supports cleaner attribution for the next layer",
                complexity_risk="low",
            )
        )
        self.assertEqual(outcome["selected_anchor"], lower)
        self.assertEqual(outcome["source"], "selector")

    def test_selection_outside_the_shortlist_falls_back(self) -> None:
        outcome = self.resolve(
            fixtures.anchor_decision(action="select_anchor", selected_anchor=self.anchor)
        )
        self.assertEqual(outcome["source"], "fallback")
        self.assertIn("outside the Eligible Shortlist", outcome["rationale"])

    def test_invented_curate_finding_falls_back(self) -> None:
        outcome = self.resolve(
            fixtures.anchor_decision(
                action="select_anchor",
                selected_anchor=self.first,
                curate_findings_used=["c-deadbeef01"],
            )
        )
        self.assertEqual(outcome["source"], "fallback")
        self.assertIn("does not exist", outcome["rationale"])

    def test_schema_violation_falls_back(self) -> None:
        outcome = self.resolve(fixtures.anchor_decision(action="promote"))
        self.assertEqual(outcome["source"], "fallback")

    def test_abstention_uses_the_mean_first_fallback(self) -> None:
        outcome = self.resolve(fixtures.anchor_decision(action="abstain"))
        self.assertEqual(outcome["source"], "fallback")
        self.assertEqual(outcome["selected_anchor"], self.first)

    def test_replay_reproduces_the_same_fallback(self) -> None:
        first = self.resolve(None)["selected_anchor"]
        second = self.resolve(None)["selected_anchor"]
        self.assertEqual(first, second)

    def test_keeping_a_dominated_anchor_is_refused(self) -> None:
        self.assertFalse(self.list["current_anchor_selectable"])
        outcome = self.resolve(fixtures.anchor_decision(action="keep_anchor"))
        self.assertEqual(outcome["source"], "fallback")
        self.assertIn("dominated", outcome["rationale"])

    def test_the_shortlist_caps_at_five_and_explains_every_exclusion(self) -> None:
        """The cap is where selectability and the offered list must agree."""
        nodes = []
        for index in range(7):
            ticket = dict(self.tickets[index % len(self.tickets)], ticket_id=f"extra-{index}")
            self.campaign.snapshot["tickets"][ticket["ticket_id"]] = ticket
            nodes.append(
                self.campaign.complete(
                    ticket,
                    macro=0.700 - 0.0005 * index,
                    source=f"import optimizer\nvariant={index}\n".encode(),
                )
            )
        shortlist = self.shortlist(nodes)
        self.assertEqual(len(shortlist["candidates"]), 5, "at most five nodes are offered")
        explained = {item["node_id"] for item in shortlist["excluded"]}
        for node_id in set(nodes) - set(shortlist["candidates"]):
            self.assertIn(node_id, explained, "every exclusion carries a reason")
        if shortlist["current_anchor"] not in shortlist["candidates"]:
            self.assertFalse(
                shortlist["current_anchor_selectable"],
                "an Anchor outside the offered list cannot be kept",
            )
            outcome = campaign.resolve_anchor(
                self.campaign.snapshot,
                self.campaign.view(),
                shortlist,
                fixtures.anchor_decision(action="keep_anchor"),
            )
            self.assertEqual(outcome["source"], "fallback")
            self.assertIn(outcome["selected_anchor"], shortlist["candidates"])

    def test_a_promotion_is_recorded_as_a_promotion(self) -> None:
        better = self.campaign.complete(self.tickets[0], macro=0.80)
        shortlist = self.shortlist([better])
        outcome = campaign.resolve_anchor(
            self.campaign.snapshot,
            self.campaign.view(),
            shortlist,
            fixtures.anchor_decision(
                action="select_anchor",
                selected_anchor=better,
                rationale="it improves the three-seed mean with clean attribution to one mechanism",
            ),
        )
        self.assertTrue(outcome["promoted"])
        self.assertEqual(outcome["selected_anchor"], better)
        self.assertNotEqual(outcome["selected_anchor"], outcome["previous_anchor"])

    def test_keeping_the_current_anchor_is_accepted_when_it_still_leads(self) -> None:
        weaker = self.campaign.complete(self.tickets[0], macro=0.30)
        shortlist = self.shortlist([weaker])
        self.assertTrue(shortlist["current_anchor_selectable"])
        outcome = campaign.resolve_anchor(
            self.campaign.snapshot,
            self.campaign.view(),
            shortlist,
            fixtures.anchor_decision(
                action="keep_anchor",
                rationale="no sibling separates from the Anchor on reliable three-seed evidence",
            ),
        )
        self.assertEqual(outcome["source"], "selector")
        self.assertEqual(outcome["selected_anchor"], shortlist["current_anchor"])
        self.assertFalse(outcome["promoted"])

    def test_mean_ties_resolve_by_simplicity_then_identity(self) -> None:
        simple = self.campaign.complete(
            self.tickets[0], macro=0.70, source=b"import optimizer\nrun()\n"
        )
        complex_node = self.campaign.complete(
            self.tickets[1],
            macro=0.70,
            source=b"import optimizer\n" + b"\n".join(b"step%d()" % i for i in range(40)) + b"\n",
        )
        shortlist = self.shortlist([simple, complex_node])
        outcome = campaign.resolve_anchor(
            self.campaign.snapshot, self.campaign.view(), shortlist, None
        )
        self.assertEqual(outcome["selected_anchor"], simple)
        self.assertLess(
            self.campaign.node(simple)["source_complexity"],
            self.campaign.node(complex_node)["source_complexity"],
        )


if __name__ == "__main__":
    unittest.main()
