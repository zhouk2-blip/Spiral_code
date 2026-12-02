"""One whole campaign, driven through the CLI adapter and the file handshake.

This is the only test that uses the production ``FileAdapter``, so it covers the
request-and-response cycle, resumption after a pending agent decision, and every
stage gate from Discovery to the hidden confirmation lock.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.protocol import graph_policy
from src.protocol.policy_core import (
    ProtocolError,
    agents,
    campaign,
    evidence,
    execution,
    read_json,
    write_json,
)
from tests import fixtures, hypothesis_fixtures as science


class EndToEndCampaignTest(unittest.TestCase):
    maxDiff = None

    def setUp(self, *, historical_contracts=True, **campaign_settings) -> None:
        self._handle = tempfile.TemporaryDirectory(prefix="haco-campaign-")
        self.addCleanup(self._handle.cleanup)
        self.repo = Path(self._handle.name)
        self.paths = graph_policy.Paths(self.repo, "campaign")
        settings = self.repo / "settings.json"
        settings.write_text(json.dumps(fixtures.settings(run_tag="campaign", **campaign_settings)))
        graph_policy.init_command(self.paths, settings)
        self.historical_contracts = historical_contracts
        if historical_contracts:
            # Replay the pre-adoption wire contracts used by the legacy campaign tests.
            snapshot = read_json(self.paths.snapshot)
            del snapshot['hypothesis_tree']
            del snapshot['discovery_design']
            write_json(self.paths.snapshot, snapshot)
        self.sources: dict[str, bytes] = {}
        self.serial = 0

    # -- the orchestrator's side of the handshake -------------------------

    def answer_requests(self) -> int:
        """Serve every unanswered agent request, as the orchestrator would."""
        served = 0
        for path in sorted((self.paths.root / "requests").glob("*.json")):
            request = read_json(path)
            if request['role'] not in {'curate', 'search_policy'}:
                continue
            target = Path(request["response_path"])
            if target.is_file():
                continue
            write_json(target, self.decide(request["role"], request["context"]))
            served += 1
        return served

    def decide(self, role: str, context: dict[str, Any]) -> dict[str, Any]:
        if role == "curate":
            nodes = [item["node_id"] for item in context.get("new_observations", [])]
            report = fixtures.curate_report("information-gain acquisition", node_ids=nodes)
            if (context.get('catalog') or {}).get('version'):
                report['catalog_review'] = {'reason': 'Synthetic fixture processing coverage.',
                    'coverage': {'nodes': {nid: {'status': 'inspected_unresolved',
                        'reason': 'Fixture measurements do not identify component contribution.',
                        'sources': ['policy/nodes/' + nid + '.json'], 'gaps': [{
                            'kind': 'new_experiment', 'question': 'What is the isolated fixture contribution?',
                            'next_action': 'Use a controlled synthetic comparison.'}]} for nid in nodes}}}
            return report
        if agents.selecting_anchor(role, context):
            # The Search Policy's other decision: the Anchor, over the frozen shortlist.
            return fixtures.anchor_decision()
        if role == "search_policy":
            anchor = self.deep_anchor(context)
            policy = fixtures.__dict__["Campaign"].depth_policy(self, anchor)
            if context.get("open_profile_epoch"):
                policy["oracle_suggestion_batch_size"] = 2
            return policy
        raise AssertionError(f"unexpected role {role}")

    def deep_anchor(self, context: dict[str, Any]) -> str:
        snapshot = graph_policy.load_snapshot(self.paths)
        return snapshot["lineages"][context["selected_lineage"]]["anchor"]

    def depth_policy(self, anchor: str) -> dict[str, Any]:
        return {
            "policy_summary": "probe whether calibrated variance limits the acquisition stage",
            "cited_evidence_node_ids": [anchor],
            "curate_findings_used": [],
            "portfolio": [
                {"kind": "improve", "parent_node_id": anchor,
                 "objective": "replace the acquisition rule with an information-gain criterion"},
                {"kind": "ablation", "parent_node_id": anchor, "ablation_basis": fixtures.ablation_basis(),
                 "objective": "remove the information-gain term to measure its contribution"},
            ],
            "allocation_rationale": "the acquisition change and the open contribution question fill both slots",
            "injection_disposition": {"status": "none_active", "reason": "no injection is active"},
        }

    def settle(self, call, *args: Any) -> Any:
        """Run one command, answering agent requests until it completes."""
        for _attempt in range(8):
            try:
                return call(self.paths, *args)
            except agents.PendingAgentDecision:
                self.assertTrue(self.answer_requests(), "a pending request was not served")
        raise AssertionError(f"{call.__name__} never settled")

    # -- the evaluator's side ---------------------------------------------

    def evaluate(self, slot: int, offset: float) -> None:
        reservation = read_json(self.paths.slots / f"slot-{slot}.ticket.json")
        ticket = reservation["ticket"]
        lineage = ticket["lineage_id"]
        if ticket["kind"] == "blueprint":
            blueprint = self.repo / "blueprint.json"
            write_json(blueprint, fixtures.blueprint(lineage))
            graph_policy.bind_blueprint_command(self.paths, ticket["ticket_id"], blueprint)
            return

        profile = reservation["stage_profile"]
        batch = profile["suggestion_batch_size"]
        layer = ticket.get("layer_id")
        observables = (f"{layer}_entropy",) if layer else ("acquisition_entropy",)
        if ticket["kind"] == "draft":
            proposal = self.repo / "idea.json"
            scientific = {}
            if not self.historical_contracts:
                request = read_json(Path(graph_policy.brief_command(self.paths, slot, 'idea')['brief']))
                scientific = {**science.idea(lineage), **science.contrast(request['context'])}
            write_json(proposal, {
                **scientific,
                "method_name": f"latent-method-{self.serial}",
                "method_thesis": "a distinct generative paradigm for sample-efficient search",
                "method_tags": {"paradigm": "bayesian-optimization", "representation": "selfies",
                                "proposal_mechanism": "latent-diffusion"},
                "differentiation": "differs from every other bound lineage in its proposal step",
                "first_improvement_direction": "calibrate the surrogate variance first"})
            graph_policy.bind_idea_command(self.paths, ticket["ticket_id"], proposal)
        if ticket["kind"] in graph_policy.INTENT_ROLE:
            intent_path = self.repo / "intent.json"
            intent = fixtures.intent(observables=observables, batch_size=batch)
            if self.historical_contracts and ticket.get('catalog_version'):
                from src.protocol.policy_core import catalog
                from src.protocol.policy_core.catalog import maintenance as catalog_maintenance
                release = catalog.CatalogStore(self.paths.root).load(ticket['catalog_version'])
                families = sorted(catalog_maintenance.active(release['families']))
                mechanisms = sorted(catalog_maintenance.active(release['mechanisms']))
                targets = ticket.get('mechanism_ids', [])
                known = bool(targets) and all(catalog.resolve_reference(release,m) for m in targets)
                intent['catalog_selection'] = {'choice': 'reuse' if known else ('new_mechanism' if families else 'new_family'),
                    'catalog_version':release['version'],'nearest_mechanism_ids':mechanisms[:1],
                    'nearest_family_ids':families[:1], 'family_ids':families[:1] or ['f-fixture'],
                    'reason':'Synthetic test identity admission; no scientific equivalence claim.',
                    'distinction':'Independent fixture intervention with explicit identity.',
                    'family_reason':'Empty fixture catalog requires an initial grouping.'}
            if not self.historical_contracts:
                ids = ticket.get('hypothesis_ids') or ['h-' + lineage]
                intent.update(science.design(ids))
                if ticket['kind'] in {'improve', 'ablation'}:
                    request = read_json(Path(graph_policy.brief_command(self.paths, slot, 'improve')['brief']))
                    contrast = science.contrast(request['context'])
                    if 'sibling_questions' in request['context']:
                        intent['design_comparison']['candidate_computation'] = ticket['question']
                        claim = dict(science.idea(lineage)['initial_hypothesis'],
                                     id='h-' + ticket['ticket_id'], parent_id=ids[0], question=ticket['question'])
                        intent.update(proposed_hypothesis=claim, hypothesis_ids=[*ids, claim['id']])
                    if contrast:
                        intent['design_comparison']['candidate_computation'] = (
                            'Keep the sampler fixed and select the candidate from the least visited neighborhood.')
                    intent.update(contrast)
                if ticket.get('continuation'):
                    intent['continuation'] = ticket['continuation']
                    intent['design_comparison']['candidate_computation'] = ticket['continuation']['change']
            write_json(intent_path, intent)
            graph_policy.bind_intent_command(self.paths, ticket["ticket_id"], intent_path)
            ticket = read_json(self.paths.slots / f"slot-{slot}.ticket.json")["ticket"]

        reused = graph_policy.reused_node(ticket)
        if reused:
            source = self.sources[reused]
        else:
            self.serial += 1
            source = f"import optimizer\nvariant={self.serial}\n".encode()
        epoch = reservation.get("profile_epoch")
        node_id = evidence.node_id_for(evidence.compute_code_hash(source, b"lock"), epoch)
        self.sources[node_id] = source
        intent = ticket.get("research_intent")
        if intent is None:
            intent = read_json(
                self.paths.ledger().nodes_dir / f"{reused}.json"
            )["research_intent"]
        # Analyze measures exactly what the bound intent pre-registered.
        observables = tuple(item["name"] for item in intent["activation_observables"])
        summaries = {
            seed: fixtures.summary(seed=seed, macro=offset + 0.01 * self.serial, batch_size=batch)
            for seed in ticket["seeds"]
        }
        self.publish(node_id, source, summaries)
        analysis_report = fixtures.analysis(node_id, observables=observables)
        if ticket.get('catalog_version') and ticket['kind'] in graph_policy.INTENT_ROLE:
            analysis_report['evidence_interpretation'] = science.layered_evidence(node_id)
        if not self.historical_contracts and ticket['stage'] != 'confirmation':
            analysis_report.update(science.implications(intent['hypothesis_ids']))
        result = execution.completed_result(
            ticket, source=source, dependency_lock=b"lock", research_intent=intent,
            replicas=[execution.replica_from_summary(
                summaries[seed], seed=seed, slot=slot, gpu_id=slot, profile=profile)
                for seed in ticket["seeds"]],
            analysis=None if ticket['stage'] == 'confirmation' else analysis_report, profile_epoch=epoch)
        path = self.repo / "result.json"
        write_json(path, result)
        graph_policy.record_command(self.paths, ticket["ticket_id"], path)

    def publish(self, node_id: str, source: bytes, summaries: dict[int, Any]) -> None:
        """Mirror what slot_finalize.sh publishes, so brief paths are real."""
        node_dir = self.repo / "runs" / "campaign" / "nodes" / node_id
        node_dir.mkdir(parents=True, exist_ok=True)
        (node_dir / "optimize.py").write_bytes(source)
        for seed, summary in summaries.items():
            seed_dir = node_dir / f"seed-{seed}"
            seed_dir.mkdir(exist_ok=True)
            write_json(seed_dir / "summary.json", summary)
            (seed_dir / "run.log").write_text(f"seed {seed} completed\n", encoding="utf-8")

    def run_rounds(self, limit: int, until: str | None = None) -> dict[str, Any]:
        closed: dict[str, Any] = {}
        for index in range(limit):
            try:
                work_plan = self.settle(graph_policy.plan_command)
            except ProtocolError as exc:
                self.fail(f"planning stopped: {exc}")
            for position, _ticket in enumerate(work_plan["tickets"]):
                slot = position % 2
                graph_policy.next_command(self.paths, slot)
                self.evaluate(slot, 0.30 + 0.03 * index)
            closed = self.settle(graph_policy.close_round_command)
            if until and closed["campaign_status"] == until:
                return closed
        return closed

    # -- the campaign ------------------------------------------------------

    def test_a_whole_campaign_reaches_a_locked_confirmation(self) -> None:
        closed = self.run_rounds(12, until="awaiting_human_selection")
        self.assertEqual(closed["campaign_status"], "awaiting_human_selection")

        dossiers = graph_policy.dossiers_command(self.paths)
        self.assertEqual(len(dossiers["dossiers"]), 2)
        self.assertEqual(len(dossiers["comparison"]), 2)
        lineage = dossiers["dossiers"][0]

        action = self.repo / "human.json"
        write_json(action, {"action": "select_lineage", "selected_lineage": lineage,
                            "selection_rationale": "it holds the cleanest attribution"})
        gate = graph_policy.human_command(self.paths, action)
        self.assertEqual(gate["campaign_status"], "research_in_depth")

        # The Agent opens the profile epoch, and the Anchor is re-baselined.
        self.run_rounds(1)
        snapshot = graph_policy.load_snapshot(self.paths)
        self.assertEqual(snapshot["profile_epoch"]["suggestion_batch_size"], 2)
        self.assertTrue(snapshot["profile_epoch"]["baselined"])
        history = snapshot["lineages"][lineage]["anchor_history"]
        self.assertIn(
            "profile_baseline",
            [entry["source"] for entry in history],
            "the re-baselined Anchor must leave an audit row",
        )
        baseline = next(entry for entry in history if entry["source"] == "profile_baseline")
        self.assertEqual(baseline["anchor"], snapshot["profile_epoch"]["baseline_node"])

        self.run_rounds(2)
        snapshot = graph_policy.load_snapshot(self.paths)
        self.assertEqual(snapshot["campaign_status"], "research_in_depth")

        write_json(action, {"action": "stop_research_in_depth"})
        gate = graph_policy.human_command(self.paths, action)
        self.assertEqual(gate["campaign_status"], "awaiting_finetune_selection")
        base = graph_policy.load_snapshot(self.paths)["lineages"][lineage]["anchor"]
        write_json(action, {"action": "select_finetune_node", "selected_node": base,
                            "selection_rationale": "the cleanest deep-research result, with headroom to refine"})
        gate = graph_policy.human_command(self.paths, action)
        self.assertEqual((gate["stage"], gate["campaign_status"]), ("finetune", "finetune"))
        self.assertEqual(gate["finetune"]["base_node"], base)

        # Finetune: the Blueprint round, then one wave per Layer, each closed by an Anchor selection.
        closed = self.run_rounds(8, until="awaiting_final_nomination")
        self.assertEqual(closed["campaign_status"], "awaiting_final_nomination")
        snapshot = graph_policy.load_snapshot(self.paths)
        self.assertEqual(snapshot["finetune"]["completion_reason"], "blueprint_complete")
        self.assertEqual(snapshot["lineages"][lineage]["layer_status"],
                         {"generator": "closed", "acquisition": "closed", "integration": "closed"})
        view = self.paths.ledger().view("campaign", snapshot)
        refined = [n for n in view["nodes"].values() if n["stage"] == "finetune"]
        self.assertEqual(len(refined), 6)
        self.assertTrue(all(n["profile_epoch"] == view["nodes"][base]["profile_epoch"] for n in refined))
        self.assertIn(base, {n["parent_id"] for n in refined}, "the first wave branches from the selected node")

        final = snapshot["lineages"][lineage]["anchor"]
        write_json(action, {"action": "nominate_final_node", "nominated_node": final})
        graph_policy.human_command(self.paths, action)

        work_plan = self.settle(graph_policy.plan_command)
        hidden = graph_policy.load_snapshot(self.paths)["settings"]["confirmation_seeds"]
        self.assertEqual(work_plan["tickets"][0]["seeds"], hidden)
        graph_policy.next_command(self.paths, 0)
        self.evaluate(0, 0.60)
        self.settle(graph_policy.close_round_command)

        snapshot = graph_policy.load_snapshot(self.paths)
        self.assertEqual(snapshot["campaign_status"], "complete")
        self.assertTrue(snapshot["locked"])
        report = graph_policy.confirm_command(self.paths)
        self.assertEqual(report["node_id"], final)
        self.assertEqual(sorted(int(seed) for seed in report["seed_results"]), hidden)
        self.assertTrue(report["locked"])

        with self.assertRaises(ProtocolError):
            graph_policy.plan_command(self.paths)

    def test_hidden_seeds_never_reach_a_search_view(self) -> None:
        self.run_rounds(3)
        hidden = set(graph_policy.load_snapshot(self.paths)["settings"]["confirmation_seeds"])
        view = self.paths.ledger().view("campaign", graph_policy.load_snapshot(self.paths))
        for node in view["nodes"].values():
            self.assertFalse(hidden & set(node["evaluations"]))
        for path in sorted((self.paths.root / "requests").glob("*.json")):
            self.assertFalse(hidden & set(_integers(read_json(path))))

    def test_the_selection_rationale_never_reaches_an_agent(self) -> None:
        """Audit-only means audit-only, including in the request documents."""
        secret = "the professor prefers the latent-diffusion family for the paper"
        self.run_rounds(12, until="awaiting_human_selection")
        lineage = graph_policy.dossiers_command(self.paths)["dossiers"][0]
        action = self.repo / "human.json"
        write_json(action, {"action": "select_lineage", "selected_lineage": lineage,
                            "selection_rationale": secret})
        graph_policy.human_command(self.paths, action)

        # It is kept in the human-action audit log, and only there.
        self.assertIn(secret, self.paths.human_actions.read_text(encoding="utf-8"))
        snapshot = graph_policy.load_snapshot(self.paths)
        self.assertTrue(snapshot["selection_rationale"]["recorded"])
        self.assertNotIn(secret, json.dumps(campaign.research_direction(snapshot)))

        self.run_rounds(2)
        readable = (
            sorted((self.paths.root / "requests").glob("*.json"))
            + sorted(self.paths.slots.glob("*.brief.json"))
            + sorted(self.paths.reports.glob("*.json"))
            + sorted(self.paths.shortlists.glob("*.json"))
            + [self.paths.snapshot, self.paths.events, self.paths.settings]
        )
        self.assertTrue(readable)
        for path in readable:
            if not path.is_file():
                continue
            self.assertNotIn(
                secret,
                path.read_text(encoding="utf-8"),
                f"{path.name} exposes the Selection Rationale to anything that reads it",
            )

    def anchor_requests(self) -> list[dict[str, Any]]:
        """Every request that asked the Search Policy for an Anchor selection."""
        requests = [read_json(path) for path in sorted((self.paths.root / "requests").glob("search_policy-*.json"))]
        return [request for request in requests if request["context"].get("mode") == "anchor_selection"]

    def test_the_anchor_selection_payload_matches_the_specified_fields(self) -> None:
        # The Discovery screen, then one free-improvement wave that produces Children.
        self.run_rounds(4)
        self.assertFalse(sorted((self.paths.root / "requests").glob("anchor_selector-*.json")),
                         "there is no separate Anchor Selector role")
        request = self.anchor_requests()[0]
        self.assertEqual((request["role"], request["payload_kind"]), ("search_policy", "anchor_decision"))
        context = request["context"]
        for field in ("current_anchor", "eligible_shortlist", "stage", "global_objective", "evidence_view"):
            self.assertIn(field, context, f"the selector payload is missing {field}")
        # Candidates and Mechanism Clusters come from the one evidence view, not duplicate copies.
        self.assertTrue(set(context["eligible_shortlist"]["candidates"]) <= set(context["evidence_view"]["nodes"]))
        self.assertTrue(context["evidence_view"]["clusters"])
        for retired in ("node_dossiers", "curate_view"):
            self.assertNotIn(retired, context)
        self.assertEqual(context["stage"], "discovery")
        self.assertIsNone(context["active_layer"], "no Layer governs a Discovery improvement wave")
        self.assertNotIn("selection_rationale", context)
        # An Anchor selection is not asked to plan: it carries no portfolio inputs.
        for planning in ("exploration_window", "execution_slot_count", "allowed_oracle_batches", "plan_obstacles"):
            self.assertNotIn(planning, context)

    def test_an_agent_may_not_invent_human_guidance(self) -> None:
        context = agents.context_for("search_policy", evidence_view={"nodes": {}, "clusters": {}})
        policy = {
            "policy_summary": "probe whether calibrated variance limits the acquisition stage",
            "cited_evidence_node_ids": [],
            "curate_findings_used": [],
            "portfolio": [{"kind": "improve", "role": "structural",
                           "parent_node_id": "n-000000000001",
                           "objective": "replace the acquisition rule with information gain"}],
            "allocation_rationale": "the single slot goes to the best supported question",
            "injection_disposition": {"status": "none_active", "reason": "no injection is active"},
            "optional_research_brief": "focus on scaffold diversity",
        }
        with self.assertRaises(ProtocolError):
            agents.validate("search_policy", policy, context)

    def test_the_round_report_answers_every_operational_question(self) -> None:
        """One field per question the specification requires a report to answer."""
        self.run_rounds(5)
        report = read_json(sorted(self.paths.reports.glob("round-*.json"))[-1])
        for field in (
            "nodes_and_replicas",        # which nodes and replicas ran
            "mechanisms_activated",      # which mechanisms activated
            "knowledge_only",            # which findings were Knowledge-only
            "refuted",
            "inconclusive",
            "shortlist_eligible",        # which nodes reached the shortlist
            "anchor_decisions",          # why the selector chose or rejected
            "curate_findings",           # which findings shaped the policy
            "ablations",                 # which probe ran
            "complexity",                # did complexity rise or fall
            "human_guidance",            # which lineage the human opened
            "round_injection",           # how an injection was used
            "slot_allocation",           # how slots were allocated
            "profile",                   # which oracle batch and timeouts applied
            "budgets_remaining",         # what budget remains
        ):
            self.assertIn(field, report, f"the report cannot answer about {field}")
        for label in (
            "search_mean_leader",
            "current_anchor",
            "human_selected_lineage",
            "human_nominated_final_node",
            "confirmation_result",
        ):
            self.assertIn(label, report["labels"], f"the report conflates the {label} label")
        guidance = report["human_guidance"]
        self.assertIn("selected_lineage", guidance)
        self.assertNotIn("research_brief_active", guidance)

    def test_an_invalid_selector_answer_falls_back_instead_of_stalling(self) -> None:
        """Specification 12.3: invalid output falls back; it does not block the round."""
        self.run_rounds(4)
        work_plan = self.settle(graph_policy.plan_command)
        for position, _ticket in enumerate(work_plan["tickets"]):
            graph_policy.next_command(self.paths, position % 2)
            self.evaluate(position % 2, 0.5)

        for _attempt in range(4):
            try:
                graph_policy.close_round_command(self.paths)
                break
            except agents.PendingAgentDecision:
                for path in sorted((self.paths.root / "requests").glob("*.json")):
                    request = read_json(path)
                    if request['role'] not in {'curate', 'search_policy'}:
                        continue
                    target = Path(request["response_path"])
                    if target.is_file():
                        continue
                    if agents.selecting_anchor(request["role"], request["context"]):
                        # A node that was never offered.
                        write_json(target, fixtures.anchor_decision(
                            action="select_anchor", selected_anchor="n-ffffffffffff"))
                    else:
                        write_json(target, self.decide(request["role"], request["context"]))
        else:
            self.fail("close-round never settled after an invalid selector answer")

        snapshot = graph_policy.load_snapshot(self.paths)
        self.assertIsNone(snapshot["pending_anchor_selection"], "the round closed")
        events = [json.loads(line) for line in
                  self.paths.events.read_text(encoding="utf-8").splitlines() if line.strip()]
        rejected = [item for item in events if item.get("event") == "anchor_decision_rejected"]
        self.assertTrue(rejected, "the rejection is recorded for audit")
        self.assertIn("outside the Eligible Shortlist", rejected[-1]["reason"])
        for lineage in snapshot["lineages"].values():
            for entry in lineage["anchor_history"]:
                if entry["round"] == snapshot["round"] - 1:
                    self.assertEqual(entry["source"], "fallback")

    def test_close_round_resumes_after_a_pending_decision(self) -> None:
        self.settle(graph_policy.plan_command)
        work_plan = read_json(sorted(self.paths.plans.glob("*.json"))[-1])
        for position, _ticket in enumerate(work_plan["tickets"]):
            graph_policy.next_command(self.paths, position % 2)
            self.evaluate(position % 2, 0.4)

        with self.assertRaises(agents.PendingAgentDecision):
            graph_policy.close_round_command(self.paths)
        self.answer_requests()
        # Curate is answered; the shortlist is frozen and committed.
        graph_policy.close_round_command(self.paths)
        snapshot = graph_policy.load_snapshot(self.paths)
        self.assertEqual(snapshot["round"], 1, "the Discovery screen closes without an Anchor selection")

    def test_every_per_ticket_role_gets_a_brief_it_can_act_on(self) -> None:
        """The brief must name the evidence and the paths the contracts promise."""
        self.settle(graph_policy.plan_command)
        graph_policy.next_command(self.paths, 0)

        idea = read_json(Path(graph_policy.brief_command(self.paths, 0, "idea")["brief"]))
        self.assertEqual(idea["role"], "idea")
        self.assertEqual(idea["payload_kind"], "method_proposal")
        self.assertIn("bound_methods", idea["context"])

        default = read_json(Path(graph_policy.brief_command(self.paths, 0)["brief"]))
        self.assertEqual(default["role"], "draft", "the role resolves from the ticket kind")
        self.assertEqual(
            default["stage_profile"]["suggestion_batch_size"],
            default["context"]["suggestion_batch_size"],
        )
        self.assertIn("nodes", default["context"]["evidence_view"])
        for key in ("worktree", "candidate_source", "curate_observations", "benchmark_contract"):
            self.assertIn(key, default["focus"]["artifacts"])
        self.assertTrue(Path(default["response_path"]).name.endswith("-draft.json"))

        with self.assertRaises(ProtocolError) as raised:
            graph_policy.brief_command(self.paths, 0, "curate")
        self.assertIn("not per ticket", str(raised.exception))

    def test_every_per_ticket_role_sees_the_curate_history(self) -> None:
        """Findings must reach the agents that plan the next experiment."""
        self.run_rounds(3)
        self.settle(graph_policy.plan_command)
        graph_policy.next_command(self.paths, 0)
        for role in ("idea", "draft", "improve", "debug", "blueprint"):
            brief = read_json(Path(graph_policy.brief_command(self.paths, 0, role)["brief"]))
            view = brief["context"]["evidence_view"]
            self.assertTrue(view["clusters"], f"{role} sees no Mechanism Cluster")
            index = brief['context']['evidence_index']
            self.assertTrue(index['known_node_ids'], f'{role} cannot retrieve Curate history')
            cluster = next(iter(view["clusters"].values()))
            for field in ('stable_definition', 'applicability_summary'):
                self.assertIn(field, cluster, f"{role} sees a truncated cluster")
            nid = index['known_node_ids'][0]
            observation = read_json(Path(index['observation_path_template'].format(node_id=nid)))
            for field in ("research_intent", "mechanism_result", "anchor_eligibility"):
                self.assertIn(field, observation)

    def reach_finetune(self) -> str:
        """Drive the campaign to an open Finetune on the baselined Anchor; returns the lineage."""
        self.run_rounds(12, until="awaiting_human_selection")
        lineage = graph_policy.dossiers_command(self.paths)["dossiers"][0]
        action = self.repo / "human.json"
        write_json(action, {"action": "select_lineage", "selected_lineage": lineage,
                            "selection_rationale": "it holds the cleanest attribution"})
        graph_policy.human_command(self.paths, action)
        self.run_rounds(1)  # the profile epoch and its Anchor baseline
        write_json(action, {"action": "stop_research_in_depth"})
        graph_policy.human_command(self.paths, action)
        base = graph_policy.load_snapshot(self.paths)["lineages"][lineage]["anchor"]
        write_json(action, {"action": "select_finetune_node", "selected_node": base,
                            "selection_rationale": "refine the baselined Anchor"})
        graph_policy.human_command(self.paths, action)
        return lineage

    def test_a_finetune_brief_carries_the_blueprint_and_active_layer(self) -> None:
        lineage = self.reach_finetune()
        base = graph_policy.load_snapshot(self.paths)["finetune"]["base_node"]
        work_plan = self.settle(graph_policy.plan_command)
        self.assertEqual([t["kind"] for t in work_plan["tickets"]], ["blueprint"])
        graph_policy.next_command(self.paths, 0)
        request = read_json(Path(graph_policy.brief_command(self.paths, 0)["brief"]))
        self.assertEqual(request["role"], "blueprint")
        self.assertEqual(request["context"]["finetune"], {"base_node": base, "current_anchor": base})
        self.assertEqual(request["context"]["planning_budget"]["remaining_children"], 6,
                         "Finetune plans inside its own budget, whatever the lineage spent before")
        self.assertEqual(request["focus"]["parent"]["node_id"], base, "the Blueprint decomposes the selected node")
        self.evaluate(0, 0.5)
        self.settle(graph_policy.close_round_command)

        self.settle(graph_policy.plan_command)
        graph_policy.next_command(self.paths, 0)
        brief = read_json(Path(graph_policy.brief_command(self.paths, 0)["brief"]))
        self.assertEqual((brief["ticket"]["stage"], brief["ticket"]["lineage_id"]), ("finetune", lineage))
        self.assertEqual(brief["ticket"]["parent_node_id"], base)
        self.assertFalse(brief["context"]["allow_method_replacement"], "Finetune refines; it does not replace the method")
        blueprint = brief["context"]["blueprint"]
        self.assertIsNotNone(blueprint, "an improve brief in Finetune carries the Blueprint")
        self.assertEqual(
            blueprint["development_order"], ["generator", "acquisition", "integration"]
        )
        self.assertEqual(brief["context"]["active_layer"], brief["ticket"]["layer_id"])
        layer = brief["focus"]["active_layer"]
        self.assertEqual(layer["layer_id"], brief["context"]["active_layer"])
        self.assertTrue(layer["frozen_interfaces"])
        self.assertTrue(layer["activation_observables"])

        # The wave closes with the Search Policy's Anchor selection, scoped to the active Layer.
        for position, _ticket in enumerate(graph_policy.load_snapshot(self.paths)["tickets"]):
            if position:
                graph_policy.next_command(self.paths, position % 2)
            self.evaluate(position % 2, 0.5)
        self.settle(graph_policy.close_round_command)
        selections = [request["context"] for request in self.anchor_requests()
                      if request["context"]["stage"] == "finetune"]
        self.assertEqual(len(selections), 1)
        self.assertEqual(selections[0]["active_layer"]["layer_id"], "generator")

    def test_an_improve_brief_carries_the_parent_evidence_and_its_paths(self) -> None:
        self.run_rounds(3)  # through the Discovery screen into the finalists' free improvement
        work_plan = self.settle(graph_policy.plan_command)
        self.assertEqual({t["kind"] for t in work_plan["tickets"]}, {"improve"},
                         "no Blueprint round stands before a finalist's improvement")
        graph_policy.next_command(self.paths, 0)
        brief = read_json(Path(graph_policy.brief_command(self.paths, 0)["brief"]))
        self.assertEqual(brief["role"], "improve")

        parent_ref = brief['focus']['parent']
        parent = brief['context']['evidence_view']['nodes'][parent_ref['node_id']]
        self.assertIsNotNone(parent, "an improve brief must show the node it inherits")
        self.assertEqual(len(parent["aggregate_score"]["seed_scores"]), 3)
        self.assertIsNotNone(parent["aggregate_score"]["macro_mean"])
        self.assertIn(parent["node_id"], brief["context"]["evidence_view"]["nodes"])

        self.assertTrue(brief['focus']['lineage_history_ids'])
        for nid in brief['focus']['siblings']:
            self.assertEqual(read_json(self.paths.root / 'nodes' / f'{nid}.json')['parent_id'], parent['node_id'])
        self.assertIsNone(brief["focus"]["active_layer"], "Discovery improvement is free of any Layer")
        self.assertIsNone(brief["context"]["blueprint"])
        self.assertEqual(brief["ticket"]["seeds"], [0, 1, 2])
        seeds = brief["focus"]["artifacts"]["parent_evaluations"]
        self.assertEqual([entry["seed"] for entry in seeds], ["0", "1", "2"])
        for entry in seeds:
            self.assertTrue(Path(entry["summary"]).is_file())

    def test_a_successful_node_without_analysis_is_refused(self) -> None:
        self.settle(graph_policy.plan_command)
        graph_policy.next_command(self.paths, 0)
        reservation = read_json(self.paths.slots / "slot-0.ticket.json")
        ticket = reservation["ticket"]
        proposal = self.repo / "idea.json"
        write_json(proposal, {
            "method_name": "latent-method-x",
            "method_thesis": "a distinct generative paradigm for sample-efficient search",
            "method_tags": {"paradigm": "bayesian-optimization", "representation": "selfies",
                            "proposal_mechanism": "latent-diffusion"},
            "differentiation": "differs from every other bound lineage in its proposal step",
            "first_improvement_direction": "calibrate the surrogate variance first"})
        graph_policy.bind_idea_command(self.paths, ticket["ticket_id"], proposal)
        intent_path = self.repo / "intent.json"
        write_json(intent_path, fixtures.intent())
        graph_policy.bind_intent_command(self.paths, ticket["ticket_id"], intent_path)

        result = execution.completed_result(
            ticket, source=b"import optimizer\n", dependency_lock=b"lock",
            research_intent=fixtures.intent(),
            replicas=[execution.replica_from_summary(
                fixtures.summary(seed=0, macro=0.4), seed=0, slot=0, gpu_id=0,
                profile=reservation["stage_profile"])],
            analysis=None)
        path = self.repo / "result.json"
        write_json(path, result)
        with self.assertRaises(ProtocolError) as raised:
            graph_policy.record_command(self.paths, ticket["ticket_id"], path)
        self.assertIn("no analysis", str(raised.exception))


def _integers(value: Any) -> list[int]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int):
        return [value]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _integers(child)]
    if isinstance(value, list):
        return [item for child in value for item in _integers(child)]
    return []


if __name__ == "__main__":
    unittest.main()
