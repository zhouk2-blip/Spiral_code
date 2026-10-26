"""Deterministic campaign fixtures shared by the module tests.

Fixtures assert through the four module interfaces — ``campaign``, ``evidence``,
``agents``, ``execution`` — and never through private helpers.
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.protocol.policy_core import agents, campaign, evidence, execution  # noqa: E402

TASKS = ("zaleplon_mpo", "deco_hop", "drd2_docking", "median_2", "sitagliptin_mpo")

#: A small campaign so a fixture reaches every gate quickly. The production
#: counts live in ``campaign_settings.example.json`` and are asserted separately.
SETTINGS: dict[str, Any] = {
    "run_tag": "fixture",
    "task_ids": list(TASKS),
    "discovery_lineage_budget": 4,
    "discovery_top_k": 3,
    "development_survivor_count": 2,
    "search_seeds": [0, 1, 2],
    "confirmation_seeds": [811, 907, 1051],
    "oracle_budget_per_task": 300,
    "assigned_gpu_ids": [0, 1],
    "development_wave_size": 2,
    "development_max_children_per_lineage": 6,
    "layer_consecutive_miss_limit": 8,
    "anchor_equivalence_margin": 0.01,
    "task_regression_margins": {task: 0.05 for task in TASKS},
    "minimum_mean_effect_by_stage": {
        "discovery": 0.001,
        "development": 0.001,
        "research_in_depth": 0.001,
    },
    "base_task_timeout_seconds": 3600,
    "prepare_timeout_seconds": 3600,
    "node_timeout_grace_seconds": 900,
}


def settings(**overrides: Any) -> dict[str, Any]:
    merged = copy.deepcopy(SETTINGS)
    merged.update(overrides)
    return merged


def intent(
    *,
    mechanism: str = "replace the acquisition with an information-gain criterion",
    batch_size: int = 10,
    observables: Sequence[str] = ("acquisition_entropy",),
    minimum_effect: float = 0.001,
    **overrides: Any,
) -> dict[str, Any]:
    payload = {
        "observed_bottleneck": "the parent revisits a narrow scaffold family after batch four",
        "approach": {
            "method_basis": (
                "The parent fits a Gaussian-process surrogate to the scored molecules "
                "and proposes whichever candidate the surrogate rates highest."
            ),
            "novelty": (
                "This node ranks candidates by how much they would teach the surrogate "
                "instead of how good the surrogate already thinks they are, which no "
                "sibling in this lineage has tried."
            ),
        },
        "mechanism": mechanism,
        "implementation_change": "score candidates by expected information gain before ranking",
        "oracle_suggestion_batch_size": batch_size,
        "activation_observables": [
            {
                "name": name,
                "expected_direction": "increase",
                "measurement": "shannon entropy of the accepted batch scaffold histogram",
            }
            for name in observables
        ],
        "expected_score_effect": {"direction": "increase", "minimum_mean_effect": minimum_effect},
        "falsifier": "scaffold entropy does not rise above the parent baseline on any seed",
        "applicability_conditions": ["only when the surrogate exposes calibrated variance"],
        "used_evidence_node_ids": [],
        "mechanism_signature": mechanism.split()[0] + "-acquisition",
        "literature_review": {
            "basis": "internal_evidence", "adoptions": [],
            "internal_evidence_reason": "This synthetic intervention is justified by internal fixture evidence only.",
            "status": "searched", "queries": ["synthetic fixture acquisition bottleneck"],
            "sources": [], "source_node_ids": [],
            "conclusion": "Synthetic fixture records an empty literature result; tests do not claim external scientific evidence.",
        },
    }
    payload.update(overrides)
    return payload


def literature_review():
    return {
        'status': 'searched', 'basis': 'literature', 'queries': ['fixture bottleneck primary source'],
        'source_node_ids': [], 'conclusion': 'This fixture adopts a source element and records its bounded adaptation.',
        'sources': [{'title': 'Primary source fixture', 'url': 'https://example.org/recipe',
            'finding': 'The source uses iterative proposals until convergence.',
            'applicability': 'A bounded adaptation tests this mechanism on the current Parent.'}],
        'adoptions': [{'source_url': 'https://example.org/recipe', 'borrowed_element': 'Iterative proposal convergence',
            'implementation_change': 'optimize.py proposal loop implements the iteration law.',
            'deviations': [{'paper_setting': 'run to convergence', 'adopted_setting': '20 iterations',
                            'reason': 'Initial bounded adaptation under the fixed compute budget.'}]}],
    }


def bottleneck_review(node_id):
    return {'review_id': 'review-fixture', 'path': '.slots/fixture/literature-review.json',
        'observed_bottleneck': {'summary': 'The proposal quality falls while diversity increases.',
            'evidence_node_ids': [node_id], 'metrics': ['macro_mean=0.55; diversity=0.9']},
        'queries': ['fixture proposal convergence primary source'], 'sources': literature_review()['sources'],
        'candidate_methods': [{'method': 'converged proposals', 'source_urls': ['https://example.org/recipe'],
            'required_elements': ['Iterate until the registered convergence criterion is reached.'],
            'portfolio_positions': [1]}]}


def ablation_basis(*evidence_node_ids):
    return {'question': 'Does the information-gain term carry the acquisition gain on this Parent?',
            'evidence_gap': 'No matched removal of the term exists on this Parent composition.',
            'decision_effect': 'A null removal drops the term from the next Anchor; a loss keeps it.',
            'evidence_node_ids': list(evidence_node_ids)}


def mechanism_change(relation='obstacle_intervention', *inherited):
    return {'relation': relation,
            'parent_mechanism': 'Temperature-scaled proposals drawn independently for each batch slot.',
            'child_mechanism': 'A determinantal batch selector that rejects correlated proposals.',
            'distinction': 'It changes how a batch is chosen, not the proposal temperature or any other number.',
            'inherited_capabilities': [{'capability': 'Calibrated proposal scores', 'evidence_node_ids': [node]}
                                       for node in inherited]}


def analysis(node_id: str, *, result: str = "confirmed", observables: Sequence[str] = ("acquisition_entropy",)) -> dict[str, Any]:
    return {
        "node_id": node_id,
        "mechanism_result": result,
        "observable_measurements": [
            {
                "name": name,
                "observed_direction": "increase" if result == "confirmed" else "unchanged",
                "value": 2.4 if result == "confirmed" else 1.1,
                "parent_value": 1.1,
            }
            for name in observables
        ],
        "finding_summary": {
            "headline": "Information-gain acquisition raised batch entropy without moving score",
            "results": (
                "Batch entropy rose against the Parent on every seed, and the "
                "three-seed mean score did not separate from it."
            ),
            "insights": (
                "Acquisition diversity is not what limits this lineage, so the next "
                "experiment should look at the generator rather than the ranker."
            ),
        },
        "implementation_receipt": "acquisition.py line 88 logs the information-gain branch on every batch",
        "falsifier_status": "not_triggered" if result == "confirmed" else "triggered",
        "possible_failure_causes": [] if result == "confirmed" else ["the branch never executed"],
        "applicability_conditions": ["only when the surrogate exposes calibrated variance"],
        "mechanism_signature": "information-gain-acquisition",
        "retained_mechanisms": ["information-gain-acquisition"],
    }


#: Molecules a digest fixture shows, so a test can quote them legitimately.
CITABLE_SMILES = ("Clc1cc(N2CCNCC2)c2cc1-2", "CCC(C)(C)Br", "C=CC=C=NC(CC)=C(NO)C")


def molecular_digest(task: str = "drd2_docking") -> dict[str, Any]:
    return {
        "tasks": [
            {
                "task": task,
                "seeds": ["0"],
                "molecules_read": 3,
                "best_molecules": [
                    {"smiles": CITABLE_SMILES[0], "score": 0.04, "evaluation": 93}
                ],
                "worst_molecules": [
                    {"smiles": CITABLE_SMILES[2], "score": 0.001, "evaluation": 205}
                ],
                "final_molecules": [],
                "initial_molecules": [
                    {"smiles": CITABLE_SMILES[1], "score": 0.003, "evaluation": 1}
                ],
                "string_level_counters": {"ring_closure_rate": 0.29},
            }
        ],
        "tasks_without_trajectories": [],
    }


def molecular_report(node_id: str, **overrides: Any) -> dict[str, Any]:
    report = {
        "node_id": node_id,
        "headline": "Acyclic allene-rich molecules with almost no aromatic content",
        "overall_character": (
            "The optimizer proposes long acyclic chains carrying cumulated double "
            "bonds, while its own best molecules are small aromatic amines."
        ),
        "chemistry_quality": {
            "ring_systems": "sparse",
            "aromaticity": "absent",
            "synthetic_plausibility": "implausible",
            "drug_likeness": "weak",
            "structural_diversity": "narrow",
        },
        "per_task": [
            {
                "task": "drd2_docking",
                "generated_character": (
                    "Mostly acyclic chains of forty to ninety characters carrying "
                    "cumulated double bonds and no ring closure."
                ),
                "score_gradient_reading": (
                    "The highest-scoring molecule is a small chlorinated aromatic "
                    "carrying a piperazine; the lowest are open chains."
                ),
                "missing_features": ["fused aromatic ring systems", "basic amine centres"],
                "liabilities": ["cumulated double bonds a chemist would reject"],
                "cited_smiles": [CITABLE_SMILES[0], CITABLE_SMILES[2]],
            }
        ],
        "transferable_gaps": [
            {
                "gap": "the generator emits almost no closed ring systems",
                "evidence": (
                    "Ring closure appears in under a third of proposals, while the "
                    "best-scoring molecules all carry rings."
                ),
                "generator_implication": (
                    "A proposal step that cannot close rings cannot reach the "
                    "chemistry its own reward signal prefers."
                ),
            }
        ],
    }
    report.update(overrides)
    return report


def summary(
    *, seed: int, macro: float, batch_size: int = 10, status: str = "ok", per_task: Mapping[str, float] | None = None
) -> dict[str, Any]:
    scores = dict(per_task or {task: macro for task in TASKS})
    return {
        "status": status,
        "seed": seed,
        "budget_per_task": 300,
        "suggestion_batch_size": batch_size,
        "initial_evaluations": 10,
        "total_oracle_evaluations": 300 * len(TASKS),
        "val_score": macro,
        "wall_seconds": 1200.0,
        "tasks": [
            {"task": task, "oracle_calls": 300, "final_top1": scores[task]} for task in TASKS
        ],
    }


def evaluator_summary(*, seed, macro=.4, batch_size=10, status='ok'):
    """Schema-valid evaluator output for tests that exercise the real assembler."""
    from src.evaluator.evaluation_contract import CandidateEvaluationResult, ObjectiveResult, STANDARD_BENCHMARK_SUITE
    objectives = []
    for task in TASKS:
        if status == 'ok':
            objective = ObjectiveResult.success(task=task, seed=seed, oracle_calls=300,
                initial_top1=0.0, final_top1=macro, auc=macro,
                accepted_attempts=290, invalid_attempts=0, duplicate_attempts=0,
                budget_full_attempts=0, oracle_seconds=1.0, wall_seconds=2.0,
                trajectory=f'trajectories/{task}.jsonl')
        else:
            objective = ObjectiveResult.failure(status=status, error_kind='fixture_failure',
                error='Synthetic execution failure.', task=task, seed=seed, oracle_calls=17,
                wall_seconds=2.0, trajectory=f'trajectories/{task}.jsonl')
        objectives.append(objective)
    return CandidateEvaluationResult.from_objectives(suite=STANDARD_BENCHMARK_SUITE,
        standard=True, seed=seed, budget_per_task=300, initial_evaluations=10,
        suggestion_batch_size=batch_size, objectives=objectives, wall_seconds=12.0).to_dict()


def stage_profile(snapshot: Mapping[str, Any], stage: str, batch_size: int = 10) -> dict[str, Any]:
    return campaign.stage_profile(snapshot, stage, batch_size=batch_size)


class FakeAdapter:
    """Deterministic agent adapter: answers each role from a preset decision."""

    name = "fake"

    def __init__(self, responses: Mapping[str, Any] | None = None) -> None:
        self._responses: dict[str, Any] = dict(responses or {})

    def set(self, role: str, decision: Any) -> None:
        self._responses[role] = decision

    def __call__(self, role: str, context: Mapping[str, Any]) -> dict[str, Any]:
        decision = self._responses.get(role)
        if callable(decision):
            decision = decision(context)
        if not isinstance(decision, Mapping):
            raise agents.PendingAgentDecision(role, Path(f"fake:{role}"), Path(f"fake:{role}"))
        return copy.deepcopy(dict(decision))


class Campaign:
    """One in-memory campaign driven through the public module interfaces."""

    def __init__(self, root: Path, run_tag: str = "fixture", **overrides: Any) -> None:
        self.root = Path(root)
        self.run_tag = run_tag
        self.snapshot = campaign.initial_snapshot(settings(run_tag=run_tag, **overrides))
        self.policy_root = self.root / "runs" / run_tag / "policy"
        self.ledger = evidence.Ledger(self.policy_root)
        self.adapter = FakeAdapter()
        self.serial = 0
        self.sources: dict[str, bytes] = {}

    # -- planning ---------------------------------------------------------

    def view(self, scope: str = "campaign") -> dict[str, Any]:
        return self.ledger.view(scope, self.snapshot)

    def plan(self, agent_decision: Mapping[str, Any] | None = None) -> dict[str, Any]:
        work_plan = campaign.plan(self.snapshot, self.view(), agent_decision)
        self.snapshot = campaign.register_plan(self.snapshot, work_plan)
        return work_plan

    def tickets(self) -> list[dict[str, Any]]:
        return [
            ticket
            for ticket in self.snapshot["tickets"].values()
            if ticket["status"] == "pending"
        ]

    # -- execution --------------------------------------------------------

    def complete(
        self,
        ticket: Mapping[str, Any],
        *,
        macro: float = 0.40,
        mechanism_result: str = "confirmed",
        status: str = "ok",
        seeds: Sequence[int] | None = None,
        per_task: Mapping[str, float] | None = None,
        batch_size: int = 10,
        source: bytes | None = None,
        role: str | None = None,
        compliant: bool = True,
    ) -> str:
        """Record one ticket's replicas and analysis exactly as production does."""
        target = ticket.get("node_id")
        if source is None and target and target in self.sources:
            # A replication or baseline ticket re-runs the same Code Hash.
            body = self.sources[target]
        elif source is None:
            self.serial += 1
            body = f"import optimizer\nmechanism = {self.serial}\n".encode()
        else:
            body = source
        profile = stage_profile(self.snapshot, ticket["stage"], batch_size)
        replicas = []
        for index, seed in enumerate(seeds if seeds is not None else ticket["seeds"]):
            payload = summary(
                seed=seed, macro=macro, batch_size=batch_size, status=status, per_task=per_task
            )
            if not compliant:
                payload["total_oracle_evaluations"] = 1
            replicas.append(
                execution.replica_from_summary(
                    payload, seed=seed, slot=index % 2, gpu_id=index % 2, profile=profile
                )
            )
        epoch = (self.snapshot.get("profile_epoch") or {}).get("epoch")
        node_id = evidence.node_id_for(evidence.compute_code_hash(body, b"numpy==1.26.4"), epoch)
        result = execution.completed_result(
            ticket,
            source=body,
            dependency_lock=b"numpy==1.26.4",
            research_intent=ticket.get("research_intent") or intent(batch_size=batch_size),
            replicas=replicas,
            analysis=analysis(node_id, result=mechanism_result) if status == "ok" else None,
            profile_epoch=epoch,
        )
        if role is not None:
            result["role"] = role
        recorded = self.ledger.record(result, self.snapshot)
        self.sources[recorded] = body
        node = self.node(recorded)
        all_seeds = sorted({int(item["seed"]) for item in replicas})
        self.snapshot = campaign.complete_ticket(
            self.snapshot,
            ticket["ticket_id"],
            recorded,
            str(node["execution_status"]),
            completed_seeds=self.ledger.successful_seeds(recorded, all_seeds),
        )
        return recorded

    def node(self, node_id: str) -> dict[str, Any]:
        return json.loads((self.ledger.nodes_dir / f"{node_id}.json").read_text())

    # -- closing ----------------------------------------------------------

    def publish_snapshot(self) -> Path:
        """Write the snapshot where the viewer and the CLI both expect it."""
        from src.protocol.policy_core import write_json

        path = self.policy_root / "snapshot.json"
        write_json(path, self.snapshot)
        return path

    def close(self, decision: Mapping[str, Any] | None = None) -> dict[str, Any]:
        results = [
            {
                "ticket_id": ticket["ticket_id"],
                "node_id": ticket["node_id"],
                "lineage_id": ticket["lineage_id"],
                "seeds": ticket["seeds"],
                "completed_seeds": ticket.get("completed_seeds") or [],
            }
            for ticket in self.snapshot["tickets"].values()
            if ticket.get("status") == "completed" and ticket.get("node_id")
        ]
        view = self.view()
        self.snapshot = campaign.close_round(self.snapshot, results, None, evidence_view=view)
        pending = self.snapshot.get("pending_anchor_selection")
        if not pending:
            return self.snapshot
        self.snapshot = campaign.close_round(
            self.snapshot, results, decision or _keep_decision(), evidence_view=view
        )
        return self.snapshot

    def run_discovery(self) -> None:
        """Drive Discovery to its Top-K screen with successful pairs."""
        base = 0.30
        for _guard in range(8):
            if self.snapshot["stage"] != "discovery":
                break
            work_plan = self.plan()
            for index, ticket in enumerate(work_plan["tickets"]):
                if ticket["kind"] == "draft":
                    self.bind_proposal(ticket)
                self.complete(ticket, macro=base + 0.02 * index)
            self.close()
            base += 0.05

    def bind_blueprint(self, ticket: Mapping[str, Any], **overrides: Any) -> dict[str, Any]:
        """Attach a validated Layer Blueprint exactly as the CLI adapter does."""
        lineage_id = str(ticket["lineage_id"])
        lineage = self.snapshot["lineages"][lineage_id]
        payload = blueprint(lineage_id, **overrides)
        agents.validate(
            "blueprint",
            payload,
            agents.context_for(
                "blueprint",
                lineage_id=lineage_id,
                blueprint_version=lineage.get("blueprint_version"),
            ),
        )
        previous = self.view()["blueprints"].get(lineage_id)
        carried, _waves = campaign.carry_layer_progress(lineage, payload, previous)
        campaign.validate_blueprint(
            payload,
            self.snapshot["settings"],
            previous=previous,
            spent_waves=sum((lineage.get("layer_waves") or {}).values()),
            closed_layers=[k for k, state in carried.items() if state in {"closed", "exhausted"}],
        )
        self.snapshot = campaign.apply_blueprint(self.snapshot, lineage_id, payload, previous)
        self.ledger.store_blueprint(payload)
        self.snapshot["tickets"][ticket["ticket_id"]]["status"] = "completed"
        return payload

    def run_development(self, *, macro_start: float = 0.50) -> None:
        """Drive Development until every survivor lineage is frozen."""
        macro = macro_start
        for _guard in range(20):
            if self.snapshot["campaign_status"] != "development":
                break
            work_plan = self.plan()
            for index, ticket in enumerate(work_plan["tickets"]):
                if ticket["kind"] == "blueprint":
                    self.bind_blueprint(ticket)
                else:
                    self.complete(ticket, macro=macro + 0.01 * index)
            self.close()
            macro += 0.02

    def enter_depth(self, lineage_id: str | None = None) -> str:
        """Apply the human gate and return the selected lineage."""
        if lineage_id is None:
            lineage_id = sorted(
                key
                for key, value in self.snapshot["lineages"].items()
                if value["state"] == "development_complete"
            )[0]
        action: dict[str, Any] = {
            "action": "select_lineage",
            "selected_lineage": lineage_id,
            "selection_rationale": "it holds the cleanest attribution of the four survivors",
        }
        self.snapshot = campaign.apply_human_action(self.snapshot, action)
        return lineage_id

    def open_epoch(self, batch_size: int) -> dict[str, Any]:
        self.snapshot = campaign.open_profile_epoch(
            self.snapshot,
            batch_size,
            rationale="the fixture opens one frozen profile epoch for deep research",
        )
        return self.snapshot["profile_epoch"]

    def run_baseline(self, lineage_id: str, *, macro: float = 0.58) -> str:
        """Re-baseline the selected Anchor under the frozen C-stage profile."""
        batch = int(self.snapshot["profile_epoch"]["suggestion_batch_size"])
        previous = self.snapshot["lineages"][lineage_id]["anchor"]
        work_plan = self.plan()
        node_id = ""
        for ticket in work_plan["tickets"]:
            node_id = self.complete(
                ticket, macro=macro, batch_size=batch, source=self.sources[previous]
            )
            self.snapshot = campaign.rebaseline_anchor(self.snapshot, lineage_id, node_id)
        self.close()
        return node_id

    def depth_policy(self, anchor: str, **overrides: Any) -> dict[str, Any]:
        payload = {
            "policy_summary": "probe whether calibrated variance limits the acquisition stage here",
            "cited_evidence_node_ids": [anchor],
            "curate_findings_used": [],
            "portfolio": [
                {
                    "kind": "improve",
                    "parent_node_id": anchor,
                    "objective": "replace the acquisition rule with an information-gain criterion",
                },
                {
                    "kind": "ablation",
                    "parent_node_id": anchor,
                    "objective": "remove the information-gain term to measure its contribution",
                    "ablation_basis": ablation_basis(),
                },
            ],
            "allocation_rationale": "the acquisition change and the open contribution question fill both slots",
            "injection_disposition": {"status": "none_active", "reason": "no injection is active"},
        }
        payload.update(overrides)
        return payload

    def run_depth_round(self, lineage_id: str, *, macro: float = 0.62) -> dict[str, Any]:
        anchor = self.snapshot["lineages"][lineage_id]["anchor"]
        batch = int(self.snapshot["profile_epoch"]["suggestion_batch_size"])
        work_plan = self.plan(self.depth_policy(anchor))
        for index, ticket in enumerate(work_plan["tickets"]):
            self.complete(
                ticket,
                macro=macro + 0.01 * index,
                batch_size=batch,
                role="ablation" if ticket["kind"] == "ablation" else None,
            )
        return self.close()

    def bind_proposal(self, ticket: Mapping[str, Any]) -> None:
        lineage = self.snapshot["lineages"][ticket["lineage_id"]]
        lineage["method_proposal"] = {
            "method_name": f"method-{ticket['lineage_id']}",
            "method_thesis": "a distinct generative paradigm for sample-efficient molecular search",
            "method_tags": {
                "paradigm": "bayesian-optimization",
                "representation": "selfies",
                "proposal_mechanism": "latent-diffusion",
            },
            "differentiation": "differs from the retrieval lineage by generating de novo",
            "first_improvement_direction": "calibrate the surrogate variance before acquisition",
            "references": [
                {
                    "kind": "paper",
                    "citation": f"The published method behind lineage {ticket['lineage_id']}.",
                    "url": "https://example.invalid/method",
                },
                {
                    "kind": "repository",
                    "citation": "The authors' reference implementation.",
                    "url": None,
                },
            ],
        }


