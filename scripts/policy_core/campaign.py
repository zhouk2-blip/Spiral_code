"""Research Graph Protocol: settings, campaign state machine, and selection.

This module owns everything deterministic about the campaign — the frozen
settings artifact, the A/B/C state machine, stage quotas, ticket planning,
the Eligible Shortlist, Anchor validation and fallback, Layer counters, and
the human-only transitions. It prescribes no scientific direction: hypotheses,
portfolios, and Anchor judgement arrive as validated agent decisions.

All functions are pure over plain JSON-serialisable snapshots. Persistence is
the caller's responsibility, which keeps replay and fixture tests exact.
"""
from __future__ import annotations

import copy
from typing import Any, Mapping, Sequence

from . import ProtocolError, canonical_hash, finite_float, utc_now, validate_payload
from . import exploration

SNAPSHOT_VERSION = 3
#: A Research-in-Depth candidate may trail the formal Anchor's mean by this much.
DEPTH_SCORE_TOLERANCE = 0.03
#: Identity of the window-boundary selection contract. A frozen shortlist or
#: pending selection without it belongs to the retired two-Anchor/potential
#: protocol and can no longer change the campaign's Anchor.
DEPTH_SELECTION_CONTRACT = 'depth-single-pool-v1'
RETIRED_SELECTION = ('the two-Anchor trial and potential-candidate selection protocol is retired; '
                     'Research in Depth selects one formal Anchor only at an ended exploration window')

STAGES = ("discovery", "development", "research_in_depth", "confirmation")
#: Values the Campaign module computes; they are never supplied by a launcher.
DERIVED_SETTINGS = (
    "execution_slot_count",
    "task_timeout_seconds_by_stage",
    "node_timeout_seconds_by_stage",
)
LINEAGE_STATES = (
    "discovery_active",
    "discovery_screened",
    "development_active",
    "development_complete",
    "frozen_not_selected",
    "research_in_depth",
    "confirmation_pending",
    "complete",
    "nonviable",
)
CAMPAIGN_STATUSES = (
    "discovery",
    "development",
    "awaiting_human_selection",
    "research_in_depth",
    "confirmation_pending",
    "complete",
)
TERMINAL_TICKET_STATES = frozenset({"completed", "failed", "cancelled"})

_SETTING_DEFAULTS: dict[str, Any] = {
    "discovery_lineage_budget": 16,
    "discovery_top_k": 8,
    "development_survivor_count": 4,
    "suggestion_batch_size_by_stage": {
        "discovery": 10,
        "development": 10,
        "research_in_depth": {"agent_choice": [1, 2, 5, 10]},
    },
    "slot_cpu_cores": 6,
    "slot_memory_mb": 16000,
    "slot_gpu_count": 1,
    "slot_resource_enforcement": "slurm-exclusive-exact",
    "development_wave_size": 4,
    "development_max_children_per_lineage": 24,
    "layer_consecutive_miss_limit": 8,
    "research_in_depth_timeout_multiplier": 2.0,
    "deep_research_default_role_weights": {
        "structural": 0.50,
        "probe_or_ablation": 0.25,
        "conservative": 0.25,
    },
    "deep_research_soft_round_budget": None,
    "degenerate_task_ids": [],
}


class CampaignError(ProtocolError):
    """Raised when a campaign transition, quota, or decision is invalid."""


def _checked(kind: str, payload: Mapping[str, Any], label: str) -> dict[str, Any]:
    """Validate a payload and report the failure as one campaign error.

    Bootstrap and the CLI both surface a single error type, so a missing launch
    setting names the exact field rather than leaking a schema exception.
    """
    try:
        return validate_payload(kind, dict(payload), label=label)
    except ProtocolError as exc:
        raise CampaignError(str(exc)) from exc


# --------------------------------------------------------------------------
# Campaign settings
# --------------------------------------------------------------------------


