"""State-machine coverage: legal transitions, quotas, gates, and human control."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from src.protocol.policy_core import ProtocolError, campaign
from src.protocol.policy_core.campaign import CampaignError
from tests import fixtures


class CampaignStateMachineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)

    # -- Discovery --------------------------------------------------------

    def test_discovery_starts_with_frozen_lineage_quota(self) -> None:
        snapshot = self.campaign.snapshot
        self.assertEqual(snapshot["stage"], "discovery")
        self.assertEqual(len(snapshot["lineages"]), 4)
        self.assertTrue(all(item["state"] == "discovery_active" for item in snapshot["lineages"].values()))

    def test_root_is_replicated_before_free_improvement(self) -> None:
        work_plan = self.campaign.plan()
        self.assertTrue(all(ticket["kind"] == "draft" for ticket in work_plan["tickets"]))
        for ticket in work_plan["tickets"]:
            self.campaign.bind_proposal(ticket)
            self.campaign.complete(ticket)
        self.campaign.close()
        second = self.campaign.plan()
        self.assertEqual({ticket['kind'] for ticket in second['tickets']}, {'replication'})
        for ticket in second['tickets']:
            self.assertEqual(ticket['node_id'], self.campaign.snapshot['lineages'][ticket['lineage_id']]['root_node'])

    def test_historical_source_root_and_first_improve_keep_their_meaning(self) -> None:
        self.campaign.snapshot.pop('discovery_design')
        work_plan = self.campaign.plan()
        for ticket in work_plan["tickets"]:
            self.assertEqual(ticket["objective"], campaign.SOURCE_ROOT_OBJECTIVE)
            self.campaign.bind_proposal(ticket)
            self.campaign.complete(ticket)
        self.campaign.close()
        for ticket in self.campaign.plan()["tickets"]:
            lineage = self.campaign.snapshot["lineages"][ticket["lineage_id"]]
            self.assertEqual(ticket["parent_node_id"], lineage["root_node"])
            self.assertEqual(ticket["objective"], campaign.REDESIGN_OBJECTIVE)

    def test_failed_root_keeps_repairing_beyond_a_legacy_recovery_limit(self) -> None:
        self.campaign, handle = fixtures.temporary_campaign(recovery_attempt_limit=1)
        self.addCleanup(handle.cleanup)
        self.campaign.snapshot.pop('discovery_design')  # replay the historical screening pair
        original_lineages = set(self.campaign.snapshot['lineages'])
        work_plan = self.campaign.plan()
        ticket = work_plan["tickets"][0]
        self.campaign.bind_proposal(ticket)
        self.campaign.complete(ticket, status="buggy")
        lineage = self.campaign.snapshot["lineages"][ticket["lineage_id"]]
        self.assertEqual(lineage["recovery_attempts"], 1)
        self.assertEqual(lineage["state"], "discovery_active")

        for other in work_plan["tickets"][1:]:
            self.campaign.bind_proposal(other)
            self.campaign.complete(other)
        self.campaign.close()
        for status in ('retryable', 'buggy', 'retryable', 'ok'):
            recovery = self.campaign.plan()
            repair = next(item for item in recovery['tickets'] if item['lineage_id'] == ticket['lineage_id'])
            self.assertEqual(repair['kind'], 'recovery')
            self.assertEqual(repair['parent_node_id'], self.campaign.snapshot['lineages'][ticket['lineage_id']]['recovery_target'])
            repaired_node = self.campaign.complete(repair, status=status)
            for other in recovery['tickets']:
                if other['ticket_id'] != repair['ticket_id']:
                    self.campaign.complete(other)
            lineage = self.campaign.snapshot['lineages'][ticket['lineage_id']]
            self.assertEqual(lineage['state'], 'discovery_active')
            self.assertFalse(lineage.get('replaced_by'))
            self.assertEqual(set(self.campaign.snapshot['lineages']), original_lineages)
            self.campaign.close()
        lineage = self.campaign.snapshot['lineages'][ticket['lineage_id']]
        self.assertEqual(lineage['recovery_attempts'], 4)
        self.assertEqual(lineage['root_node'], repaired_node)
        self.assertIsNone(lineage['recovery_target'])

        # A later Improve failure shares the historical counter but still gets
        # a structural repair after the root has already recovered successfully.
        improvement = self.campaign.plan()
        for child in improvement['tickets']:
            self.campaign.complete(child, status='buggy' if child['lineage_id'] == ticket['lineage_id'] else 'ok')
        self.campaign.close()
        recovery = self.campaign.plan()
        repair = next(t for t in recovery['tickets'] if t['lineage_id'] == ticket['lineage_id'])
        self.assertEqual((repair['kind'], repair['role']), ('recovery', 'structural'))
        for child in recovery['tickets']:
            self.campaign.complete(child)
        self.campaign.close()
        self.campaign.run_discovery()
        self.assertEqual(self.campaign.snapshot['stage'], 'discovery')
        self.assertTrue(self.campaign.snapshot['discovery_screen'], 'the screen ran; the finalists improve inside Discovery')
        self.assertEqual(self.campaign.snapshot['lineages'][ticket['lineage_id']]['recovery_attempts'], 5)
        self.assertEqual(set(self.campaign.snapshot['lineages']), original_lineages)

    def test_top_k_screen_retains_exactly_the_finalist_count(self) -> None:
        self.campaign.run_discovery()
        states = [item["state"] for item in self.campaign.snapshot["lineages"].values()]
        self.assertEqual(states.count("discovery_improving"), 2)
        self.assertEqual(states.count("discovery_screened"), 2)
        self.assertEqual(self.campaign.snapshot["stage"], "discovery", "the screen does not change the stage")
        screen = self.campaign.snapshot["discovery_screen"]
        self.assertEqual(len(screen["finalists"]), 2)
        self.assertEqual(len(screen["rejected"]), 1, "the third Top-K representative is a recorded alternative")

    def test_no_confirmation_seed_is_used_during_search(self) -> None:
        self.campaign.run_discovery()
        hidden = set(self.campaign.snapshot["settings"]["confirmation_seeds"])
        for node in self.campaign.view()["nodes"].values():
            self.assertFalse(hidden & set(node["evaluations"]))

    # -- Discovery: free improvement of the finalists ----------------------

    def test_failed_children_do_not_end_improvement_at_the_recovery_limit(self) -> None:
        self.campaign, handle = fixtures.temporary_campaign(recovery_attempt_limit=1)
        self.addCleanup(handle.cleanup)
        self.campaign.run_discovery()
        anchors = {lid: l['anchor'] for lid, l in self.campaign.snapshot['lineages'].items()
                   if l['state'] == 'discovery_improving'}
        profile = campaign.stage_profile(self.campaign.snapshot, 'discovery')
        for ticket in self.campaign.plan()['tickets']:
            self.campaign.complete(ticket, status='retryable')
        for lid in anchors:
            lineage = self.campaign.snapshot['lineages'][lid]
            self.assertEqual(lineage['recovery_attempts'], 2)
            self.assertEqual(lineage['state'], 'discovery_improving')
            self.assertEqual(campaign.improvement_children_used(lineage), 2,
                             'Failed Children still use the normal experiment allowance.')
            self.assertEqual(lineage['anchor'], anchors[lid])
        self.campaign.close()
        self.assertEqual(self.campaign.snapshot['campaign_status'], 'discovery')
        followup = self.campaign.plan()
        self.assertEqual({t['lineage_id'] for t in followup['tickets']}, set(anchors))
        self.assertEqual(campaign.stage_profile(self.campaign.snapshot, 'discovery'), profile)
        for ticket in followup['tickets']:
            self.campaign.complete(ticket, macro=.6)
        self.campaign.close()
        self.campaign.run_improvement()
        self.assertEqual(self.campaign.snapshot['campaign_status'], 'awaiting_human_selection')
        self.assertTrue(all(self.campaign.snapshot['lineages'][lid]['completion_reason'] == 'improvement_budget'
                            for lid in anchors))

    def test_frozen_failure_counter_does_not_end_active_lineage(self) -> None:
        for limit in (None, 0, 1, 2):
            with self.subTest(legacy_limit=limit):
                overrides = {} if limit is None else {'recovery_attempt_limit': limit}
                instance, handle = fixtures.temporary_campaign(**overrides)
                self.addCleanup(handle.cleanup)
                if limit is None:
                    self.assertNotIn('recovery_attempt_limit', instance.snapshot['settings'])
                ticket = instance.plan()['tickets'][0]
                instance.bind_proposal(ticket)
                lid = ticket['lineage_id']
                instance.snapshot['lineages'][lid]['recovery_attempts'] = 100
                frozen = json.loads(json.dumps(instance.snapshot))
                before = copy.deepcopy(frozen)
                updated = campaign.complete_ticket(frozen, ticket['ticket_id'], 'n-aaaaaaaaaaaa', 'buggy')
                self.assertEqual(frozen, before, 'Historical input snapshots remain immutable.')
                self.assertEqual(updated['settings'], before['settings'])
                self.assertEqual(updated['settings_hash'], before['settings_hash'])
                self.assertEqual(updated['lineages'][lid]['recovery_attempts'], 101)
                self.assertEqual(updated['lineages'][lid]['state'], 'discovery_active')
                self.assertEqual(len(updated['lineages']), len(before['lineages']))

    def test_loading_historical_terminal_decisions_does_not_reopen_them(self) -> None:
        historical = copy.deepcopy(self.campaign.snapshot)
        lineage = next(iter(historical['lineages'].values()))
        for state, field in (('nonviable', 'nonviable_reason'), ('development_complete', 'completion_reason')):
            lineage.update(state=state, recovery_attempts=100)
            lineage[field] = 'bounded recovery exhausted'
            loaded = campaign.advance(json.loads(json.dumps(historical)))
            restored = loaded['lineages'][lineage['lineage_id']]
            self.assertEqual(restored['state'], state)
            self.assertEqual(restored[field], 'bounded recovery exhausted')
            self.assertEqual(restored['recovery_attempts'], 100)

    def test_free_improvement_needs_no_blueprint(self) -> None:
        self.campaign.run_discovery()
        work_plan = self.campaign.plan()
        self.assertEqual(work_plan["stage"], "discovery")
        self.assertTrue(all(ticket["kind"] == "improve" for ticket in work_plan["tickets"]))
        self.assertTrue(all(ticket["layer_id"] is None and ticket["blueprint_version"] is None
                            for ticket in work_plan["tickets"]), "no Layer constrains a finalist's improvement")
        self.assertFalse(self.campaign.view()["blueprints"])

    def test_wave_size_is_a_research_quantity_not_a_slot_count(self) -> None:
        self.campaign.run_discovery()
        work_plan = self.campaign.plan()
        per_lineage: dict[str, int] = {}
        for ticket in work_plan["tickets"]:
            per_lineage[ticket["lineage_id"]] = per_lineage.get(ticket["lineage_id"], 0) + 1
        self.assertEqual(set(per_lineage.values()), {2}, "wave size stays 2 with 2 slots")
        self.assertTrue(all(ticket["seeds"] == [0, 1, 2] for ticket in work_plan["tickets"]))

    def test_every_child_inherits_the_current_anchor(self) -> None:
        self.campaign.run_discovery()
        for ticket in self.campaign.plan()["tickets"]:
            anchor = self.campaign.snapshot["lineages"][ticket["lineage_id"]]["anchor"]
            self.assertEqual(ticket["parent_node_id"], anchor)

    def test_a_finalist_stops_at_its_improvement_budget(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        budget = self.campaign.snapshot["settings"]["discovery_improvement_budget"]
        finalists = [l for l in self.campaign.snapshot["lineages"].values() if l["state"] == "discovery_complete"]
        self.assertEqual(len(finalists), 2)
        for lineage in finalists:
            self.assertEqual(campaign.improvement_children_used(lineage), budget)
            self.assertEqual(lineage["waves_used"], 2)
            self.assertEqual(campaign.children_remaining(self.campaign.snapshot, lineage), 0)

    def test_a_zero_improvement_budget_sends_the_finalists_straight_to_the_human_gate(self) -> None:
        instance, handle = fixtures.temporary_campaign(discovery_improvement_budget=0)
        self.addCleanup(handle.cleanup)
        instance.run_discovery()
        self.assertEqual(instance.snapshot["campaign_status"], "awaiting_human_selection")
        states = [item["state"] for item in instance.snapshot["lineages"].values()]
        self.assertEqual(states.count("discovery_complete"), 2)

    def test_a_human_may_extend_the_improvement_budget_only_at_a_boundary(self) -> None:
        self.campaign.run_discovery()
        updated = campaign.apply_human_action(self.campaign.snapshot, {
            "action": "adjust_budget", "budget_updates": {"discovery_improvement_budget": 6}})
        self.assertEqual(updated["settings"]["discovery_improvement_budget"], 6)
        self.campaign.plan()
        with self.assertRaises(CampaignError):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "adjust_budget", "budget_updates": {"discovery_improvement_budget": 6}})

    def test_discovery_ends_at_the_human_gate(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        self.assertEqual(self.campaign.snapshot["stage"], "discovery")
        self.assertEqual(self.campaign.snapshot["campaign_status"], "awaiting_human_selection")
        with self.assertRaises(CampaignError) as raised:
            self.campaign.plan()
        self.assertIn("human", str(raised.exception))

    # -- Finetune ---------------------------------------------------------

    def test_finetune_opens_only_on_a_human_selected_node(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        self.campaign.open_epoch(10)
        self.campaign.run_baseline(lineage_id)
        self.campaign.run_depth_round(lineage_id)
        anchor = self.campaign.snapshot["lineages"][lineage_id]["anchor"]
        children = [n for n in self.campaign.snapshot["lineages"][lineage_id]["counted_children"]
                    if self.campaign.node(n)["parent_id"] == anchor]
        with self.assertRaisesRegex(CampaignError, "after Research in Depth is stopped"):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "select_finetune_node", "selected_node": anchor, "selection_rationale": "too early"},
                evidence_view=self.campaign.view())
        self.campaign.snapshot = campaign.apply_human_action(
            self.campaign.snapshot, {"action": "stop_research_in_depth"})
        self.assertEqual(self.campaign.snapshot["campaign_status"], "awaiting_finetune_selection")
        with self.assertRaisesRegex(CampaignError, "human must select the Algorithm Node"):
            self.campaign.plan()
        with self.assertRaisesRegex(CampaignError, "selection_rationale"):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "select_finetune_node", "selected_node": anchor}, evidence_view=self.campaign.view())
        with self.assertRaisesRegex(CampaignError, "known selected_node"):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "select_finetune_node", "selected_node": "n-000000000000",
                "selection_rationale": "it does not exist"}, evidence_view=self.campaign.view())
        # Any fully evaluated node of the lineage may be the base, not only the Anchor.
        chosen = children[0]
        before = self.campaign.node(chosen)
        snapshot = campaign.apply_human_action(self.campaign.snapshot, {
            "action": "select_finetune_node", "selected_node": chosen,
            "selection_rationale": "its mechanism leaves the most headroom to refine"},
            evidence_view=self.campaign.view())
        self.assertEqual((snapshot["stage"], snapshot["campaign_status"]), ("finetune", "finetune"))
        self.assertEqual(snapshot["finetune"]["base_node"], chosen)
        self.assertEqual(snapshot["lineages"][lineage_id]["anchor"], chosen)
        self.assertEqual(snapshot["lineages"][lineage_id]["state"], "finetune")
        self.assertEqual(snapshot["lineages"][lineage_id]["anchor_history"][-1]["source"], "finetune_selection")
        self.assertNotIn("headroom", json.dumps(snapshot), "the rationale is audit-only here too")
        self.assertEqual(self.campaign.node(chosen), before, "the selected node keeps its record")

    def test_a_round_left_open_by_the_stop_is_recorded_before_finetune_opens(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        with self.assertRaisesRegex(CampaignError, "profile epoch is baselined"):
            campaign.apply_human_action(self.campaign.snapshot, {"action": "stop_research_in_depth"})
        self.campaign.open_epoch(10)
        self.campaign.run_baseline(lineage_id)
        anchor = self.campaign.snapshot["lineages"][lineage_id]["anchor"]
        work_plan = self.campaign.plan(self.campaign.depth_policy(anchor))
        self.campaign.snapshot = campaign.apply_human_action(
            self.campaign.snapshot, {"action": "stop_research_in_depth"})
        with self.assertRaisesRegex(CampaignError, "settled round boundary"):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "select_finetune_node", "selected_node": anchor,
                "selection_rationale": "the round is still open"}, evidence_view=self.campaign.view())
        used = self.campaign.snapshot["lineages"][lineage_id]["children_used"]
        nodes = [self.campaign.complete(ticket, macro=0.63, role="ablation" if ticket["kind"] == "ablation" else None)
                 for ticket in work_plan["tickets"]]
        round_before = self.campaign.snapshot["round"]
        self.campaign.close()
        snapshot = self.campaign.snapshot
        self.assertEqual((snapshot["stage"], snapshot["campaign_status"], snapshot["round"]),
                         ("research_in_depth", "awaiting_finetune_selection", round_before + 1))
        self.assertEqual(snapshot["lineages"][lineage_id]["children_used"], used + len(nodes))
        self.assertEqual(snapshot["lineages"][lineage_id]["anchor"], anchor, "a stopped stage selects no Anchor")
        # A node of that last round is as selectable as any other.
        self.campaign.enter_finetune(nodes[0])
        self.assertEqual(self.campaign.snapshot["finetune"]["base_node"], nodes[0])

    def test_finetune_needs_a_blueprint_before_any_wave(self) -> None:
        lineage_id = self.campaign.reach_finetune()
        base = self.campaign.snapshot["finetune"]["base_node"]
        work_plan = self.campaign.plan()
        self.assertEqual(work_plan["stage"], "finetune")
        self.assertEqual([(t["kind"], t["lineage_id"], t["parent_node_id"], t["seeds"]) for t in work_plan["tickets"]],
                         [("blueprint", lineage_id, base, [])])
        self.campaign.bind_blueprint(work_plan["tickets"][0])
        self.campaign.close()
        wave = self.campaign.plan()
        self.assertEqual(len(wave["tickets"]), 2, "one Sibling Wave of finetune_wave_size Children")
        for ticket in wave["tickets"]:
            self.assertEqual((ticket["kind"], ticket["stage"], ticket["layer_id"]), ("improve", "finetune", "generator"))
            self.assertEqual(ticket["parent_node_id"], base, "every Child branches from the selected node")
            self.assertEqual(ticket["seeds"], [0, 1, 2])

    def test_finetune_children_keep_the_depth_profile(self) -> None:
        self.campaign.reach_finetune(batch_size=2)
        depth = campaign.stage_profile(self.campaign.snapshot, "research_in_depth")
        finetune = campaign.stage_profile(self.campaign.snapshot, "finetune")
        for key in ("suggestion_batch_size", "task_timeout_seconds", "node_timeout_seconds"):
            self.assertEqual(finetune[key], depth[key], "a Child stays comparable with the node it refines")

    def test_layer_progression_follows_the_dependency_order(self) -> None:
        lineage_id = self.campaign.reach_finetune()
        base = self.campaign.snapshot["finetune"]["base_node"]
        record = self.campaign.node(base)
        self.campaign.run_finetune()
        lineage = self.campaign.snapshot["lineages"][lineage_id]
        self.assertEqual(
            lineage["layer_status"],
            {"generator": "closed", "acquisition": "closed", "integration": "closed"},
            "each Layer closes in dependency order",
        )
        self.assertEqual(lineage["layer_waves"], {"generator": 1, "acquisition": 1, "integration": 1})
        finetune = self.campaign.snapshot["finetune"]
        self.assertEqual((finetune["children_used"], finetune["waves_used"]), (6, 3))
        self.assertEqual(finetune["completion_reason"], "blueprint_complete")
        self.assertEqual(self.campaign.snapshot["campaign_status"], "awaiting_final_nomination")
        self.assertEqual(lineage["state"], "finetune_complete")
        self.assertEqual(self.campaign.node(base), record, "Finetune adds Children; the base node is untouched")
        ancestors = self.campaign.node(lineage["anchor"])
        while ancestors["node_id"] != base:
            ancestors = self.campaign.node(ancestors["parent_id"])
        self.assertEqual(ancestors["node_id"], base, "the refined Anchor descends from the selected node")

    def test_finetune_stops_at_its_child_cap(self) -> None:
        instance, handle = fixtures.temporary_campaign(finetune_max_children=4)
        self.addCleanup(handle.cleanup)
        instance.reach_finetune()
        ticket = instance.plan()["tickets"][0]
        instance.bind_blueprint(ticket, planned_waves_by_layer={"generator": 1, "acquisition": 1, "integration": 0},
                                workflow_layers=[
                                    {**layer, "required": layer["layer_id"] != "integration",
                                     **({"deferral_reason": "the budget covers the two component Layers"}
                                        if layer["layer_id"] == "integration" else {})}
                                    for layer in fixtures.blueprint("L01")["workflow_layers"]])
        instance.close()
        instance.run_finetune()
        self.assertEqual(instance.snapshot["finetune"]["children_used"], 4)
        self.assertEqual(instance.snapshot["campaign_status"], "awaiting_final_nomination")

    def test_a_human_may_stop_finetune_at_a_boundary(self) -> None:
        self.campaign.reach_finetune()
        self.campaign.bind_blueprint(self.campaign.plan()["tickets"][0])
        with self.assertRaisesRegex(CampaignError, "settled round boundary"):
            campaign.apply_human_action(self.campaign.snapshot, {"action": "stop_finetune"})
        self.campaign.close()
        snapshot = campaign.apply_human_action(self.campaign.snapshot, {"action": "stop_finetune"})
        self.assertEqual(snapshot["campaign_status"], "awaiting_final_nomination")
        self.assertEqual(snapshot["finetune"]["completion_reason"], "human_stop")

    def test_a_layer_is_exhausted_after_the_configured_consecutive_misses(self) -> None:
        instance, handle = fixtures.temporary_campaign(
            finetune_max_children=24, layer_consecutive_miss_limit=4
        )
        self.addCleanup(handle.cleanup)
        lineage_id = instance.reach_finetune()
        for ticket in instance.plan()["tickets"]:
            # Plan enough generator waves that the miss counter, not the wave
            # budget, is what ends the Layer.
            instance.bind_blueprint(
                ticket,
                planned_waves_by_layer={"generator": 4, "acquisition": 1, "integration": 1},
            )
        instance.close()

        limit = instance.snapshot["settings"]["layer_consecutive_miss_limit"]
        for _wave in range(limit // instance.snapshot["settings"]["finetune_wave_size"]):
            for ticket in instance.plan()["tickets"]:
                # A Child that activated but scored materially worse is one miss.
                instance.complete(ticket, macro=0.05)
            instance.close()
        lineage = instance.snapshot["lineages"][lineage_id]
        self.assertGreaterEqual(lineage["layer_misses"]["generator"], limit)
        self.assertEqual(lineage["layer_status"]["generator"], "exhausted")
        self.assertNotEqual(
            lineage["active_layer"], "generator", "an exhausted Layer opens the next one"
        )

    def test_an_inconclusive_child_gets_one_linked_follow_up_before_it_counts(self) -> None:
        lineage_id = self.campaign.reach_finetune()
        self.campaign.bind_blueprint(self.campaign.plan()["tickets"][0])
        self.campaign.close()
        work_plan = self.campaign.plan()
        for ticket in work_plan["tickets"]:
            self.campaign.complete(ticket, macro=0.05, mechanism_result="inconclusive")
        self.campaign.close()
        lineage = self.campaign.snapshot["lineages"][lineage_id]
        followed = lineage["followed_up"]
        self.assertTrue(followed, "an inconclusive Child earns one linked follow-up probe")
        self.assertLess(
            lineage["layer_misses"].get(lineage["active_layer"] or "generator", 0),
            len(work_plan["tickets"]),
            "an inconclusive Child is not counted as a miss on its first appearance",
        )

    # -- Human control ----------------------------------------------------

    def test_only_a_human_opens_research_in_depth(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        snapshot = self.campaign.snapshot
        self.assertEqual(snapshot["campaign_status"], "research_in_depth")
        self.assertEqual(snapshot["lineages"][lineage_id]["state"], "research_in_depth")
        frozen = [
            item["state"]
            for key, item in snapshot["lineages"].items()
            if key != lineage_id and item["state"] != "discovery_screened"
        ]
        self.assertEqual(frozen, ["frozen_not_selected"])

    def frozen_lineage(self) -> str:
        return sorted(
            key
            for key, value in self.campaign.snapshot["lineages"].items()
            if value["state"] == "discovery_complete"
        )[0]

    def test_selection_needs_only_a_lineage_and_a_rationale(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.frozen_lineage()
        snapshot = campaign.apply_human_action(
            self.campaign.snapshot,
            {
                "action": "select_lineage",
                "selected_lineage": lineage_id,
                "selection_rationale": "it holds the cleanest attribution of the survivors",
            },
        )
        self.assertEqual(snapshot["campaign_status"], "research_in_depth")
        self.assertEqual(campaign.research_direction(snapshot), {"selected_lineage": lineage_id},
                         "the agent-visible direction is the lineage; a human steers rounds by injection")

    def test_selection_without_a_rationale_is_refused(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        with self.assertRaises(CampaignError) as raised:
            campaign.apply_human_action(
                self.campaign.snapshot,
                {"action": "select_lineage", "selected_lineage": self.frozen_lineage()},
            )
        self.assertIn("Selection Rationale", str(raised.exception))

    def test_the_selection_rationale_is_audit_only(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.frozen_lineage()
        snapshot = campaign.apply_human_action(
            self.campaign.snapshot,
            {
                "action": "select_lineage",
                "selected_lineage": lineage_id,
                "selection_rationale": "the acquisition stage still has visible headroom",
            },
        )
        self.assertTrue(snapshot["selection_rationale"]["recorded"])
        self.assertNotIn(
            "headroom",
            json.dumps(snapshot),
            "the rationale text belongs to the audit log, not the campaign snapshot",
        )
        self.assertNotIn("selection_rationale", campaign.research_direction(snapshot))

    def test_there_is_no_persistent_brief_or_must_preserve_list(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        with self.assertRaisesRegex(ProtocolError, "research_brief"):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "select_lineage", "selected_lineage": self.frozen_lineage(),
                "selection_rationale": "it leads on the three-seed mean",
                "research_brief": "concentrate on the acquisition stage"})
        self.campaign.enter_depth()
        with self.assertRaises(ProtocolError):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "revise_research_brief", "research_brief": None, "must_preserve": []})

    def test_guidance_changes_only_at_a_frozen_boundary(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        self.campaign.enter_depth()
        snapshot = self.campaign.snapshot
        snapshot["pending_anchor_selection"] = {"L01": {}}
        for action in (
            {"action": "adjust_budget", "budget_updates": {"deep_research_soft_round_budget": 5}},
        ):
            with self.assertRaises(CampaignError) as raised:
                campaign.apply_human_action(snapshot, action)
            self.assertIn("boundary", str(raised.exception))

    def test_round_injection_expires_after_one_round(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        self.campaign.open_epoch(2)
        self.campaign.run_baseline(lineage_id)
        self.campaign.snapshot = campaign.apply_human_action(
            self.campaign.snapshot,
            {"action": "round_injection", "injection_text": "try a scaffold-diversity probe"},
        )
        self.assertIsNotNone(self.campaign.snapshot["active_injection"])
        self.campaign.run_depth_round(lineage_id)
        self.assertIsNone(
            self.campaign.snapshot["active_injection"],
            "an injection is advisory for exactly one round",
        )

    def test_research_in_depth_never_stops_itself(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        self.campaign.open_epoch(2)
        self.campaign.run_baseline(lineage_id)
        for _round in range(3):
            self.campaign.run_depth_round(lineage_id)
            self.assertEqual(self.campaign.snapshot["campaign_status"], "research_in_depth")
        self.campaign.snapshot = campaign.apply_human_action(
            self.campaign.snapshot, {"action": "stop_research_in_depth"}
        )
        self.assertEqual(self.campaign.snapshot["campaign_status"], "awaiting_finetune_selection")
        self.assertEqual(self.campaign.snapshot["stage"], "research_in_depth")

    def test_saturation_is_a_warning_not_a_stop(self) -> None:
        snapshot = campaign.note_saturation(
            self.campaign.snapshot,
            {"status": "saturated", "reason": "three rounds produced no new mechanism family"},
        )
        self.assertIsNotNone(snapshot["saturation_notice"])
        self.assertEqual(snapshot["campaign_status"], "discovery")

    def test_a_human_may_turn_on_seed_concurrency_for_a_running_campaign(self) -> None:
        snapshot = self.campaign.snapshot
        self.assertNotIn("slot_seed_concurrency", snapshot["settings"])
        updated = campaign.apply_human_action(
            snapshot, {"action": "adjust_budget", "budget_updates": {"slot_seed_concurrency": 3}})
        self.assertEqual(updated["settings"]["slot_seed_concurrency"], 3)
        self.assertNotEqual(updated["settings_hash"], snapshot["settings_hash"])
        with self.assertRaises(CampaignError):
            campaign.apply_human_action(
                snapshot, {"action": "adjust_budget", "budget_updates": {"slot_seed_concurrency": 0}})

    def test_a_human_may_not_adjust_a_frozen_evaluation_rule(self) -> None:
        with self.assertRaises(CampaignError) as raised:
            campaign.apply_human_action(
                self.campaign.snapshot,
                {"action": "adjust_budget", "budget_updates": {"search_seeds": [0, 1, 2, 3]}},
            )
        self.assertIn("not human-adjustable", str(raised.exception))

    # -- Confirmation -----------------------------------------------------

    def test_confirmation_locks_the_campaign(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        self.campaign.open_epoch(2)
        self.campaign.run_baseline(lineage_id)
        self.campaign.run_depth_round(lineage_id)
        self.campaign.snapshot = campaign.apply_human_action(
            self.campaign.snapshot, {"action": "stop_research_in_depth"}
        )
        with self.assertRaisesRegex(CampaignError, "after Finetune is finished"):
            campaign.apply_human_action(self.campaign.snapshot, {
                "action": "nominate_final_node",
                "nominated_node": self.campaign.snapshot["lineages"][lineage_id]["anchor"]})
        self.campaign.enter_finetune()
        self.campaign.run_finetune()
        self.assertEqual(self.campaign.snapshot["campaign_status"], "awaiting_final_nomination")
        with self.assertRaisesRegex(CampaignError, "human must nominate"):
            self.campaign.plan()
        final = self.campaign.snapshot["lineages"][lineage_id]["anchor"]
        self.campaign.snapshot = campaign.apply_human_action(
            self.campaign.snapshot, {"action": "nominate_final_node", "nominated_node": final}
        )
        self.assertEqual(self.campaign.snapshot["campaign_status"], "confirmation_pending")
        work_plan = self.campaign.plan()
        self.assertEqual(
            work_plan["tickets"][0]["seeds"], self.campaign.snapshot["settings"]["confirmation_seeds"]
        )
        self.assertEqual(work_plan["tickets"][0]["stage"], "finetune")
        for ticket in work_plan["tickets"]:
            self.campaign.complete(
                ticket, macro=0.60, batch_size=2, seeds=ticket["seeds"], source=self.campaign.sources[final]
            )
        self.campaign.close()
        self.assertEqual(self.campaign.snapshot["campaign_status"], "complete")
        self.assertTrue(self.campaign.snapshot["locked"])
        self.assertEqual(self.campaign.snapshot["lineages"][lineage_id]["state"], "complete")
        with self.assertRaises(CampaignError):
            self.campaign.plan()

    def test_a_campaign_stopped_before_finetune_existed_still_reaches_confirmation(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        self.campaign.open_epoch(2)
        self.campaign.run_baseline(lineage_id)
        legacy = copy.deepcopy(self.campaign.snapshot)
        legacy["campaign_status"] = "confirmation_pending"
        final = legacy["lineages"][lineage_id]["anchor"]
        self.campaign.snapshot = campaign.apply_human_action(
            legacy, {"action": "nominate_final_node", "nominated_node": final})
        work_plan = self.campaign.plan()
        self.assertEqual((work_plan["tickets"][0]["stage"], work_plan["tickets"][0]["seeds"]),
                         ("research_in_depth", self.campaign.snapshot["settings"]["confirmation_seeds"]))

    # -- Slot invariance --------------------------------------------------

    def test_stage_decisions_do_not_depend_on_the_slot_count(self) -> None:
        outcomes = []
        for gpu_ids in ([0], [0, 1], [0, 1, 2, 3], list(range(8))):
            instance, handle = fixtures.temporary_campaign(assigned_gpu_ids=gpu_ids)
            self.addCleanup(handle.cleanup)
            instance.run_discovery()
            screen = instance.snapshot["discovery_screen"]
            outcomes.append(
                (
                    len(instance.snapshot["settings"]["assigned_gpu_ids"]),
                    [item["lineage_id"] for item in screen["finalists"]],
                )
            )
        finalists = {tuple(item[1]) for item in outcomes}
        self.assertEqual(len(finalists), 1, f"finalists changed with the slot count: {outcomes}")

    def test_shipped_settings_carry_the_specified_campaign_budget(self) -> None:
        path = Path(__file__).resolve().parents[1] / "config" / "campaign_settings.example.json"
        settings = campaign.normalize_settings(json.loads(path.read_text()))
        self.assertEqual(settings["discovery_lineage_budget"], 16)
        self.assertEqual(settings["discovery_top_k"], 8)
        self.assertEqual(settings["discovery_finalist_count"], 4)
        self.assertEqual(settings["discovery_improvement_budget"], 12)
        self.assertEqual(settings["discovery_improvement_wave_size"], 4)
        self.assertEqual(settings["finetune_wave_size"], 4)
        self.assertEqual(settings["finetune_max_children"], 24)
        self.assertFalse(campaign.is_legacy_settings(settings), "a new campaign carries no Development setting")
        self.assertEqual(settings["layer_consecutive_miss_limit"], 8)
        self.assertEqual(settings["search_seeds"], [0, 1, 2])
        self.assertEqual(len(settings["confirmation_seeds"]), 3)
        self.assertEqual(settings["oracle_budget_per_task"], 300)
        self.assertNotIn('recovery_attempt_limit', settings)
        self.assertNotIn('deep_research_default_role_weights', settings, 'Depth has no experiment-type mix')

    def test_legacy_recovery_setting_is_preserved_on_normalization(self) -> None:
        for limit in (0, 1, 2):
            with self.subTest(legacy_limit=limit):
                raw = fixtures.settings(recovery_attempt_limit=limit)
                before = copy.deepcopy(raw)
                frozen = campaign.normalize_settings(raw)
                self.assertEqual(raw, before)
                self.assertEqual(frozen['recovery_attempt_limit'], limit)
                self.assertEqual(campaign.normalize_settings(frozen), frozen)
                self.assertEqual(campaign.settings_hash(campaign.normalize_settings(frozen)), campaign.settings_hash(frozen))

    def test_a_frozen_experiment_type_mix_is_kept_and_ignored(self) -> None:
        # Frozen SPIRAL2 settings still carry the retired 50/25/25 prior; its hash must not move.
        weights = {'structural': 0.5, 'probe_or_ablation': 0.25, 'conservative': 0.25}
        frozen = campaign.normalize_settings(fixtures.settings(deep_research_default_role_weights=weights))
        self.assertEqual(frozen['deep_research_default_role_weights'], weights)
        self.assertEqual(campaign.settings_hash(campaign.normalize_settings(frozen)), campaign.settings_hash(frozen))
        # It no longer has to sum to one, because nothing reads it.
        campaign.normalize_settings(fixtures.settings(deep_research_default_role_weights=dict(weights, structural=0.9)))

    def legacy_settings(self) -> dict:
        """Settings as a campaign froze them while Development was still a stage."""
        raw = fixtures.settings()
        for name in ("discovery_finalist_count", "discovery_improvement_budget", "discovery_improvement_wave_size",
                     "finetune_wave_size", "finetune_max_children"):
            del raw[name]
        raw.update(development_survivor_count=2, development_wave_size=2, development_max_children_per_lineage=6,
                   suggestion_batch_size_by_stage={"discovery": 10, "development": 10,
                                                   "research_in_depth": {"agent_choice": [1, 2, 5, 10]}},
                   minimum_mean_effect_by_stage={"discovery": 0.001, "development": 0.001, "research_in_depth": 0.001})
        return raw

    def test_settings_frozen_with_a_development_stage_keep_their_hash(self) -> None:
        frozen = campaign.normalize_settings(self.legacy_settings())
        self.assertTrue(campaign.is_legacy_settings(frozen))
        self.assertNotIn("finetune_max_children", frozen, "nothing is added to settings frozen before the merge")
        self.assertEqual(campaign.normalize_settings(frozen), frozen)
        self.assertEqual(campaign.settings_hash(campaign.normalize_settings(frozen)), campaign.settings_hash(frozen))
        # Its derived timeouts keep the stages it was frozen with; Finetune shares the deep-research profile.
        self.assertEqual(sorted(frozen["task_timeout_seconds_by_stage"]),
                         ["confirmation", "development", "discovery", "research_in_depth"])
        snapshot = {"settings": frozen, "settings_hash": campaign.settings_hash(frozen),
                    "profile_epoch": {"epoch": 1, "suggestion_batch_size": 2, "baselined": True}}
        self.assertEqual(campaign.stage_profile(snapshot, "finetune")["task_timeout_seconds"],
                         campaign.stage_profile(snapshot, "research_in_depth")["task_timeout_seconds"])
        # Its Development budgets are what its Finetune reads.
        self.assertEqual(campaign.setting(frozen, "finetune_wave_size"), 2)
        self.assertEqual(campaign.setting(frozen, "finetune_max_children"), 6)
        self.assertEqual(campaign.setting(frozen, "discovery_finalist_count"), 2)

    def test_a_new_campaign_refuses_the_retired_development_settings(self) -> None:
        with self.assertRaisesRegex(CampaignError, "retired Development stage"):
            campaign.initial_snapshot(self.legacy_settings())

    def test_a_campaign_recorded_with_a_development_stage_enters_finetune(self) -> None:
        self.campaign.run_discovery()
        self.campaign.run_improvement()
        lineage_id = self.campaign.enter_depth()
        self.campaign.open_epoch(10)
        self.campaign.run_baseline(lineage_id)
        # Rewrite the record the way such a campaign left it: Development settings,
        # and a Development Blueprint already stored for the selected lineage.
        legacy = copy.deepcopy(self.campaign.snapshot)
        legacy["settings"] = campaign.normalize_settings({**self.legacy_settings(), "run_tag": legacy["run_tag"]})
        legacy["lineages"][lineage_id]["blueprint_version"] = 1
        self.campaign.snapshot = legacy
        self.campaign.ledger.store_blueprint(fixtures.blueprint(lineage_id))
        self.campaign.enter_finetune()
        self.assertEqual(self.campaign.snapshot["finetune"]["blueprint_floor"], 1)
        work_plan = self.campaign.plan()
        self.assertEqual(work_plan["tickets"][0]["kind"], "blueprint",
                         "the Development Blueprint decomposed another node; Finetune writes its own")
        with self.assertRaisesRegex(ProtocolError, "starts at version 2"):
            fixtures.agents.validate("blueprint", fixtures.blueprint(lineage_id), fixtures.agents.context_for(
                "blueprint", lineage_id=lineage_id, blueprint_version=None, blueprint_floor=1))
        self.campaign.bind_blueprint(work_plan["tickets"][0], version=2)
        self.campaign.close()
        self.assertEqual(len(self.campaign.plan()["tickets"]), 2, "the legacy wave size of 2 is the Finetune wave")


if __name__ == "__main__":
    unittest.main()