def _keep_decision() -> dict[str, Any]:
    return {
        "action": "abstain",
        "selected_anchor": None,
        "rationale": "the fixture defers to the deterministic mean-first fallback rule",
        "retained_confirmed_mechanisms": [],
        "clean_attribution": True,
        "next_scope_compatibility": "compatible with the next layer",
        "remaining_headroom": "headroom remains in the acquisition layer",
        "curate_findings_used": [],
        "complexity_risk": "low",
        "enabled_next_questions": ["does calibrated variance change the accepted batch"],
        "rejected_candidates": [],
        "uncertainty": "seed variance is not yet separated from mechanism effect",
        "injection_disposition": {"status": "none_active", "reason": "no injection is active"},
    }


def anchor_decision(**overrides: Any) -> dict[str, Any]:
    payload = _keep_decision()
    payload.update(overrides)
    return payload


def window_decision(evidence_node_id: str, **overrides: Any) -> dict[str, Any]:
    """A window-boundary decision that separates observed facts from hypotheses."""
    payload = anchor_decision(selection_evidence={
        "observed_facts": ["The complete three-seed panel is task-safe against the formal Anchor."],
        "unverified_hypotheses": ["A narrower proposal temperature may reduce the remaining correlation."],
        "evidence_node_ids": [evidence_node_id]})
    payload.update(overrides)
    return payload