def normalize_settings(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the campaign settings artifact and freeze its derived profile.

    A production campaign cannot start until every ``supplied`` or
    ``calibrated`` value is present; the precise missing field is named so a
    bootstrap failure is actionable.

    An explicitly supplied legacy ``recovery_attempt_limit`` is retained for
    frozen settings/hash compatibility, but no longer controls campaign policy.
    """
    if not isinstance(raw, Mapping):
        raise CampaignError("campaign settings must be a JSON object")
    settings: dict[str, Any] = copy.deepcopy(_SETTING_DEFAULTS)
    settings.update({key: copy.deepcopy(value) for key, value in raw.items()})
    # Derived values are recomputed here, so a frozen settings dict re-normalizes.
    for derived in DERIVED_SETTINGS:
        settings.pop(derived, None)
    _checked("campaign_settings", settings, "campaign settings")

    seeds = list(settings["search_seeds"])
    confirmation = list(settings["confirmation_seeds"])
    if len(set(seeds)) != len(seeds):
        raise CampaignError("search_seeds must be distinct")
    if len(set(confirmation)) != len(confirmation):
        raise CampaignError("confirmation_seeds must be distinct")
    overlap = sorted(set(seeds) & set(confirmation))
    if overlap:
        raise CampaignError(f"Confirmation Seeds {overlap} are visible to the search")
    if settings["discovery_top_k"] > settings["discovery_lineage_budget"]:
        raise CampaignError("discovery_top_k cannot exceed discovery_lineage_budget")
    if settings["development_survivor_count"] > settings["discovery_top_k"]:
        raise CampaignError("development_survivor_count cannot exceed discovery_top_k")

    tasks = list(settings["task_ids"])
    if len(set(tasks)) != len(tasks):
        raise CampaignError("task_ids must be distinct")
    missing = sorted(set(tasks) - set(settings["task_regression_margins"]))
    if missing:
        raise CampaignError(f"task_regression_margins is missing tasks {missing}")
    unknown = sorted(set(settings["degenerate_task_ids"]) - set(tasks))
    if unknown:
        raise CampaignError(f"degenerate_task_ids names unknown tasks {unknown}")

    weights = settings["deep_research_default_role_weights"]
    if abs(sum(float(value) for value in weights.values()) - 1.0) > 1e-9:
        raise CampaignError("deep_research_default_role_weights must sum to 1.0")

    settings["execution_slot_count"] = len(settings["assigned_gpu_ids"])
    settings["task_timeout_seconds_by_stage"] = {
        stage: _task_timeout(settings, stage) for stage in STAGES
    }
    settings["node_timeout_seconds_by_stage"] = {
        stage: (
            int(settings["prepare_timeout_seconds"])
            + len(tasks) * settings["task_timeout_seconds_by_stage"][stage]
            + int(settings["node_timeout_grace_seconds"])
        )
        for stage in STAGES
    }
    return settings


def _task_timeout(settings: Mapping[str, Any], stage: str) -> int:
    base = int(settings["base_task_timeout_seconds"])
    if stage in {"research_in_depth", "confirmation"}:
        return int(round(base * float(settings["research_in_depth_timeout_multiplier"])))
    return base


def settings_hash(settings: Mapping[str, Any]) -> str:
    return canonical_hash(settings)


def stage_profile(
    snapshot: Mapping[str, Any], stage: str, *, batch_size: int | None = None
) -> dict[str, Any]:
    """Resolve the frozen batch and timeout profile for one stage.

    Execution scripts consume these normalised values; they never hold stage
    policy constants of their own.
    """
    if stage not in STAGES:
        raise CampaignError(f"unknown stage {stage}")
    settings = snapshot["settings"]
    if batch_size is None:
        batch_size = _default_batch_size(snapshot, stage)
    return {
        "stage": stage,
        "suggestion_batch_size": int(batch_size),
        "oracle_budget_per_task": int(settings["oracle_budget_per_task"]),
        "task_timeout_seconds": int(settings["task_timeout_seconds_by_stage"][stage]),
        "prepare_timeout_seconds": int(settings["prepare_timeout_seconds"]),
        "node_timeout_seconds": int(settings["node_timeout_seconds_by_stage"][stage]),
        "cpu_cores": int(settings["slot_cpu_cores"]),
        "memory_mb": int(settings["slot_memory_mb"]),
        "gpu_count": int(settings["slot_gpu_count"]),
        "resource_enforcement": str(settings["slot_resource_enforcement"]),
        "settings_hash": str(snapshot["settings_hash"]),
    }


def _default_batch_size(snapshot: Mapping[str, Any], stage: str) -> int:
    configured = snapshot["settings"]["suggestion_batch_size_by_stage"]
    if stage in {"discovery", "development"}:
        return int(configured[stage])
    epoch = snapshot.get("profile_epoch")
    if not epoch:
        raise CampaignError(
            "Research in Depth has no frozen profile epoch; the Agent must choose an "
            "oracle suggestion batch size before any node is planned"
        )
    return int(epoch["suggestion_batch_size"])


# --------------------------------------------------------------------------
# Snapshot lifecycle
# --------------------------------------------------------------------------


def global_objective(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """What the campaign is for, stated in terms the protocol can back.

    When no human Research Brief exists the Agent derives its direction from
    this and from the selected lineage's accumulated evidence. It is not
    guidance a human wrote, and it is not a placeholder for guidance.
    """
    settings = snapshot["settings"]
    return {
        "goal": "produce a reliably high-scoring algorithm on the frozen benchmark",
        "ranking": (
            "arithmetic mean of the seed-level macro scores; one macro score is the "
            "equal-weight mean of the final Top-1 value on each task"
        ),
        "task_ids": list(settings["task_ids"]),
        "search_seeds": list(settings["search_seeds"]),
        "oracle_budget_per_task": int(settings["oracle_budget_per_task"]),
        "minimum_mean_effect": settings["minimum_mean_effect_by_stage"]["research_in_depth"],
    }


def research_direction(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """The agent-visible part of the human's selection.

    The Selection Rationale is deliberately absent. It is audit-only metadata
    and is never scientific planning input, so it is stored outside this record
    rather than filtered out of it.
    """
    direction = snapshot.get("research_direction") or {}
    return {
        "selected_lineage": direction.get("selected_lineage"),
        "optional_research_brief": direction.get("research_brief"),
        "must_preserve": list(direction.get("must_preserve") or []),
    }


def initial_snapshot(settings: Mapping[str, Any]) -> dict[str, Any]:
    normalized = normalize_settings(settings)
    budget = int(normalized["discovery_lineage_budget"])
    return {
        "schema_version": SNAPSHOT_VERSION,
        "run_tag": str(normalized["run_tag"]),
        "settings": normalized,
        "settings_hash": settings_hash(normalized),
        "sequence": 0,
        "created_at": utc_now(),
        "stage": "discovery",
        "campaign_status": "discovery",
        "round": 0,
        "lineages": {
            _lineage_id(index): _new_lineage(_lineage_id(index))
            for index in range(1, budget + 1)
        },
        "lineage_serial": budget,
        "tickets": {},
        "slot_reservations": {},
        "pending_anchor_selection": None,
        "profile_epoch": None,
        "research_direction": None,
        "selection_rationale": None,
        "active_injection": None,
        "saturation_notice": None,
        "nominated_node": None,
        "confirmation": None,
        "human_actions": [],
        "locked": False,
    }


def _lineage_id(index: int) -> str:
    return f"L{index:02d}"


def _new_lineage(lineage_id: str) -> dict[str, Any]:
    return {
        "lineage_id": lineage_id,
        "state": "discovery_active",
        "method_proposal": None,
        "root_node": None,
        "first_improve_node": None,
        "representative": None,
        "anchor": None,
        "anchor_history": [],
        "children_used": 0,
        "waves_used": 0,
        "layer_waves": {},
        "counted_children": [],
        "recovery_attempts": 0,
        "recovery_target": None,
        "blueprint_version": None,
        "active_layer": None,
        "layer_status": {},
        "layer_misses": {},
        "followed_up": [],
        "replaced_by": None,
        "nonviable_reason": None,
    }


def advance(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Copy a snapshot and bump its monotone sequence."""
    updated = copy.deepcopy(dict(snapshot))
    updated["sequence"] = int(updated.get("sequence", 0)) + 1
    updated["updated_at"] = utc_now()
    return updated


# --------------------------------------------------------------------------
# plan
# --------------------------------------------------------------------------


def plan(
    snapshot: Mapping[str, Any],
    evidence_view: Mapping[str, Any],
    agent_decision: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Produce the immutable work plan for the current frozen boundary.

    ``agent_decision`` carries the Agent Search Policy in Research in Depth and
    is ignored in the structurally constrained stages, where the protocol owns
    ticket formation.
    """
    if snapshot.get("locked"):
        raise CampaignError("the campaign is locked after hidden confirmation")
    status = snapshot["campaign_status"]
    if status == "awaiting_human_selection":
        raise CampaignError(
            "Development is frozen; a human must select the Method Lineage before any "
            "further ticket is created"
        )
    if status == "complete":
        raise CampaignError("the campaign is complete")

    stage = snapshot["stage"]
    if (stage == 'research_in_depth' and status == 'research_in_depth'
            and (snapshot.get('active_plan') or {}).get('round', 0) > snapshot['round']):
        raise CampaignError('close-round before planning the next exploration batch')
    if stage == 'research_in_depth' and status == 'research_in_depth' and (snapshot.get('profile_epoch') or {}).get('baselined'):
        snapshot = open_exploration_window(snapshot, evidence_view)
        window = snapshot['lineages'][snapshot['research_direction']['selected_lineage']]['exploration_window']
        if window['status'] != 'open' or exploration.used(window) >= exploration.WINDOW_LIMIT:
            raise CampaignError('exploration window is finished; run reselect-anchor before planning')
    round_number = int(snapshot["round"]) + 1
    reservations, releases = {}, []
    if status == "confirmation_pending":
        tickets = _confirmation_tickets(snapshot, evidence_view, round_number)
        batch = _default_batch_size(snapshot, "research_in_depth")
    elif stage == "discovery":
        tickets = _discovery_tickets(snapshot, evidence_view, round_number)
        batch = _default_batch_size(snapshot, stage)
    elif stage == "development":
        tickets = _development_tickets(snapshot, evidence_view, round_number)
        batch = _default_batch_size(snapshot, stage)
    else:
        tickets, reservations, releases = _depth_tickets(snapshot, evidence_view, agent_decision, round_number)
        batch = _default_batch_size(snapshot, stage)

    if not tickets:
        raise CampaignError(
            f"the {stage} stage has no runnable Research Ticket; close the open round "
            "so the protocol can advance the stage gate"
        )
    profile_stage = "confirmation" if status == "confirmation_pending" else stage
    profile = stage_profile(snapshot, profile_stage, batch_size=batch)
    slots = int(snapshot["settings"]["execution_slot_count"])
    work_plan = {
        "run_tag": snapshot["run_tag"],
        "round": round_number,
        "stage": stage,
        "tickets": _order_tickets(tickets, round_number),
        "execution_slot_count": slots,
        "active_investigation_capacity": slots if stage == "research_in_depth" else len(tickets),
        "profile_epoch": (snapshot.get("profile_epoch") or {}).get("epoch"),
        "suggestion_batch_size": profile["suggestion_batch_size"],
        "task_timeout_seconds": profile["task_timeout_seconds"],
        "node_timeout_seconds": profile["node_timeout_seconds"],
        "created_at": utc_now(),
        "plan_hash": "0" * 64,
    }
    if stage == 'research_in_depth' and status == 'research_in_depth' and (snapshot.get('profile_epoch') or {}).get('baselined'):
        work_plan['exploration_window_id'] = window['window_id']
        work_plan['window_ablation_mechanisms'] = window['ablation_mechanism_ids']
        work_plan['window_ablation_requires_target'] = window.get('ablation_requires_target', False)
        if reservations:
            work_plan['window_reservations'] = reservations
        if releases:
            work_plan['window_releases'] = releases
    work_plan["plan_hash"] = canonical_hash(
        {key: value for key, value in work_plan.items() if key not in {"plan_hash", "created_at"}}
    )
    return validate_payload("work_plan", work_plan, label="work plan")


def _order_tickets(tickets: Sequence[Mapping[str, Any]], round_number: int) -> list[dict[str, Any]]:
    """Interleave tickets across lineages so every active lineage is served.

    With four or more slots each lineage receives a runnable assignment before
    a second one is handed out. With fewer slots the first-priority lineage
    rotates with the round number, which is the starvation guard.
    """
    by_lineage: dict[str, list[dict[str, Any]]] = {}
    for ticket in tickets:
        by_lineage.setdefault(str(ticket["lineage_id"]), []).append(dict(ticket))
    names = sorted(by_lineage)
    if not names:
        return []
    offset = (round_number - 1) % len(names)
    rotated = names[offset:] + names[:offset]
    ordered: list[dict[str, Any]] = []
    depth = max(len(items) for items in by_lineage.values())
    for position in range(depth):
        for name in rotated:
            items = by_lineage[name]
            if position < len(items):
                ordered.append(items[position])
    for index, ticket in enumerate(ordered):
        ticket["ticket_id"] = f"r{round_number:04d}-{index:02d}-{ticket['kind']}-{ticket['lineage_id']}"
    return ordered


def _ticket(
    *,
    kind: str,
    stage: str,
    lineage_id: str,
    round_number: int,
    seeds: Sequence[int],
    parent_node_id: str | None = None,
    node_id: str | None = None,
    role: str | None = None,
    layer_id: str | None = None,
    blueprint_version: int | None = None,
    objective: str | None = None,
    wave: int | None = None,
    follow_up_of: str | None = None,
) -> dict[str, Any]:
    return {
        "ticket_id": "",
        "kind": kind,
        "role": role,
        "stage": stage,
        "lineage_id": lineage_id,
        "parent_node_id": parent_node_id,
        "node_id": node_id,
        "layer_id": layer_id,
        "blueprint_version": blueprint_version,
        "objective": objective,
        "status": "pending",
        "seeds": [int(seed) for seed in seeds],
        "slot": None,
        "wave": wave,
        "round": round_number,
        "attempt": 1,
        "follow_up_of": follow_up_of,
        "created_at": utc_now(),
    }


# --------------------------------------------------------------------------
# Stage A — Discovery
# --------------------------------------------------------------------------


def _discovery_tickets(
    snapshot: Mapping[str, Any], view: Mapping[str, Any], round_number: int
) -> list[dict[str, Any]]:
    settings = snapshot["settings"]
    seeds = list(settings["search_seeds"])
    screen_seed = seeds[0]
    tickets: list[dict[str, Any]] = []
    pairs_complete = True

    for lineage_id in sorted(snapshot["lineages"]):
        lineage = snapshot["lineages"][lineage_id]
        if lineage["state"] in {"nonviable", "discovery_screened"}:
            continue
        root = _node(view, lineage.get("root_node"))
        improve = _node(view, lineage.get("first_improve_node"))
        repair = lineage.get("recovery_target")
        if root is None or not _is_ok(root):
            repair = repair or (root or {}).get("node_id")
            pairs_complete = False
            tickets.append(
                _ticket(
                    kind="recovery" if repair else "draft",
                    stage="discovery",
                    lineage_id=lineage_id,
                    round_number=round_number,
                    seeds=[screen_seed],
                    parent_node_id=repair,
                    objective="establish a viable Method Lineage root on the screening seed",
                )
            )
            continue
        if improve is None or not _is_ok(improve):
            repair = repair or (improve or {}).get("node_id")
            pairs_complete = False
            tickets.append(
                _ticket(
                    kind="recovery" if repair else "improve",
                    stage="discovery",
                    lineage_id=lineage_id,
                    round_number=round_number,
                    seeds=[screen_seed],
                    parent_node_id=repair or lineage["root_node"],
                    role="structural",
                    objective="make exactly one evidence-based coherent change to the lineage root",
                )
            )
    if not pairs_complete:
        return tickets

    shortlist = _discovery_representatives(snapshot, view)
    top_k = shortlist[: int(settings["discovery_top_k"])]
    for lineage_id, node_id, _score in top_k:
        node = view["nodes"][node_id]
        missing = [seed for seed in seeds if seed not in set(node.get("evaluations", []))]
        if missing:
            tickets.append(
                _ticket(
                    kind="replication",
                    stage="discovery",
                    lineage_id=lineage_id,
                    round_number=round_number,
                    seeds=missing,
                    node_id=node_id,
                    role="replication",
                    objective="add the two remaining Search Seeds to a Top-8 representative",
                )
            )
    return tickets


def _discovery_representatives(
    snapshot: Mapping[str, Any], view: Mapping[str, Any]
) -> list[tuple[str, str, float]]:
    """Rank one representative per lineage by its screening-seed macro score."""
    screen_seed = str(snapshot["settings"]["search_seeds"][0])
    ranked: list[tuple[str, str, float]] = []
    for lineage_id in sorted(snapshot["lineages"]):
        lineage = snapshot["lineages"][lineage_id]
        if lineage["state"] == "nonviable":
            continue
        best: tuple[str, float] | None = None
        for key in ("root_node", "first_improve_node"):
            node = _node(view, lineage.get(key))
            if node is None or not _is_ok(node):
                continue
            score = finite_float(
                (node.get("aggregate_score") or {}).get("seed_scores", {}).get(screen_seed)
            )
            if score is not None and (best is None or score > best[1]):
                best = (str(node["node_id"]), score)
        if best is not None:
            ranked.append((lineage_id, best[0], best[1]))
    ranked.sort(key=lambda item: (-item[2], item[1]))
    return ranked


def _discovery_complete(snapshot: Mapping[str, Any], view: Mapping[str, Any]) -> bool:
    settings = snapshot["settings"]
    seeds = set(settings["search_seeds"])
    active = [
        lineage
        for lineage in snapshot["lineages"].values()
        if lineage["state"] != "nonviable"
    ]
    if len(active) < int(settings["discovery_lineage_budget"]):
        return False
    for lineage in active:
        for key in ("root_node", "first_improve_node"):
            node = _node(view, lineage.get(key))
            if node is None or not _is_ok(node):
                return False
            if node.get("mechanism_result") is None:
                # The pair is not evidence until Analyze has reached a verdict.
                return False
    for _lineage_id, node_id, _score in _discovery_representatives(snapshot, view)[
        : int(settings["discovery_top_k"])
    ]:
        if not seeds.issubset(set(view["nodes"][node_id].get("evaluations", []))):
            return False
    return True


def _screen_discovery(snapshot: dict[str, Any], view: Mapping[str, Any]) -> dict[str, Any]:
    """Retain the survivors with the highest three-seed means and freeze the rest."""
    settings = snapshot["settings"]
    representatives = _discovery_representatives(snapshot, view)[
        : int(settings["discovery_top_k"])
    ]
    ranked = []
    for lineage_id, node_id, _screen in representatives:
        node = view["nodes"][node_id]
        mean = finite_float((node.get("aggregate_score") or {}).get("macro_mean"))
        ranked.append((lineage_id, node_id, mean if mean is not None else float("-inf")))
    ranked.sort(key=lambda item: (-item[2], *_simplicity_key(view, item[1])))
    survivors = ranked[: int(settings["development_survivor_count"])]
    survivor_ids = {lineage_id for lineage_id, _node, _mean in survivors}

    for lineage_id, lineage in snapshot["lineages"].items():
        if lineage["state"] == "nonviable":
            continue
        if lineage_id in survivor_ids:
            lineage["state"] = "development_active"
        else:
            lineage["state"] = "discovery_screened"
    for lineage_id, node_id, _mean in survivors:
        lineage = snapshot["lineages"][lineage_id]
        lineage["representative"] = node_id
        lineage["anchor"] = node_id
        lineage["anchor_history"] = [
            {
                "round": int(snapshot["round"]),
                "anchor": node_id,
                "promoted": True,
                "source": "discovery_screen",
                "reason": "highest three-seed mean among this lineage's representatives",
            }
        ]
    snapshot["stage"] = "development"
    snapshot["campaign_status"] = "development"
    snapshot["discovery_screen"] = {
        "survivors": [
            {"lineage_id": lineage_id, "node_id": node_id, "macro_mean": mean}
            for lineage_id, node_id, mean in survivors
        ],
        "rejected": [
            {"lineage_id": lineage_id, "node_id": node_id, "macro_mean": mean}
            for lineage_id, node_id, mean in ranked[len(survivors) :]
        ],
        "screened_at": utc_now(),
    }
    return snapshot


# --------------------------------------------------------------------------
# Stage B — Development
# --------------------------------------------------------------------------


def _development_tickets(
    snapshot: Mapping[str, Any], view: Mapping[str, Any], round_number: int
) -> list[dict[str, Any]]:
    settings = snapshot["settings"]
    seeds = list(settings["search_seeds"])
    wave_size = int(settings["development_wave_size"])
    cap = int(settings["development_max_children_per_lineage"])
    tickets: list[dict[str, Any]] = []

    for lineage_id in sorted(snapshot["lineages"]):
        lineage = snapshot["lineages"][lineage_id]
        if lineage["state"] != "development_active":
            continue
        blueprint = (view.get("blueprints") or {}).get(lineage_id)
        if blueprint is None:
            tickets.append(
                _ticket(
                    kind="blueprint",
                    stage="development",
                    lineage_id=lineage_id,
                    round_number=round_number,
                    seeds=[],
                    parent_node_id=lineage.get("anchor"),
                    objective="decompose this method's end-to-end workflow into functional Layers",
                )
            )
            continue
        layer_id = lineage.get("active_layer") or _next_layer(lineage, blueprint)
        if layer_id is None:
            continue
        remaining = cap - int(lineage["children_used"])
        if remaining <= 0:
            continue
        layer = _layer(blueprint, layer_id)
        for index in range(min(wave_size, remaining)):
            tickets.append(
                _ticket(
                    kind="improve",
                    stage="development",
                    lineage_id=lineage_id,
                    round_number=round_number,
                    seeds=seeds,
                    parent_node_id=lineage["anchor"],
                    role="probe_or_ablation" if layer["layer_kind"] == "integration_and_ablation" else "structural",
                    layer_id=layer_id,
                    blueprint_version=int(blueprint["blueprint_version"]),
                    wave=int(lineage["waves_used"]) + 1,
                    objective=(
                        f"change one coherent mechanism inside layer {layer_id} "
                        f"while every non-active Layer interface stays frozen"
                    ),
                )
            )
    return tickets


def _next_layer(lineage: Mapping[str, Any], blueprint: Mapping[str, Any]) -> str | None:
    status = lineage.get("layer_status") or {}
    for layer_id in blueprint["development_order"]:
        if status.get(layer_id) not in {"closed", "exhausted"}:
            return str(layer_id)
    return None


def _layer(blueprint: Mapping[str, Any], layer_id: str) -> dict[str, Any]:
    for layer in blueprint["workflow_layers"]:
        if layer["layer_id"] == layer_id:
            return dict(layer)
    raise CampaignError(f"blueprint has no layer {layer_id}")


def validate_blueprint(
    blueprint: Mapping[str, Any],
    settings: Mapping[str, Any],
    *,
    previous: Mapping[str, Any] | None = None,
    spent_waves: int = 0,
    closed_layers: Sequence[str] = (),
) -> dict[str, Any]:
    """Check a Layer Blueprint's graph, ordering, budget fit, and continuity.

    The Blueprint is a method's decomposition, not a per-round plan. It is
    written once and normally never changes. A revision is the bounded
    exception for a structural result that genuinely changes the workflow: it
    must map every old Layer onto the new graph, keep the meaning of any Layer
    whose name it keeps, and fit inside the budget the lineage has left.
    """
    payload = _checked("layer_blueprint", blueprint, "layer blueprint")
    layer_ids = [str(layer["layer_id"]) for layer in payload["workflow_layers"]]
    if len(set(layer_ids)) != len(layer_ids):
        raise CampaignError("blueprint layer_id values must be distinct")
    known = set(layer_ids)

    edges = [(str(source), str(target)) for source, target in payload["dependency_edges"]]
    unknown = sorted({name for edge in edges for name in edge} - known)
    if unknown:
        raise CampaignError(f"dependency_edges reference unknown layers {unknown}")
    order = [str(item) for item in payload["development_order"]]
    if set(order) != known:
        raise CampaignError("development_order must list every Layer exactly once")
    if len(set(order)) != len(order):
        raise CampaignError("development_order must not repeat a Layer")
    position = {layer_id: index for index, layer_id in enumerate(order)}
    for source, target in edges:
        if position[source] >= position[target]:
            raise CampaignError(
                f"development_order violates dependency {source} -> {target}; "
                "the workflow graph must be acyclic and topologically ordered"
            )
    connected = {name for edge in edges for name in edge}
    for layer in payload["workflow_layers"]:
        declared = {str(name) for name in layer["upstream_dependencies"]}
        actual = {source for source, target in edges if target == layer["layer_id"]}
        if declared != actual:
            raise CampaignError(
                f"layer {layer['layer_id']} upstream_dependencies disagree with dependency_edges"
            )
        if len(layer_ids) > 1 and layer["layer_id"] not in connected:
            raise CampaignError(
                f"layer {layer['layer_id']} has no data or control flow to any other Layer; "
                "Layers are derived from the method's real workflow, not from a component template"
            )

    kinds = [str(layer["layer_kind"]) for layer in payload["workflow_layers"]]
    if kinds.count("component") > 1 and "integration_and_ablation" not in kinds:
        raise CampaignError(
            "a method with interacting components must close with an "
            "integration_and_ablation Layer that measures cross-Layer compatibility "
            "and removes mechanisms that no longer contribute"
        )
    if "integration_and_ablation" in kinds and order[-1] != next(
        layer["layer_id"]
        for layer in payload["workflow_layers"]
        if layer["layer_kind"] == "integration_and_ablation"
    ):
        raise CampaignError(
            "the integration_and_ablation Layer runs after the component Layers close"
        )

    wave_size = int(settings["development_wave_size"])
    cap = int(settings["development_max_children_per_lineage"])
    max_waves = cap // wave_size
    planned = payload["planned_waves_by_layer"]
    if set(planned) != known:
        raise CampaignError("planned_waves_by_layer must cover every Layer exactly once")
    total = sum(int(value) for value in planned.values())
    if total + int(spent_waves) > max_waves:
        raise CampaignError(
            f"blueprint plans {total} waves on top of {spent_waves} already spent, but the "
            f"{cap}-Child cap allows at most {max_waves}"
        )
    if previous is not None:
        _check_blueprint_continuity(payload, previous, known)
    # A Layer a revision carries over already closed needs no further wave.
    settled = set(closed_layers)
    for layer in payload["workflow_layers"]:
        required = layer.get("required", True)
        if required and int(planned[layer["layer_id"]]) < 1 and layer["layer_id"] not in settled:
            raise CampaignError(f"required layer {layer['layer_id']} has no planned wave")
        if not required and int(planned[layer["layer_id"]]) < 1 and not layer.get("deferral_reason"):
            raise CampaignError(
                f"deferred layer {layer['layer_id']} must record a deferral_reason"
            )
    return payload


def _check_blueprint_continuity(
    payload: Mapping[str, Any], previous: Mapping[str, Any], known: set[str]
) -> None:
    """A revision must account for every Layer the previous version declared."""
    old_layers = {str(layer["layer_id"]): layer for layer in previous["workflow_layers"]}
    mapping = payload.get("layer_mapping_from_previous")
    if not isinstance(mapping, Mapping):
        raise CampaignError(
            "a Blueprint revision must supply layer_mapping_from_previous, naming what each "
            "Layer of the previous version becomes"
        )
    missing = sorted(set(old_layers) - set(mapping))
    if missing:
        raise CampaignError(f"layer_mapping_from_previous does not account for layers {missing}")
    unknown = sorted(set(mapping) - set(old_layers))
    if unknown:
        raise CampaignError(f"layer_mapping_from_previous names layers {unknown} that never existed")
    for old_id, new_id in mapping.items():
        if new_id is not None and str(new_id) not in known:
            raise CampaignError(
                f"layer {old_id} is mapped onto {new_id}, which this Blueprint does not declare"
            )

    # Keeping a Layer's name means keeping what that Layer does. A genuine
    # change of role needs a new id, so the change is visible in the mapping.
    new_layers = {str(layer["layer_id"]): layer for layer in payload["workflow_layers"]}
    for layer_id in sorted(set(old_layers) & set(new_layers)):
        before, after = old_layers[layer_id], new_layers[layer_id]
        for field in ("role_in_method", "inputs", "outputs"):
            if before[field] != after[field]:
                raise CampaignError(
                    f"layer {layer_id} keeps its name but changes its {field}; a Layer that "
                    "changes what it does needs a new layer_id, mapped from the old one"
                )


def carry_layer_progress(
    lineage: Mapping[str, Any], blueprint: Mapping[str, Any], previous: Mapping[str, Any] | None
) -> tuple[dict[str, str], dict[str, int]]:
    """Move Layer status and spent waves onto a revised Blueprint's graph.

    A Layer that already closed stays closed, and the waves it consumed stay
    consumed. Only a Layer the revision actually introduces starts fresh.
    """
    order = [str(layer_id) for layer_id in blueprint["development_order"]]
    if previous is None:
        return {layer_id: "pending" for layer_id in order}, {}

    mapping = {
        str(old): (str(new) if new is not None else None)
        for old, new in (blueprint.get("layer_mapping_from_previous") or {}).items()
    }
    status = {layer_id: "pending" for layer_id in order}
    waves = {layer_id: 0 for layer_id in order}
    for old_id, new_id in mapping.items():
        if new_id is None or new_id not in status:
            continue
        status[new_id] = str((lineage.get("layer_status") or {}).get(old_id, "pending"))
        waves[new_id] += int((lineage.get("layer_waves") or {}).get(old_id, 0))
    return status, {layer_id: count for layer_id, count in waves.items() if count}


def apply_blueprint(
    snapshot: Mapping[str, Any],
    lineage_id: str,
    blueprint: Mapping[str, Any],
    previous: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Adopt a Layer Blueprint and open the first Layer that is still open."""
    updated = advance(snapshot)
    lineage = updated["lineages"].get(lineage_id)
    if lineage is None:
        raise CampaignError(f"unknown Method Lineage {lineage_id}")
    if previous is not None and any(
        ticket.get("status") in {"pending", "reserved", "running"}
        for ticket in updated["tickets"].values()
        if str(ticket["lineage_id"]) == lineage_id
    ):
        raise CampaignError(
            "a Blueprint revision lands at a wave boundary; close the open wave first"
        )
    status, waves = carry_layer_progress(lineage, blueprint, previous)
    lineage["blueprint_version"] = int(blueprint["blueprint_version"])
    lineage["layer_status"] = status
    lineage["layer_waves"] = waves
    lineage["active_layer"] = _next_layer(lineage, blueprint)
    if lineage["active_layer"]:
        lineage["layer_status"][lineage["active_layer"]] = "active"
    return updated


# --------------------------------------------------------------------------
# Stage C — Research in Depth
# --------------------------------------------------------------------------


def _depth_tickets(
    snapshot: Mapping[str, Any],
    view: Mapping[str, Any],
    agent_decision: Mapping[str, Any] | None,
    round_number: int,
) -> list[dict[str, Any]]:
    direction = snapshot.get("research_direction")
    if not direction:
        raise CampaignError("Research in Depth requires a human-selected Method Lineage")
    lineage_id = str(direction["selected_lineage"])
    lineage = snapshot["lineages"][lineage_id]
    settings = snapshot["settings"]
    seeds = list(settings["search_seeds"])

    epoch = snapshot.get("profile_epoch")
    if epoch is None:
        raise CampaignError(
            "the Agent Search Policy must open a profile epoch with an oracle "
            "suggestion batch size before Research in Depth is planned"
        )
    if not epoch.get("baselined"):
        anchor = lineage.get("anchor")
        node = _node(view, anchor)
        missing = seeds if node is None else [
            seed for seed in seeds if seed not in set(node.get("evaluations", []))
        ]
        return [
            _ticket(
                kind="baseline",
                stage="research_in_depth",
                lineage_id=lineage_id,
                round_number=round_number,
                seeds=missing or seeds,
                parent_node_id=anchor,
                node_id=None,
                role="replication",
                objective=(
                    "re-baseline the human-selected Anchor on all Search Seeds under the "
                    "frozen C-stage oracle batch and timeout profile"
                ),
            )
        ], {}, []

    if agent_decision is None:
        raise CampaignError("Research in Depth planning requires an Agent Search Policy")
    policy = validate_payload("search_policy", dict(agent_decision), label="Agent Search Policy")
    _reject_policy_overreach(policy, snapshot, view)

    capacity = int(settings["execution_slot_count"])
    admitted = policy["portfolio"][:capacity]
    if not admitted:
        raise CampaignError("the Agent Search Policy admitted no research position")
    window = lineage['exploration_window']
    try:
        if sum(position['kind'] in exploration.COUNTED_KINDS for position in admitted) > (
                exploration.WINDOW_LIMIT - exploration.committed(window)) and not any(
                position.get('approach_id') in (window.get('reservations') or {}) for position in admitted):
            raise CampaignError(f'exploration window has {exploration.WINDOW_LIMIT - exploration.committed(window)} remaining positions')
        for position in admitted:
            exploration.check_continuation(position, lineage['anchor'], view, epoch['epoch'])
        exploration.check_recoveries(admitted, snapshot, view)
        exploration.check_obstacles(admitted, window)
    except ProtocolError as exc:
        raise CampaignError(str(exc)) from exc

    tickets: list[dict[str, Any]] = []
    for position in admitted:
        parent = str(position["parent_node_id"])
        kind = str(position["kind"])
        node = _node(view, parent)
        missing = (
            [seed for seed in seeds if seed not in set((node or {}).get("evaluations", []))]
            if kind == "replication"
            else seeds
        )
        ticket = _ticket(
                kind=kind,
                stage="research_in_depth",
                lineage_id=lineage_id,
                round_number=round_number,
                seeds=missing or seeds,
                parent_node_id=None if kind == "replication" else parent,
                node_id=parent if kind == "replication" else None,
                role=str(position["role"]),
                objective=str(position["objective"]),
                follow_up_of=position.get("follow_up_of"),
            )
        for key in ('goal_id', 'approach_id', 'question', 'rationale', 'mechanism_ids',
                    'source_node_ids', 'conditions', 'catalog_version', 'combination',
                    'intervention_direction', 'parallel_rationale', 'literature_basis', 'continuation'):
            if key in position:
                ticket[key] = copy.deepcopy(position[key])
        if policy.get('bottleneck_review'):
            ticket['search_policy_review'] = copy.deepcopy(policy['bottleneck_review'])
        if kind == 'recovery':
            try:
                ticket['recovery_origin'], ticket['recovery_intent'] = exploration.recovery_source(parent, view)
            except ProtocolError as exc:
                raise CampaignError(str(exc)) from exc
        tickets.append(ticket)
    # Final identities first: reservations name their initial experiment.
    tickets = _order_tickets(tickets, round_number)
    reservations, releases = _reservation_changes(policy, tickets, lineage)
    try:
        # Charge a trial copy exactly as registration will, then keep room for an
        # outstanding contribution obligation whenever the window becomes fully committed.
        trial = copy.deepcopy(snapshot)
        committed = exploration.committed(exploration.register(trial, tickets, reservations, releases))
        if (committed >= exploration.WINDOW_LIMIT and not exploration.ablation_satisfied(window, view)
                and not any(exploration.is_contribution_attempt(window, ticket) for ticket in tickets)):
            raise CampaignError('last window positions must include the required contribution ablation')
    except ProtocolError as exc:
        raise CampaignError(str(exc)) from exc
    return tickets, reservations, releases


def _reservation_changes(policy, tickets, lineage):
    """Break-in reservations a first external introduction requests, and routes that release theirs.

    A reservation is granted only with the route's initial experiment and only
    once per approach across windows; the window ledger rejects a re-introduced
    identity under another name.
    """
    updates = policy.get('research_updates') or {}
    already = exploration.reserved_approaches(lineage)
    reservations = {}
    for approach in updates.get('approaches', []):
        introduction = approach.get('external_introduction')
        approach_id = approach['approach_id']
        if not introduction or approach_id in already:
            continue
        initial = [t for t in tickets if t.get('approach_id') == approach_id and t['kind'] in exploration.COUNTED_KINDS]
        if not initial:
            continue
        reservations[approach_id] = {'identity': exploration.identity(introduction), 'goal_id': approach['goal_id'],
                                     'reserved': introduction['reserved_followups'],
                                     'initial_ticket_id': initial[0]['ticket_id'],
                                     'reason': introduction['reservation_reason']}
    held = (lineage.get('exploration_window') or {}).get('reservations') or {}
    ended = {t['id'] for t in updates.get('transitions', []) if t['status'] == 'ended'}
    completed = {t['id'] for t in updates.get('transitions', []) if t['status'] in {'answered', 'achieved'}}
    releases = sorted(approach_id for approach_id, reservation in held.items() if reservation['status'] == 'active'
                      and (approach_id in ended or reservation.get('goal_id') in completed))
    return reservations, releases


def _reject_policy_overreach(
    policy: Mapping[str, Any], snapshot: Mapping[str, Any], view: Mapping[str, Any]
) -> None:
    """Refuse an Agent Search Policy that reaches outside its authority."""
    epoch = snapshot.get("profile_epoch") or {}
    chosen = policy.get("oracle_suggestion_batch_size")
    if chosen is not None and int(chosen) != int(epoch.get("suggestion_batch_size", -1)):
        raise CampaignError(
            "the oracle suggestion batch size is frozen for this profile epoch; "
            "changing it opens a new epoch and requires a fresh Anchor baseline"
        )
    direction = snapshot.get("research_direction") or {}
    lineage_id = str(direction.get("selected_lineage") or "")
    for node_id in policy["cited_evidence_node_ids"]:
        if node_id not in view["nodes"]:
            raise CampaignError(f"Agent Search Policy cites unknown evidence node {node_id}")
    for position in policy["portfolio"]:
        parent = str(position["parent_node_id"])
        node = view["nodes"].get(parent)
        if node is None:
            raise CampaignError(f"Agent Search Policy targets unknown node {parent}")
        if str(node["lineage_id"]) != lineage_id:
            raise CampaignError(
                f"node {parent} belongs to lineage {node['lineage_id']}, not the "
                f"human-selected lineage {lineage_id}"
            )
    if policy["injection_disposition"]["status"] not in {"used", "partially_used", "not_used", "none_active"}:
        raise CampaignError("Round Injection disposition must be recorded")


def _confirmation_tickets(
    snapshot: Mapping[str, Any], view: Mapping[str, Any], round_number: int
) -> list[dict[str, Any]]:
    node_id = snapshot.get("nominated_node")
    node = _node(view, node_id)
    if node is None:
        raise CampaignError("hidden confirmation requires a nominated Algorithm Node")
    seeds = list(snapshot["settings"]["confirmation_seeds"])
    done = {
        seed
        for seed in seeds
        if seed in set((snapshot.get("confirmation") or {}).get("completed_seeds", []))
    }
    return [
        _ticket(
            kind="replication",
            stage="research_in_depth",
            lineage_id=str(node["lineage_id"]),
            round_number=round_number,
            seeds=[seed for seed in seeds if seed not in done],
            node_id=str(node_id),
            role="replication",
            objective="evaluate the nominated Code Hash once on each hidden Confirmation Seed",
        )
    ]


# --------------------------------------------------------------------------
# Research-in-Depth Anchor exploration
# --------------------------------------------------------------------------


def _depth_comparison_reason(snapshot, node, lineage_id):
    if node.get('lineage_id') != lineage_id:
        return 'node belongs to another Method Lineage'
    epoch = snapshot.get('profile_epoch') or {}
    if node.get('profile_epoch') != epoch.get('epoch'):
        return 'node belongs to another profile epoch'
    if not set(snapshot['settings']['search_seeds']).issubset(node.get('evaluations', [])):
        return 'required Search Seed panel is incomplete'
    return None


def research_anchor_context(snapshot, view, lineage_id):
    """Read-only exploration budget, registered results and pending work."""
    return exploration.context(snapshot, view, lineage_id)


def open_exploration_window(snapshot, view=None):
    updated = copy.deepcopy(snapshot)
    if updated.get('pending_anchor_selection'):
        raise CampaignError('consume the frozen legacy Anchor decision before opening a window')
    lineage = exploration.selected_lineage(updated) or {}
    if lineage.get('anchor_trial'):
        # A second Anchor exists only under the retired protocol. Record the
        # switch; the formal Anchor stays the single comparison reference.
        lineage.setdefault('protocol_switches', []).append({
            'round': updated['round'], 'retired': {'anchor_trial': lineage.pop('anchor_trial')},
            'formal_anchor': lineage['anchor'], 'reason': RETIRED_SELECTION, 'at': utc_now()})
    try:
        window = exploration.open_window(updated)
        exploration.sync_tickets(updated)
        if view:
            lineage = exploration.selected_lineage(updated)
            stale = _stale_contributions(view, lineage)
            window['ablation_mechanism_ids'] = sorted(set(window['ablation_mechanism_ids']) | set(stale))
            window['ablation_required'] = bool(window['ablation_mechanism_ids'])
            window['ablation_requires_target'] = window.get('ablation_requires_target', False) or bool(view.get('catalog'))
        validate_payload('exploration_window', window, label='exploration window')
    except ProtocolError as exc:
        raise CampaignError(str(exc)) from exc
    return updated


def _stale_contributions(view, lineage):
    release = view.get('catalog')
    anchor = lineage.get('anchor')
    if release:
        from .catalog import contribution_status
        return [identity for identity in release.get('retained_compositions', {}).get(anchor, [])
                if contribution_status(release, identity, anchor)['needs_evidence']]
    retained = (view['nodes'].get(anchor) or {}).get('retained_mechanisms', [])
    return sorted(set(retained) - set(view.get('mechanisms_with_current_evidence', [])))


def end_exploration_window(snapshot, view, decision=None, research_state=None):
    if not round_complete(snapshot) or (snapshot.get('active_plan') or {}).get('round', 0) > snapshot['round']:
        raise CampaignError('end the window only at a closed batch boundary')
    updated = open_exploration_window(snapshot, view)
    try:
        exploration.end_window(updated, view, decision, research_state)
    except ProtocolError as exc:
        raise CampaignError(str(exc)) from exc
    return advance(updated)


def _build_window_shortlist(snapshot, view, lineage_id):
    window = exploration.context(snapshot, view, lineage_id)
    anchor = snapshot['lineages'][lineage_id]['anchor']
    reference = finite_float((view['nodes'].get(anchor, {}).get('aggregate_score') or {}).get('macro_mean'))
    floor = None if reference is None else reference - DEPTH_SCORE_TOLERANCE
    candidates, excluded, comparisons = [], [], {}
    for identity in sorted(set(window['node_ids']) | {anchor}):
        node = view['nodes'].get(identity)
        reason = _depth_basic_reason(snapshot, node, lineage_id) if node else 'missing result evidence'
        if not reason:
            comparison = exploration.paired_comparison(snapshot, view, identity, anchor)
            comparisons[identity] = comparison
            if not comparison['paired_complete']:
                reason = 'incomplete same-seed task comparison with the formal Anchor'
            elif not comparison['task_safe']:
                reason = 'material paired task regression versus the formal Anchor'
            elif floor is None:
                reason = 'formal Anchor has no complete comparison mean'
            elif float(node['aggregate_score']['macro_mean']) < floor - 1e-12:
                reason = f'score is more than the {DEPTH_SCORE_TOLERANCE} score tolerance below the formal Anchor'
            else:
                candidates.append(identity)
        if reason:
            excluded.append({'node_id': identity, 'reason': reason})
    # The leader is descriptive. Admission is always relative to the formal Anchor.
    leader = max(candidates, key=lambda identity: (view['nodes'][identity]['aggregate_score']['macro_mean'], identity), default=None)
    return validate_payload('eligible_shortlist', {
        'round': snapshot['round'], 'stage': snapshot['stage'], 'lineage_id': lineage_id,
        'contract': DEPTH_SELECTION_CONTRACT,
        'current_anchor': anchor, 'current_anchor_selectable': anchor in candidates,
        'anchor_mean': reference, 'score_tolerance': DEPTH_SCORE_TOLERANCE, 'score_floor': floor,
        'mean_leader': leader, 'candidates': candidates, 'excluded': excluded,
        'window_selection': {'window_id': window['window_id'], 'anchor_comparisons': comparisons},
    }, label='window shortlist')


def _depth_basic_reason(snapshot, node, lineage_id, *, require_mechanism=True):
    reason = _depth_comparison_reason(snapshot, node, lineage_id)
    if reason:
        return reason
    if not (node.get('aggregate_score') or {}).get('complete'):
        return 'required Evaluation Replicas are incomplete'
    if not node.get('receipts_valid'):
        return 'oracle or resource receipt does not prove budget compliance'
    if require_mechanism and node.get('mechanism_result') != 'confirmed':
        return 'mechanism_result is not confirmed'
    if finite_float((node.get('aggregate_score') or {}).get('macro_mean')) is None:
        return 'no finite three-seed mean'
    return None


# --------------------------------------------------------------------------
# Eligible Shortlist and Anchor selection
# --------------------------------------------------------------------------


def build_shortlist(
    snapshot: Mapping[str, Any],
    view: Mapping[str, Any],
    *,
    lineage_id: str | None,
    scope_node_ids: Sequence[str],
) -> dict[str, Any]:
    """Construct the deterministic Eligible Shortlist for one Anchor decision."""
    if snapshot['stage'] == 'research_in_depth' and lineage_id:
        return _build_window_shortlist(snapshot, view, lineage_id)
    margin = float(snapshot["settings"]["anchor_equivalence_margin"])
    lineage = snapshot["lineages"].get(lineage_id or "") or {}
    anchor_id = lineage.get("anchor")
    eligible: list[tuple[str, float]] = []
    excluded: list[dict[str, str]] = []
    for node_id in sorted(set(scope_node_ids) | ({anchor_id} if anchor_id else set())):
        node = view["nodes"].get(node_id)
        if node is None:
            excluded.append({"node_id": node_id, "reason": "no evidence record"})
            continue
        reason = _ineligibility_reason(node)
        if reason:
            excluded.append({"node_id": node_id, "reason": reason})
            continue
        mean = finite_float((node.get("aggregate_score") or {}).get("macro_mean"))
        if mean is None:
            excluded.append({"node_id": node_id, "reason": "no finite three-seed mean"})
            continue
        eligible.append((node_id, mean))

    leader = max(eligible, key=lambda item: (item[1], item[0]), default=None)
    candidates: list[str] = []
    if leader is not None:
        threshold = leader[1] - margin
        for node_id, mean in eligible:
            if mean >= threshold:
                candidates.append(node_id)
            else:
                excluded.append(
                    {
                        "node_id": node_id,
                        "reason": f"three-seed mean is more than {margin} below the "
                                  "wave leader",
                    }
                )
    ranked = sorted(
        (item for item in eligible if item[0] in candidates),
        key=lambda item: (-item[1], *_simplicity_key(view, item[0])),
    )
    offered = {node_id for node_id, _mean in ranked[:5]}
    already_excluded = {item["node_id"] for item in excluded}
    for node_id, _mean in ranked[5:]:
        # The list is capped at five, and every exclusion is explained.
        if node_id not in already_excluded:
            excluded.append(
                {
                    "node_id": node_id,
                    "reason": "outside the five statistically comparable nodes the protocol offers",
                }
            )
    # Selectability follows the list actually offered, not the pre-cap set.
    anchor_selectable = anchor_id in offered
    if anchor_id and not anchor_selectable and anchor_id not in {
        item["node_id"] for item in excluded
    }:
        excluded.append(
            {
                "node_id": anchor_id,
                "reason": "current Anchor is not among the offered candidates",
            }
        )
    shortlist = {
        "round": int(snapshot["round"]),
        "stage": str(snapshot["stage"]),
        "lineage_id": lineage_id,
        "current_anchor": anchor_id,
        "current_anchor_selectable": bool(anchor_selectable),
        "mean_leader": leader[0] if leader else None,
        "equivalence_margin": margin,
        "candidates": sorted(offered),
        "excluded": sorted(excluded, key=lambda item: item["node_id"]),
    }
    return validate_payload("eligible_shortlist", shortlist, label="eligible shortlist")


def _ineligibility_reason(node: Mapping[str, Any]) -> str | None:
    if not (node.get("aggregate_score") or {}).get("complete"):
        return "required Evaluation Replicas are incomplete"
    if not node.get("receipts_valid", True):
        return "oracle or resource receipt does not prove budget compliance"
    if not node.get("task_safe", True):
        return "material regression on a non-degenerate task"
    if node.get("mechanism_result") is None or node.get("anchor_eligibility") is None:
        return "Mechanism Result or Anchor Eligibility is not calculated"
    if node.get("anchor_eligibility") != "candidate":
        return f"anchor_eligibility is {node.get('anchor_eligibility')}"
    return None


def _simplicity_key(view: Mapping[str, Any], node_id: str) -> tuple[int, int, str]:
    node = view["nodes"].get(node_id) or {}
    complexity = node.get("source_complexity")
    return (
        int(complexity) if isinstance(complexity, int) else 1 << 30,
        len(node.get("retained_mechanisms") or []),
        node_id,
    )


def resolve_anchor(
    snapshot: Mapping[str, Any],
    view: Mapping[str, Any],
    shortlist: Mapping[str, Any],
    decision: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Validate an Anchor Selector result, or apply the deterministic fallback."""
    candidates = list(shortlist["candidates"])
    fallback = _fallback_anchor(view, shortlist)
    rejection: str | None = None

    if decision is None:
        rejection = "no Anchor Selector decision was supplied"
    else:
        try:
            payload = validate_anchor_decision(decision, shortlist, view)
        except ProtocolError as exc:
            payload, rejection = None, str(exc)

    if rejection is None and payload is not None:
        action = payload["action"]
        if action == "abstain":
            return _anchor_outcome(fallback, "fallback", "selector abstained", payload, shortlist)
        selected = payload["selected_anchor"] if action == "select_anchor" else shortlist["current_anchor"]
        return _anchor_outcome(selected, "selector", payload["rationale"], payload, shortlist)
    return _anchor_outcome(fallback, "fallback", rejection or "invalid decision", None, shortlist)


def validate_anchor_decision(decision, shortlist, view):
    """Validate the same frozen selection contract at dispatch and at closure."""
    payload = validate_payload('anchor_decision', dict(decision), label='anchor decision')
    reason = _anchor_rejection(payload, shortlist, view, shortlist['candidates'])
    if reason:
        raise CampaignError(reason)
    return payload


def _anchor_rejection(
    payload: Mapping[str, Any],
    shortlist: Mapping[str, Any],
    view: Mapping[str, Any],
    candidates: Sequence[str],
) -> str | None:
    action = payload["action"]
    if shortlist.get('window_selection') and shortlist.get('contract') != DEPTH_SELECTION_CONTRACT:
        return RETIRED_SELECTION
    selected = payload["selected_anchor"]
    if action == "select_anchor":
        if selected is None:
            return "select_anchor requires a selected_anchor"
        if selected not in candidates:
            return f"selected node {selected} is outside the Eligible Shortlist"
    elif action == "keep_anchor":
        if not shortlist["current_anchor_selectable"]:
            return "the current Anchor is dominated, full, or outside the offered shortlist and cannot be kept"
        if selected not in (None, shortlist["current_anchor"]):
            return "keep_anchor cannot name a different node"
    elif selected is not None:
        return "abstain cannot name a node"
    if shortlist.get('window_selection') and action != 'abstain':
        reason = _window_basis_rejection(payload, shortlist, view)
        if reason:
            return reason

    allowed = set(candidates) | {shortlist["current_anchor"], shortlist.get("mean_leader")}
    for entry in payload["rejected_candidates"]:
        if entry["node_id"] not in allowed:
            return f"rejected_candidates cites node {entry['node_id']} that was never offered"
    clusters = set((view.get("clusters") or {}))
    for finding in payload["curate_findings_used"]:
        if finding not in clusters:
            return f"rationale cites Curate finding {finding} that does not exist"
    if payload["injection_disposition"]["status"] == "used" and not payload["injection_disposition"]["reason"]:
        return "a used Round Injection must record why it applied"
    return None


def _window_basis_rejection(payload, shortlist, view):
    """A window selection separates facts from hypotheses and justifies a lower score."""
    basis = payload.get('selection_evidence')
    if not basis:
        return 'a window selection requires selection_evidence separating observed facts from hypotheses'
    if set(basis.get('evidence_node_ids', [])) - set(view['nodes']):
        return 'selection_evidence cites unknown evidence nodes'
    target = shortlist['current_anchor'] if payload['action'] == 'keep_anchor' else payload['selected_anchor']
    means = [finite_float((view['nodes'].get(identity, {}).get('aggregate_score') or {}).get('macro_mean'))
             for identity in [*shortlist['candidates'], shortlist['current_anchor']]]
    best = max((mean for mean in means if mean is not None), default=None)
    mean = finite_float((view['nodes'].get(target, {}).get('aggregate_score') or {}).get('macro_mean'))
    if best is not None and mean is not None and mean < best - 1e-12 and not (
            basis.get('score_tradeoff') and basis.get('follow_up_test')):
        return ('choosing a node below the formal Anchor or the highest-scoring candidate requires '
                'score_tradeoff and a concrete follow_up_test')
    return None


def _fallback_anchor(view: Mapping[str, Any], shortlist: Mapping[str, Any]) -> str | None:
    def ranking_key(node_id):
        complexity, retained_count, identity = _simplicity_key(view, node_id)
        simplicity = (complexity, identity) if shortlist.get('window_selection') else (complexity, retained_count, identity)
        return (-float(view['nodes'][node_id]['aggregate_score']['macro_mean']), *simplicity)
    ranked = sorted(shortlist['candidates'], key=ranking_key)
    if ranked:
        return ranked[0]
    return shortlist["current_anchor"]


def _anchor_outcome(
    selected: str | None,
    source: str,
    rationale: str,
    decision: Mapping[str, Any] | None,
    shortlist: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "selected_anchor": selected,
        "previous_anchor": shortlist["current_anchor"],
        "promoted": bool(selected and selected != shortlist["current_anchor"]),
        "source": source,
        "rationale": rationale,
        "decision": copy.deepcopy(dict(decision)) if decision else None,
        "shortlist": copy.deepcopy(dict(shortlist)),
        "decided_at": utc_now(),
    }


# --------------------------------------------------------------------------
# close_round
# --------------------------------------------------------------------------


def close_round(
    snapshot: Mapping[str, Any],
    completed_results: Sequence[Mapping[str, Any]],
    agent_decision: Mapping[str, Any] | None = None,
    *,
    evidence_view: Mapping[str, Any],
) -> dict[str, Any]:
    """Close one wave or round in two phases.

    Called without ``agent_decision`` the protocol freezes the Eligible
    Shortlist onto the snapshot so the caller can consult the Anchor Selector.
    Called again with that decision it validates the result, applies it or the
    fallback, and advances Layer, wave, and stage state.
    """
    if (snapshot['stage'] == 'research_in_depth' and not snapshot.get('pending_anchor_selection')
            and snapshot.get('active_plan') and snapshot['active_plan']['round'] <= snapshot['round']):
        return copy.deepcopy(snapshot)
    updated = advance(snapshot)
    if updated.get("locked"):
        raise CampaignError("the campaign is locked after hidden confirmation")
    view = evidence_view
    scope = _round_scope(updated, completed_results)

    if updated["campaign_status"] == "confirmation_pending":
        return _close_confirmation(updated, completed_results, view)

    if updated["stage"] == "discovery":
        # Discovery is a shallow screen. Its Top-8 and Top-4 gates are
        # deterministic, so no Anchor Selector is consulted here.
        return _advance_stage(_close_tickets(updated), view)

    if updated['stage'] == 'research_in_depth' and updated.get('pending_anchor_selection'):
        # A selection frozen inside a Depth round belongs to the retired protocol.
        # It is closed without changing the formal Anchor; the window boundary
        # selects under the current contract.
        for lineage_id, shortlist in sorted(updated['pending_anchor_selection'].items()):
            _apply_anchor(updated, view, lineage_id, _anchor_outcome(
                shortlist['current_anchor'], 'protocol_switch', RETIRED_SELECTION, None, shortlist),
                scope.get(lineage_id, []))
        return _advance_stage(_close_tickets(updated), view)

    if updated['stage'] == 'research_in_depth' and not updated.get('pending_anchor_selection'):
        if not round_complete(updated):
            raise CampaignError('close-round cannot cancel unfinished window tickets')
        updated = open_exploration_window(updated, view)
        exploration.sync_tickets(updated)
        lineage_id = updated['research_direction']['selected_lineage']
        lineage = updated['lineages'][lineage_id]
        counted = set(lineage['counted_children'])
        children = [identity for identity in scope.get(lineage_id, []) if identity not in counted
                    and view['nodes'].get(identity, {}).get('role') in {'improve', 'ablation'}]
        lineage['counted_children'].extend(children)
        lineage['children_used'] += len(children)
        updated = _advance_stage(_close_tickets(updated), view)
        window = exploration.selected_lineage(updated)['exploration_window']
        if exploration.used(window) >= exploration.WINDOW_LIMIT:
            try:
                exploration.end_window(updated, view)
            except ProtocolError as exc:
                raise CampaignError(str(exc)) from exc
        return updated

    if agent_decision is None:
        if updated.get('pending_anchor_selection'):
            return updated
        pending = {
            lineage_id: build_shortlist(
                updated, view, lineage_id=lineage_id, scope_node_ids=node_ids
            )
            for lineage_id, node_ids in scope.items()
        }
        if not pending:
            # Nothing was evaluated this round, so there is no Anchor decision
            # to make. Close deterministically rather than stall the campaign.
            return _advance_stage(_close_tickets(updated), view)
        updated["pending_anchor_selection"] = pending
        return updated

    pending = updated.get("pending_anchor_selection") or {}
    if not pending:
        raise CampaignError("no Eligible Shortlist is frozen; close the round without a decision first")
    decisions = (
        dict(agent_decision)
        if set(agent_decision) <= set(pending)
        else {lineage_id: agent_decision for lineage_id in pending}
    )

    for lineage_id, shortlist in sorted(pending.items()):
        outcome = resolve_anchor(updated, view, shortlist, decisions.get(lineage_id))
        _apply_anchor(updated, view, lineage_id, outcome, scope.get(lineage_id, []))

    return _advance_stage(_close_tickets(updated), view)


def _close_tickets(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Freeze the round: no ticket survives it and no injection carries over."""
    snapshot["pending_anchor_selection"] = None
    snapshot["round"] = int(snapshot["round"]) + 1
    snapshot["active_injection"] = None
    for ticket in snapshot["tickets"].values():
        if ticket.get("status") in {"pending", "reserved", "running"}:
            ticket["status"] = "cancelled"
    snapshot["slot_reservations"] = {}
    return snapshot


def _round_scope(
    snapshot: Mapping[str, Any], completed_results: Sequence[Mapping[str, Any]]
) -> dict[str, list[str]]:
    scope: dict[str, list[str]] = {}
    for result in completed_results:
        lineage_id = str(result["lineage_id"])
        node_id = str(result["node_id"])
        scope.setdefault(lineage_id, [])
        if node_id not in scope[lineage_id]:
            scope[lineage_id].append(node_id)
    return scope


def _apply_anchor(
    snapshot: dict[str, Any],
    view: Mapping[str, Any],
    lineage_id: str,
    outcome: Mapping[str, Any],
    wave_nodes: Sequence[str],
) -> None:
    lineage = snapshot["lineages"].get(lineage_id)
    if lineage is None:
        return
    selected = outcome["selected_anchor"]
    if selected:
        lineage["anchor"] = selected
    lineage["anchor_history"].append(
        {
            "round": int(snapshot["round"]),
            "anchor": lineage.get("anchor"),
            "promoted": bool(outcome["promoted"]),
            "source": outcome["source"],
            "reason": outcome["rationale"],
            "selector_action": (outcome.get('decision') or {}).get('action'),
        }
    )
    counted = set(lineage.setdefault("counted_children", []))
    children = [
        node_id
        for node_id in wave_nodes
        if (view["nodes"].get(node_id) or {}).get("role") in {"improve", "ablation"}
        and node_id not in counted
    ]
    lineage["counted_children"].extend(children)
    lineage["children_used"] = int(lineage["children_used"]) + len(children)
    if snapshot["stage"] != "development" or not lineage.get("active_layer"):
        return

    layer_id = str(lineage["active_layer"])
    lineage["waves_used"] = int(lineage["waves_used"]) + 1
    lineage["layer_waves"][layer_id] = int(lineage["layer_waves"].get(layer_id, 0)) + 1
    if outcome["promoted"]:
        lineage["layer_misses"][layer_id] = 0
    else:
        misses = int(lineage["layer_misses"].get(layer_id, 0))
        for node_id in children:
            node = view["nodes"].get(node_id) or {}
            if node.get("mechanism_result") == "inconclusive" and node_id not in lineage["followed_up"]:
                lineage["followed_up"].append(node_id)
                continue
            misses += 1
        lineage["layer_misses"][layer_id] = misses
    _progress_layer(snapshot, view, lineage, layer_id)


def _progress_layer(
    snapshot: Mapping[str, Any],
    view: Mapping[str, Any],
    lineage: dict[str, Any],
    layer_id: str,
) -> None:
    limit = int(snapshot["settings"]["layer_consecutive_miss_limit"])
    blueprint = (view.get("blueprints") or {}).get(lineage["lineage_id"])
    if blueprint is None:
        return
    planned = int(blueprint["planned_waves_by_layer"].get(layer_id, 1))
    consumed = int(lineage["layer_waves"].get(layer_id, 0))
    if int(lineage["layer_misses"].get(layer_id, 0)) >= limit:
        lineage["layer_status"][layer_id] = "exhausted"
    elif consumed >= planned:
        lineage["layer_status"][layer_id] = "closed"
    else:
        lineage["layer_status"][layer_id] = "active"
    if lineage["layer_status"].get(layer_id) in {"closed", "exhausted"}:
        lineage["active_layer"] = _next_layer(lineage, blueprint)
        if lineage["active_layer"]:
            lineage["layer_status"][lineage["active_layer"]] = "active"


def _advance_stage(snapshot: dict[str, Any], view: Mapping[str, Any]) -> dict[str, Any]:
    stage = snapshot["stage"]
    if stage == "discovery" and _discovery_complete(snapshot, view):
        return _screen_discovery(snapshot, view)
    if stage == "development":
        cap = int(snapshot["settings"]["development_max_children_per_lineage"])
        for lineage in snapshot["lineages"].values():
            if lineage["state"] != "development_active":
                continue
            blueprint = (view.get("blueprints") or {}).get(lineage["lineage_id"])
            layers_done = blueprint is not None and _next_layer(lineage, blueprint) is None
            if layers_done or int(lineage["children_used"]) >= cap:
                lineage["state"] = "development_complete"
                lineage["completion_reason"] = "blueprint_complete" if layers_done else "child_cap"
        active = [
            lineage
            for lineage in snapshot["lineages"].values()
            if lineage["state"] == "development_active"
        ]
        if not active:
            snapshot["campaign_status"] = "awaiting_human_selection"
    return snapshot


def _close_confirmation(
    snapshot: dict[str, Any],
    completed_results: Sequence[Mapping[str, Any]],
    view: Mapping[str, Any],
) -> dict[str, Any]:
    # The confirmation batch is an ordinary round: it closes, so a failed hidden
    # seed can be planned again and knowledge ingestion sees a settled boundary.
    snapshot = _close_tickets(snapshot)
    seeds = list(snapshot["settings"]["confirmation_seeds"])
    record = snapshot.get("confirmation") or {"completed_seeds": []}
    for result in completed_results:
        # Only a successful replica retires a hidden seed; a failed one is rerun.
        for seed in result.get("completed_seeds") or []:
            if seed in seeds and seed not in record["completed_seeds"]:
                record["completed_seeds"].append(int(seed))
    record["completed_seeds"] = sorted(record["completed_seeds"])
    snapshot["confirmation"] = record
    if set(record["completed_seeds"]) == set(seeds):
        snapshot["campaign_status"] = "complete"
        snapshot["locked"] = True
        for lineage in snapshot["lineages"].values():
            if lineage["state"] == "research_in_depth":
                lineage["state"] = "complete"
    return snapshot


# --------------------------------------------------------------------------
# Human control
# --------------------------------------------------------------------------


def apply_human_action(
    snapshot: Mapping[str, Any], action: Mapping[str, Any], *, evidence_view: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Apply one human-only transition to the campaign.

    A human opens and stops deep research, may set an optional Research Brief,
    injects one round of advisory context, adjusts future budgets, and nominates
    the final node. A human cannot rewrite completed evidence or a frozen round.
    """
    payload = validate_payload("human_action", dict(action), label="human action")
    updated = advance(snapshot)
    if updated.get("locked"):
        raise CampaignError("the campaign is locked after hidden confirmation")
    name = payload["action"]
    handler = {
        "select_anchor": lambda state, request: _human_select_anchor(state, request, evidence_view),
        "select_lineage": _human_select_lineage,
        "revise_research_brief": _human_revise_brief,
        "round_injection": _human_inject,
        "adjust_budget": _human_adjust_budget,
        "acknowledge_saturation": _human_acknowledge,
        "stop_research_in_depth": _human_stop,
        "nominate_final_node": _human_nominate,
    }[name]
    handler(updated, payload)
    updated["human_actions"].append(
        {
            "action": name,
            "author": payload.get("author"),
            "submitted_at": payload.get("submitted_at") or utc_now(),
            "round": int(updated["round"]),
        }
    )
    return updated


def require_anchor_reselection(snapshot, view, *, require_ended=True):
    """Check a settled window boundary; human selection can close an open window."""
    if snapshot.get('locked'):
        raise CampaignError('the campaign is locked after hidden confirmation')
    if snapshot['stage'] != 'research_in_depth' or snapshot['campaign_status'] != 'research_in_depth':
        raise CampaignError('Anchor reselection is available only in Research in Depth')
    if (not round_complete(snapshot) or snapshot.get('pending_anchor_selection')
            or (snapshot.get('active_plan') or {}).get('round', 0) > snapshot['round']):
        raise CampaignError('Anchor reselection requires a frozen round boundary')
    lineage_id = snapshot['research_direction']['selected_lineage']
    lineage = snapshot['lineages'][lineage_id]
    window = lineage.get('exploration_window')
    if require_ended and (not window or window['status'] != 'awaiting_selection'):
        raise CampaignError('reselect-anchor requires an ended exploration window')
    if window:
        try:
            exploration.require_settled(copy.deepcopy(snapshot), view)
        except ProtocolError as exc:
            raise CampaignError(str(exc)) from exc
    return lineage_id


def reselect_anchor(snapshot, view, shortlist, decision):
    lineage_id = require_anchor_reselection(snapshot, view)
    if not shortlist.get('window_selection') or shortlist.get('contract') != DEPTH_SELECTION_CONTRACT:
        raise CampaignError(RETIRED_SELECTION)
    if shortlist['window_selection']['window_id'] != snapshot['lineages'][lineage_id]['exploration_window']['window_id']:
        raise CampaignError('frozen shortlist belongs to another exploration window')
    if not shortlist['candidates']:
        raise CampaignError('no eligible window candidate; use human select_anchor or stop_research_in_depth')
    if shortlist['current_anchor'] != snapshot['lineages'][lineage_id]['anchor']:
        raise CampaignError('frozen reselection shortlist belongs to a different Anchor')
    outcome = resolve_anchor(snapshot, view, shortlist, decision)
    updated = advance(snapshot)
    _apply_anchor(updated, view, lineage_id, outcome, [])
    entry = updated['lineages'][lineage_id]['anchor_history'][-1]
    entry.update(source='selector', boundary_reselection=True, resolution_source=outcome['source'],
                 window_id=shortlist['window_selection']['window_id'])
    exploration.finish_window(updated, shortlist, outcome)
    return updated


def _human_select_anchor(snapshot, action, view):
    if view is None:
        raise CampaignError('human select_anchor requires an evidence view')
    lineage_id = require_anchor_reselection(snapshot, view, require_ended=False)
    if not str(action.get('selection_rationale') or '').strip():
        raise CampaignError('human select_anchor requires a selection_rationale')
    selected = action.get('selected_anchor')
    node = view['nodes'].get(selected)
    if node is None:
        raise CampaignError('human select_anchor requires a known selected_anchor')
    reason = _depth_basic_reason(snapshot, node, lineage_id)
    if reason:
        raise CampaignError(f'human selected_anchor {selected}: {reason}')
    if not snapshot['lineages'][lineage_id].get('exploration_window'):
        exploration.open_window(snapshot)
    exploration.require_settled(snapshot, view)
    lineage = snapshot['lineages'][lineage_id]
    previous = lineage['anchor']
    comparison = exploration.paired_comparison(snapshot, view, selected, previous)
    if not comparison['paired_complete'] or not comparison['task_safe']:
        raise CampaignError('human selected_anchor must pass paired task safety against the formal Anchor')
    reference = finite_float((view['nodes'].get(previous, {}).get('aggregate_score') or {}).get('macro_mean'))
    if reference is None or node['aggregate_score']['macro_mean'] < reference - DEPTH_SCORE_TOLERANCE - 1e-12:
        raise CampaignError(f'human selected_anchor is more than the {DEPTH_SCORE_TOLERANCE} score tolerance below the formal Anchor')
    shortlist = _build_window_shortlist(snapshot, view, lineage_id)
    lineage['anchor'] = selected
    lineage['anchor_history'].append({'round': int(snapshot['round']), 'anchor': selected,
        'promoted': selected != previous, 'source': 'human', 'reason': action.get('selection_rationale'),
        'selector_action': 'select_anchor', 'boundary_reselection': True,
        'window_id': lineage['exploration_window']['window_id']})
    exploration.finish_window(snapshot, shortlist, {})


def _human_select_lineage(snapshot: dict[str, Any], action: Mapping[str, Any]) -> None:
    """Open Research in Depth on one lineage.

    A lineage and an audit-only rationale are all that is required. A Research
    Brief and must-preserve constraints are optional, and their absence cannot
    block the stage.
    """
    if snapshot["campaign_status"] != "awaiting_human_selection":
        raise CampaignError("lineage selection is only available at the human gate after Development")
    lineage_id = action.get("selected_lineage")
    if lineage_id not in snapshot["lineages"]:
        raise CampaignError(f"unknown Method Lineage {lineage_id}")
    if snapshot["lineages"][lineage_id]["state"] != "development_complete":
        raise CampaignError(f"lineage {lineage_id} did not complete Development")
    rationale = (action.get("selection_rationale") or "").strip()
    if not rationale:
        raise CampaignError(
            "selecting a lineage requires a Selection Rationale explaining the choice"
        )
    snapshot["research_direction"] = {
        "selected_lineage": lineage_id,
        "research_brief": _normalized_brief(action.get("research_brief")),
        "must_preserve": _normalized_constraints(action.get("must_preserve")),
        "opened_at": utc_now(),
    }
    # The text belongs to the human-action audit log. Keeping it out of the
    # snapshot is what makes "never a scientific planning input" structural:
    # an agent that reads the campaign snapshot cannot find it.
    snapshot["selection_rationale"] = {
        "recorded": True,
        "author": action.get("author"),
        "recorded_at": utc_now(),
    }
    for other_id, lineage in snapshot["lineages"].items():
        if other_id == lineage_id:
            lineage["state"] = "research_in_depth"
        elif lineage["state"] == "development_complete":
            lineage["state"] = "frozen_not_selected"
    snapshot["stage"] = "research_in_depth"
    snapshot["campaign_status"] = "research_in_depth"


def _human_revise_brief(snapshot: dict[str, Any], action: Mapping[str, Any]) -> None:
    """Create, revise, or remove the optional Research Brief and constraints."""
    direction = snapshot.get("research_direction")
    if not direction:
        raise CampaignError("no lineage has been selected for Research in Depth")
    if not round_complete(snapshot) or snapshot.get("pending_anchor_selection"):
        raise CampaignError("the Research Brief may change only at a frozen round boundary")
    if "research_brief" in action:
        direction["research_brief"] = _normalized_brief(action["research_brief"])
    if "must_preserve" in action:
        direction["must_preserve"] = _normalized_constraints(action["must_preserve"])
    direction["revised_at"] = utc_now()


def _normalized_brief(value: Any) -> str | None:
    """An omitted or cleared Research Brief normalizes to null."""
    text = (value or "").strip()
    if not text:
        return None
    if len(text) < 20:
        raise CampaignError(
            "a supplied Research Brief must state an objective or mechanism direction; "
            "omit it entirely to run without one"
        )
    return text


def _normalized_constraints(value: Any) -> list[str]:
    """An omitted or cleared must-preserve list normalizes to an empty list."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise CampaignError("must_preserve must be a list of constraints")
    constraints = [str(item).strip() for item in value if str(item).strip()]
    for constraint in constraints:
        if len(constraint) < 5:
            raise CampaignError(f"must-preserve constraint {constraint!r} is not a constraint")
    return constraints


def _human_inject(snapshot: dict[str, Any], action: Mapping[str, Any]) -> None:
    text = (action.get("injection_text") or "").strip()
    if not text:
        raise CampaignError("a Round Injection needs advisory text")
    snapshot["active_injection"] = {
        "injection_id": f"inj-{int(snapshot['round']) + 1:04d}",
        "text": text,
        "author": action.get("author"),
        "round": int(snapshot["round"]) + 1,
        "submitted_at": utc_now(),
    }


def _human_adjust_budget(snapshot: dict[str, Any], action: Mapping[str, Any]) -> None:
    if not round_complete(snapshot) or snapshot.get("pending_anchor_selection"):
        raise CampaignError("budgets change only at a frozen scheduling boundary")
    updates = dict(action.get("budget_updates") or {})
    adjustable = {
        "development_max_children_per_lineage",
        "deep_research_soft_round_budget",
        "assigned_gpu_ids",
    }
    unknown = sorted(set(updates) - adjustable)
    if unknown:
        raise CampaignError(f"these settings are not human-adjustable: {unknown}")
    settings = dict(snapshot["settings"])
    settings.update(updates)
    snapshot["settings"] = normalize_settings(settings)
    snapshot["settings_hash"] = settings_hash(snapshot["settings"])


def _human_acknowledge(snapshot: dict[str, Any], _action: Mapping[str, Any]) -> None:
    if not snapshot.get("saturation_notice"):
        raise CampaignError("no saturation warning is open")
    snapshot["saturation_notice"] = None


def _human_stop(snapshot: dict[str, Any], _action: Mapping[str, Any]) -> None:
    if snapshot["campaign_status"] != "research_in_depth":
        raise CampaignError("Research in Depth is not active")
    snapshot["campaign_status"] = "confirmation_pending"
    snapshot["stopped_at"] = utc_now()


def _human_nominate(snapshot: dict[str, Any], action: Mapping[str, Any]) -> None:
    if snapshot["campaign_status"] != "confirmation_pending":
        raise CampaignError("nominate the final node only after Research in Depth is stopped")
    node_id = action.get("nominated_node")
    if not node_id:
        raise CampaignError("hidden confirmation requires one nominated Algorithm Node")
    snapshot["nominated_node"] = str(node_id)
    snapshot["confirmation"] = {"completed_seeds": [], "nominated_at": utc_now()}
    for lineage in snapshot["lineages"].values():
        if lineage["state"] == "research_in_depth":
            lineage["state"] = "confirmation_pending"


# --------------------------------------------------------------------------
# Ticket bookkeeping used by the CLI adapter
# --------------------------------------------------------------------------


def register_plan(snapshot: Mapping[str, Any], work_plan: Mapping[str, Any]) -> dict[str, Any]:
    active = snapshot.get('active_plan') or {}
    if active.get('round') == work_plan['round']:
        if active.get('plan_hash') != work_plan['plan_hash']:
            raise CampaignError('cannot replace an already registered plan')
        return copy.deepcopy(snapshot)
    if active.get('round', 0) > snapshot['round']:
        raise CampaignError('close the active batch before registering descendants')
    if work_plan['round'] != snapshot['round'] + 1:
        raise CampaignError('plan round does not match the current frozen boundary')
    updated = advance(snapshot)
    if updated.get("pending_anchor_selection"):
        raise CampaignError("close the open Anchor decision before starting a new round")
    if updated['campaign_status'] == 'research_in_depth' and (updated.get('profile_epoch') or {}).get('baselined'):
        try:
            window = exploration.open_window(updated)
            if work_plan.get('exploration_window_id') not in (None, window['window_id']):
                raise CampaignError('plan targets a different exploration window')
            exploration.register(updated, work_plan['tickets'], work_plan.get('window_reservations'),
                                 work_plan.get('window_releases', []))
            window['ablation_mechanism_ids'] = sorted(set(window['ablation_mechanism_ids']) |
                                                     set(work_plan.get('window_ablation_mechanisms', [])))
            window['ablation_required'] = bool(window['ablation_mechanism_ids'])
            window['ablation_requires_target'] = work_plan.get('window_ablation_requires_target', False)
            lineage = exploration.selected_lineage(updated)
            for ticket in work_plan['tickets']:
                if ticket['kind'] == 'recovery':
                    lineage.setdefault('recovery_registrations', {})[ticket['ticket_id']] = {
                        'origin': ticket['recovery_origin'], 'node_id': None}
        except ProtocolError as exc:
            raise CampaignError(str(exc)) from exc
    updated["tickets"] = {ticket["ticket_id"]: dict(ticket) for ticket in work_plan["tickets"]}
    updated["slot_reservations"] = {}
    updated["active_plan"] = {
        "round": work_plan["round"],
        "plan_hash": work_plan["plan_hash"],
        "suggestion_batch_size": work_plan["suggestion_batch_size"],
        "task_timeout_seconds": work_plan["task_timeout_seconds"],
        "node_timeout_seconds": work_plan["node_timeout_seconds"],
    }
    return updated


def reserve_ticket(snapshot: Mapping[str, Any], slot: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Assign the next pending ticket to one idle Execution Slot."""
    updated = advance(snapshot)
    existing = updated["slot_reservations"].get(str(slot))
    if existing:
        return updated, dict(updated["tickets"][existing])
    pending = [
        ticket
        for ticket in updated["tickets"].values()
        if ticket.get("status") == "pending"
    ]
    if not pending:
        raise CampaignError("the active round has no pending Research Ticket")
    ticket = min(pending, key=lambda item: str(item["ticket_id"]))
    ticket["status"] = "reserved"
    ticket["slot"] = int(slot)
    updated["slot_reservations"][str(slot)] = ticket["ticket_id"]
    return updated, dict(ticket)


def complete_ticket(
    snapshot: Mapping[str, Any],
    ticket_id: str,
    node_id: str,
    execution_status: str,
    completed_seeds: Sequence[int] | None = None,
) -> dict[str, Any]:
    updated = advance(snapshot)
    ticket = updated["tickets"].get(ticket_id)
    if ticket is None:
        raise CampaignError(f"unknown Research Ticket {ticket_id}")
    ticket["status"] = "completed" if execution_status == "ok" else "failed"
    ticket["node_id"] = node_id
    ticket["execution_status"] = execution_status
    ticket["completed_seeds"] = sorted(
        int(seed) for seed in (completed_seeds if completed_seeds is not None else [])
    )
    ticket['execution_started'] = True
    exploration.sync_tickets(updated)
    if ticket.get("slot") is not None:
        updated["slot_reservations"].pop(str(ticket["slot"]), None)

    lineage = updated["lineages"].get(str(ticket["lineage_id"]))
    if lineage is None:
        return updated
    if ticket_id in lineage.get('recovery_registrations', {}):
        lineage['recovery_registrations'][ticket_id]['node_id'] = node_id
    if execution_status == "ok":
        lineage["recovery_target"] = None
        if updated["stage"] == "discovery" and ticket["kind"] == "recovery":
            # Discovery already distinguishes root repair from Improve repair
            # through the ticket's structural role. Replace the repaired member
            # even when replication left its failed predecessor in the pair.
            pair_key = (
                "first_improve_node" if ticket.get("role") == "structural" else "root_node"
            )
            lineage[pair_key] = node_id
        elif not lineage.get("root_node") and ticket["kind"] in {"draft", "recovery"}:
            lineage["root_node"] = node_id
        elif (
            updated["stage"] == "discovery"
            and not lineage.get("first_improve_node")
            and ticket["kind"] in {"improve", "recovery"}
        ):
            lineage["first_improve_node"] = node_id
        return updated

    # Preserve the repair target and historical failure count. The count is
    # diagnostic only: it must not eliminate a lineage or advance its stage.
    # A failed attempt never satisfies the Discovery pair.
    lineage["recovery_target"] = node_id
    lineage["recovery_attempts"] = int(lineage["recovery_attempts"]) + 1
    if ticket["kind"] in {"improve", "ablation"} and node_id not in lineage["counted_children"]:
        # A Child that crashed still spent an experiment slot, so the lineage
        # cap remains a real bound rather than something failures can evade.
        lineage["counted_children"].append(node_id)
        lineage["children_used"] = int(lineage["children_used"]) + 1
    return updated


def rebaseline_anchor(
    snapshot: Mapping[str, Any], lineage_id: str, node_id: str
) -> dict[str, Any]:
    """Adopt the re-evaluated Anchor for a newly opened profile epoch.

    The old Anchor's evidence was gathered under a different oracle batch and
    timeout profile, so it is not comparable. This is the one Anchor change with
    no shortlist, which is exactly why it still records an audit row.
    """
    updated = advance(snapshot)
    epoch = updated.get("profile_epoch")
    if not epoch:
        raise CampaignError("no profile epoch is open to baseline")
    lineage = updated["lineages"].get(lineage_id)
    if lineage is None:
        raise CampaignError(f"unknown Method Lineage {lineage_id}")
    epoch["baselined"] = True
    epoch["baseline_node"] = node_id
    lineage["anchor"] = node_id
    lineage["anchor_history"].append(
        {
            "round": int(updated["round"]),
            "anchor": node_id,
            "promoted": True,
            "source": "profile_baseline",
            "reason": (
                f"re-evaluated under profile epoch {epoch['epoch']} at oracle batch "
                f"{epoch['suggestion_batch_size']}"
            ),
        }
    )
    return updated


def open_profile_epoch(
    snapshot: Mapping[str, Any], batch_size: int, *, rationale: str
) -> dict[str, Any]:
    """Freeze the Agent's oracle feedback batch for the next profile epoch."""
    updated = advance(snapshot)
    allowed = updated["settings"]["suggestion_batch_size_by_stage"]["research_in_depth"][
        "agent_choice"
    ]
    if int(batch_size) not in allowed:
        raise CampaignError(f"oracle suggestion batch must be one of {allowed}")
    previous = updated.get("profile_epoch") or {}
    updated["profile_epoch"] = {
        "epoch": int(previous.get("epoch", 0)) + 1,
        "suggestion_batch_size": int(batch_size),
        "baselined": False,
        "rationale": rationale,
        "opened_at": utc_now(),
    }
    return updated


def round_complete(snapshot: Mapping[str, Any]) -> bool:
    return all(
        ticket.get("status") in TERMINAL_TICKET_STATES
        for ticket in snapshot["tickets"].values()
    )


def round_closed(snapshot: Mapping[str, Any]) -> bool:
    """Whether the registered round has closed, so closing again changes nothing."""
    return (not snapshot.get('pending_anchor_selection')
            and int((snapshot.get('active_plan') or {}).get('round', 0)) <= int(snapshot['round']))


def note_saturation(snapshot: Mapping[str, Any], report: Mapping[str, Any]) -> dict[str, Any]:
    """Record a saturation warning without ever stopping the stage.

    Curate may report saturation, and the campaign may pass its soft round
    budget. Both are warnings a human reads; neither ends Research in Depth.
    """
    updated = advance(snapshot)
    reasons: list[str] = []
    if report.get("status") == "saturated":
        reasons.append(str(report.get("reason")))
    budget = updated["settings"].get("deep_research_soft_round_budget")
    if budget and updated["stage"] == "research_in_depth" and int(updated["round"]) >= int(budget):
        reasons.append(
            f"the campaign has run {updated['round']} rounds against a soft budget of {budget}"
        )
    if reasons:
        updated["saturation_notice"] = {
            "reason": "; ".join(reasons),
            "round": int(updated["round"]),
            "noted_at": utc_now(),
        }
    return updated


def _node(view: Mapping[str, Any], node_id: Any) -> dict[str, Any] | None:
    if not node_id:
        return None
    node = (view.get("nodes") or {}).get(str(node_id))
    return dict(node) if isinstance(node, Mapping) else None


def _is_ok(node: Mapping[str, Any]) -> bool:
    return bool(node.get("evaluations")) and node.get("execution_status") == "ok"