def blueprint(lineage_id: str, *, version: int = 1, **overrides: Any) -> dict[str, Any]:
    def layer(layer_id: str, kind: str, upstream: Sequence[str]) -> dict[str, Any]:
        return {
            "layer_id": layer_id,
            "layer_kind": kind,
            "role_in_method": f"the {layer_id} stage of this method's end-to-end workflow",
            "inputs": ["observations"],
            "outputs": ["candidates"],
            "upstream_dependencies": list(upstream),
            "downstream_consumers": [],
            "frozen_interfaces": [f"{layer_id} returns a ranked candidate list"],
            "open_mechanisms": [f"how {layer_id} weights uncertainty"],
            "research_questions": [f"does {layer_id} limit sample efficiency here"],
            "activation_observables": [f"{layer_id}_entropy"],
            "entry_rule": "open once the upstream layer closes",
            "exit_rule": "close when two waves produce no promotion",
            "required": True,
        }

    payload = {
        "lineage_id": lineage_id,
        "blueprint_version": version,
        "method_thesis": "a latent generative proposal loop steered by a calibrated surrogate",
        "workflow_inputs": ["unlabeled corpus"],
        "workflow_outputs": ["accepted proposals"],
        "workflow_layers": [
            layer("generator", "component", []),
            layer("acquisition", "component", ["generator"]),
            layer("integration", "integration_and_ablation", ["acquisition"]),
        ],
        "dependency_edges": [["generator", "acquisition"], ["acquisition", "integration"]],
        "development_order": ["generator", "acquisition", "integration"],
        "planned_waves_by_layer": {"generator": 1, "acquisition": 1, "integration": 1},
    }
    payload.update(overrides)
    return payload


def curate_report(
    *definitions: str, saturation: str = "open", node_ids: Sequence[str] | None = None
) -> dict[str, Any]:
    members = list(node_ids or [])
    return {
        "cluster_updates": [
            {
                "cluster_id": evidence.cluster_id_for(definition),
                "stable_definition": definition,
                "node_ids": members if index == 0 else [],
                "summary_append": f"this round added one attempt at {definition}",
                "applicability_summary": ["requires calibrated surrogate variance"],
            }
            for index, definition in enumerate(definitions)
        ],
        "saturation": {"status": saturation, "reason": "the fixture reports a stable evidence state"},
    }


def temporary_campaign(**overrides: Any) -> tuple[Campaign, tempfile.TemporaryDirectory[str]]:
    handle = tempfile.TemporaryDirectory(prefix="haco-fixture-")
    return Campaign(Path(handle.name), **overrides), handle
