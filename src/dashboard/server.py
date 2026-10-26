#!/usr/bin/env python3
"""Read-only viewer for one Agent-Directed Research Graph campaign.

The server reads the durable protocol artifacts under ``runs/RUN_TAG/policy/``
and serves them to the static frontend. It never writes campaign state and never
interprets research merit; every number here was computed by the protocol.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.protocol.policy_core import ProtocolError, read_json, utc_now  # noqa: E402
from src.protocol.policy_core.evidence import Ledger  # noqa: E402
from src.protocol.policy_core.execution import iter_summaries  # noqa: E402

STATIC_ROOT = Path(__file__).resolve().parent / "static"
RUN_TAG_PATTERN = re.compile(r"[A-Za-z0-9._-]+")
NODE_ID_PATTERN = re.compile(r"n-[0-9a-f]{12}")
CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}
STATUS_LABEL = {"ok": "OK", "buggy": "BUGGY", "retryable": "RETRYABLE"}
STATUS_RANK = ("buggy", "retryable", "missing", "ok")
LOG_TAIL_LINES = 240
LOG_TAIL_BYTES = 96_000


@dataclass(frozen=True)
class Check:
    """One rendered validation note about a node."""

    severity: str
    message: str
    code: str

    def as_dict(self) -> dict[str, str]:
        return {"severity": self.severity, "message": self.message, "code": self.code}


# --------------------------------------------------------------------------
# Campaign discovery
# --------------------------------------------------------------------------


def list_run_tags(repo: Path) -> list[str]:
    runs = repo / "runs"
    if not runs.is_dir():
        return []
    return sorted(
        child.name
        for child in runs.iterdir()
        if child.is_dir() and (child / "policy" / "snapshot.json").is_file()
    )


def select_run_tag(repo: Path, requested: str | None) -> str | None:
    available = list_run_tags(repo)
    if requested and RUN_TAG_PATTERN.fullmatch(requested) and requested in available:
        return requested
    return available[-1] if available else None


def policy_root(repo: Path, run_tag: str) -> Path:
    return repo / "runs" / run_tag / "policy"


# --------------------------------------------------------------------------
# Node projection
# --------------------------------------------------------------------------


def load_nodes(root: Path) -> dict[str, dict[str, Any]]:
    nodes: dict[str, dict[str, Any]] = {}
    for path in sorted((root / "nodes").glob("n-*.json")):
        record = read_json(path)
        if isinstance(record, dict):
            nodes[str(record["node_id"])] = record
    return nodes


TICKET_ROUND_PATTERN = re.compile(r"r(\d+)-")


def node_provenance(root: Path, snapshot: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Which ticket produced each node, in which round and exploration window.

    The first ``ticket_recorded`` event for a node is the ticket that created it;
    later ones (replication, baseline) re-evaluate the same implementation. The
    round is the planned round encoded in that ticket ID, not the closed round
    stamped on the event.
    """
    provenance: dict[str, dict[str, Any]] = {}
    path = root / "events.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        detail = event.get("detail") or {}
        if event.get("event") != "ticket_recorded" or not detail.get("node_id"):
            continue
        ticket_id = str(detail.get("ticket_id") or "")
        entry = provenance.setdefault(str(detail["node_id"]), {"ticket_id": ticket_id, "tickets": []})
        if ticket_id and ticket_id not in entry["tickets"]:
            entry["tickets"].append(ticket_id)
    # Tickets the snapshot still holds cover a node whose record event is absent.
    pending = sorted((snapshot.get("tickets") or {}).values(), key=lambda ticket: str(ticket.get("ticket_id") or ""))
    for ticket in pending:
        node_id, ticket_id = str(ticket.get("node_id") or ""), str(ticket.get("ticket_id") or "")
        if node_id and ticket_id:
            entry = provenance.setdefault(node_id, {"ticket_id": ticket_id, "tickets": []})
            if ticket_id not in entry["tickets"]:
                entry["tickets"].append(ticket_id)
    for entry in provenance.values():
        match = TICKET_ROUND_PATTERN.match(entry["ticket_id"])
        entry["round"] = int(match.group(1)) if match else None
    for lineage in (snapshot.get("lineages") or {}).values():
        windows = [*(lineage.get("exploration_history") or []), lineage.get("exploration_window") or {}]
        for window in windows:
            for ticket in (window.get("tickets") or {}).values():
                entry = provenance.get(str(ticket.get("node_id") or ""))
                if entry is not None and entry.get("window_id") is None:
                    entry["window_id"] = window.get("window_id")
    return provenance


def load_replicas(root: Path, node_id: str) -> list[dict[str, Any]]:
    replicas = []
    for path in sorted((root / "replicas" / node_id).glob("seed-*.json")):
        record = read_json(path)
        if isinstance(record, dict):
            replicas.append(record)
    return replicas


def node_checks(record: Mapping[str, Any]) -> list[Check]:
    """Surface exactly what the protocol already decided about this node."""
    checks: list[Check] = []
    aggregate = record.get("aggregate_score") or {}
    if record.get("execution_status") != "ok":
        checks.append(
            Check("error", f"Evaluation status is {record.get('execution_status')}.", "status")
        )
    if not aggregate.get("complete"):
        seeds = len(record.get("evaluations") or [])
        checks.append(Check("warn", f"Only {seeds} Evaluation Replicas recorded.", "replicas"))
    if not record.get("receipts_valid", True):
        checks.append(
            Check("error", "An oracle receipt does not prove budget compliance.", "oracle_receipt")
        )
    if not record.get("task_safe", True):
        checks.append(
            Check("error", "Material regression on a non-degenerate task.", "task_regression")
        )
    if record.get("mechanism_result") == "refuted":
        checks.append(Check("warn", "The intended mechanism did not activate.", "refuted"))
    if record.get("mechanism_result") == "confirmed" and record.get("anchor_eligibility") in {
        "rejected",
        "inconclusive",
    }:
        checks.append(
            Check("info", "Confirmed mechanism held as a Knowledge-only Finding.", "knowledge_only")
        )
    return checks


def method_provenance(proposal: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The Idea role's citations for the Method Lineage this node belongs to.

    The protocol records the starting method once on the lineage. Later C-stage
    method changes and their research sources are shown separately on the node.
    """
    method_name = str(proposal.get("method_name") or "the bound method")
    references = []
    for reference in proposal.get("references") or []:
        if not isinstance(reference, Mapping):
            continue
        citation = str(reference.get("citation") or "").strip()
        url = reference.get("url")
        references.append(
            {
                "title": citation or str(url or "Untitled reference"),
                "citation": citation,
                "url": str(url) if url else "",
                "kind": str(reference.get("kind") or "reference"),
                "supports": method_name,
            }
        )
    return references


def research_use(record: Mapping[str, Any]) -> str:
    """How the protocol may use this node, in the protocol's own vocabulary."""
    eligibility = str(record.get("anchor_eligibility") or "not recorded")
    mechanism = str(record.get("mechanism_result") or "not analysed")
    return f"{eligibility} anchor / mechanism {mechanism}"


def finding_text(activation: Mapping[str, Any]) -> str:
    """The node's finding as prose, preferring the summary written for people.

    A node analysed before the ``finding_summary`` field existed has only its
    implementation receipt. Showing that is worse than showing nothing, so it is
    labelled for what it is rather than passed off as a finding.
    """
    summary = activation.get("finding_summary")
    if isinstance(summary, Mapping):
        parts = [str(summary.get(key) or "").strip() for key in ("results", "insights")]
        joined = "\n\n".join(part for part in parts if part)
        if joined:
            return joined
    return ""


def project_node(
    record: Mapping[str, Any],
    root: Path,
    anchors: Mapping[str, str],
    lineages: Mapping[str, Any] | None = None,
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    node_id = str(record["node_id"])
    origin = (provenance or {}).get(node_id) or {}
    aggregate = record.get("aggregate_score") or {}
    intent = record.get("research_intent") or {}
    activation = record.get("activation_evidence") or {}
    execution_status = str(record.get("execution_status") or "unknown")
    lineage_id = record.get("lineage_id")
    lineage = ((lineages or {}).get(str(lineage_id or "")) or {}) if lineage_id else {}
    proposal = lineage.get("method_proposal") or {}
    method_name = str(proposal.get("method_name") or "")
    signature = str(intent.get("mechanism_signature") or record.get("mechanism_signature") or "")
    branches = [value for value in (lineage_id, method_name, record.get("layer_id")) if value]
    return {
        "id": node_id,
        "short_id": node_id[2:8],
        "parent": record.get("parent_id"),
        "lineage_id": lineage_id,
        "stage": record.get("stage"),
        "round": origin.get("round"),
        "ticket_id": origin.get("ticket_id"),
        "tickets": origin.get("tickets") or [],
        "window_id": origin.get("window_id"),
        "operator": record.get("role"),
        "layer_id": record.get("layer_id"),
        "profile_epoch": record.get("profile_epoch"),
        "code_hash": record.get("code_hash"),
        "device": "cuda",
        "status": STATUS_LABEL.get(execution_status, "UNKNOWN"),
        "status_key": execution_status if execution_status in STATUS_LABEL else "unknown",
        "score": aggregate.get("macro_mean"),
        "score_std": aggregate.get("macro_std"),
        "seeds": record.get("evaluations") or [],
        "seed_scores": aggregate.get("seed_scores") or {},
        "per_task": aggregate.get("per_task_mean") or {},
        "paired_delta": (aggregate.get("paired_delta_versus_anchor") or {}).get("macro_mean"),
        "mechanism_result": record.get("mechanism_result"),
        "anchor_eligibility": record.get("anchor_eligibility"),
        "is_anchor": node_id in set(anchors.values()),
        # The plan, written before the run: the method it builds on and what is
        # new here. A node pre-registered before the field existed has only its
        # mechanism prose, which is carried separately rather than relabelled.
        "approach": intent.get("approach") or None,
        "observed_bottleneck": str(intent.get("observed_bottleneck") or ""),
        "literature_review": intent.get("literature_review") or None,
        "method_change": intent.get("method_change") or None,
        "hypothesis": str(intent.get("mechanism") or ""),
        # The finding a person reads, and the audit trail behind it, kept apart.
        "finding_summary": activation.get("finding_summary") or None,
        "finding": finding_text(activation),
        "implementation_receipt": str(activation.get("implementation_receipt") or ""),
        "molecular": record.get("molecular_assessment") or None,
        "pair": signature,
        "method_name": method_name,
        "method_thesis": str(proposal.get("method_thesis") or ""),
        "method_tags": proposal.get("method_tags") or {},
        "method_references": method_provenance(proposal),
        "branches": branches,
        "research_trust": research_use(record),
        "retained_mechanisms": record.get("retained_mechanisms") or [],
        "source_complexity": record.get("source_complexity"),
        "oracle_calls": record.get("oracle_usage"),
        "checks": [check.as_dict() for check in node_checks(record)],
        "artifact_dir": str(root.parent / "nodes" / node_id),
    }


def _mean(values: list[Any]) -> float | None:
    numbers = [float(value) for value in values if isinstance(value, (int, float))]
    return sum(numbers) / len(numbers) if numbers else None


def _worst_status(statuses: list[str]) -> str:
    for candidate in STATUS_RANK:
        if candidate in statuses:
            return candidate
    return "missing"


def node_task_table(
    repo: Path,
    run_tag: str,
    node_id: str,
    task_ids: list[str],
    counted_seeds: set[int],
    seed_kinds: Mapping[int, str] | None = None,
) -> list[dict[str, Any]]:
    """One row per benchmark task, with the evaluator's own per-task numbers.

    ``initial_top1``, ``final_top1`` and ``auc`` are recorded by the evaluator in
    ``runs/RUN_TAG/nodes/NODE_ID/seed-N/summary.json``; the node record keeps only
    the macro score and the per-task final mean. A row averages exactly the seeds
    the protocol counted, which is why its ``final_top1`` reproduces the node's
    own ``per_task_mean``. A seed whose Evaluation Replica failed still appears
    under ``per_seed``, marked uncounted, so nothing recorded is hidden.

    ``per_seed`` carries each seed's own numbers beside the mean, because a
    three-seed mean hides whether the seeds agreed. It also carries
    ``seed_kind``, so a reader can tell a Search Seed from a Confirmation Seed
    rather than inferring it from the number.
    """
    kinds = dict(seed_kinds or {})
    artifact_root = repo / "runs" / run_tag / "nodes" / node_id
    by_task: dict[str, list[dict[str, Any]]] = {}
    for seed, summary in iter_summaries(artifact_root):
        for entry in summary.get("tasks") or []:
            if not isinstance(entry, Mapping):
                continue
            name = str(entry.get("task") or "")
            if not name:
                continue
            status = str(entry.get("status") or "missing")
            by_task.setdefault(name, []).append(
                {
                    "seed": seed,
                    "seed_kind": kinds.get(seed, "search"),
                    "status": status,
                    "counted": seed in counted_seeds and status == "ok",
                    "initial_top1": entry.get("initial_top1"),
                    "final_top1": entry.get("final_top1"),
                    "auc": entry.get("auc"),
                    "improvement": entry.get("improvement"),
                    "oracle_calls": entry.get("oracle_calls"),
                    "error": str(entry.get("error") or ""),
                }
            )

    ordered = [task for task in task_ids if task in by_task]
    ordered += [task for task in sorted(by_task) if task not in set(task_ids)]
    ordered += [task for task in task_ids if task not in by_task]

    rows = []
    for name in ordered:
        seeds = sorted(by_task.get(name, []), key=lambda item: item["seed"])
        counted = [item for item in seeds if item["counted"]]
        rows.append(
            {
                "task": name,
                "status": _worst_status([item["status"] for item in seeds]),
                "seeds_scored": len(counted),
                "seeds_recorded": len(seeds),
                "uncounted_seeds": [item["seed"] for item in seeds if not item["counted"]],
                "initial_top1": _mean([item["initial_top1"] for item in counted]),
                "final_top1": _mean([item["final_top1"] for item in counted]),
                "auc": _mean([item["auc"] for item in counted]),
                "improvement": _mean([item["improvement"] for item in counted]),
                "errors": sorted({item["error"] for item in seeds if item["error"]}),
                "per_seed": seeds,
            }
        )
    return rows


def read_log_tail(path: Path) -> str:
    """A bounded tail of one evaluator run log; the viewer never streams a file."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - LOG_TAIL_BYTES))
            body = handle.read()
    except OSError:
        return ""
    text = body.decode("utf-8", errors="replace")
    if size > LOG_TAIL_BYTES:
        text = text.split("\n", 1)[-1]
    lines = text.splitlines()[-LOG_TAIL_LINES:]
    return "\n".join(lines)


def layout(nodes: list[dict[str, Any]]) -> None:
    """Assign depth, children, and grid coordinates for the graph view."""
    by_id = {node["id"]: node for node in nodes}
    children: dict[str, list[str]] = {node["id"]: [] for node in nodes}
    for node in nodes:
        parent = node.get("parent")
        if parent in children:
            children[parent].append(node["id"])

    known: dict[str, int] = {}

    def depth_of(node_id: str) -> int:
        """Edges to the root, walked iteratively: a Research-in-Depth chain can be
        thousands of nodes deep. A walk that ends at a root caches every depth on
        it; a (malformed) cycle stops the walk where it repeats, uncached."""
        chain: list[str] = []
        walked: set[str] = set()
        current = node_id
        while current not in known:
            chain.append(current)
            parent = by_id[current].get("parent")
            if not parent or parent not in by_id:
                base = 0
                break
            if parent in walked:
                return len(chain) - 1
            walked.add(current)
            current = parent
        else:
            base = known[current] + 1
        for offset, identity in enumerate(reversed(chain)):
            known[identity] = base + offset
        return known[node_id]

    rows: dict[int, int] = {}
    for node in sorted(nodes, key=lambda item: item["id"]):
        node["children"] = sorted(children[node["id"]])
        node["depth"] = depth_of(node["id"])
        column = rows.get(node["depth"], 0)
        rows[node["depth"]] = column + 1
        node["x"] = node["depth"]
        node["y"] = column


def anchor_path(snapshot: Mapping[str, Any], nodes: Mapping[str, Any]) -> set[str]:
    """The inheritance chain behind each lineage's formal Anchor."""
    path: set[str] = set()
    for lineage in (snapshot.get("lineages") or {}).values():
        current = lineage.get('anchor')
        while current and current in nodes and current not in path:
            path.add(current)
            current = nodes[current].get("parent")
    return path


# --------------------------------------------------------------------------
# Snapshot assembly
# --------------------------------------------------------------------------


def _load_clusters(root: Path) -> dict[str, Any]:
    """The Curate ledger, so a reader can see why a mechanism family was dropped."""
    clusters: dict[str, Any] = {}
    for path in sorted((root / "curate" / "clusters").glob("c-*.json")):
        record = read_json(path)
        if isinstance(record, dict):
            clusters[str(record["cluster_id"])] = record
    return clusters


def read_events(root: Path, count: int = 60) -> list[dict[str, Any]]:
    path = root / "events.jsonl"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[-count:]
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(events))


def resource_pools(
    snapshot: Mapping[str, Any], slots: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Capacity keyed by device, which is how the viewer reads a pool."""
    settings = snapshot.get("settings") or {}
    capacity = len(slots)
    used = sum(1 for slot in slots if slot["state"] == "busy")
    return {
        "cuda": {
            "capacity": capacity,
            "used": used,
            "available": max(0, capacity - used),
            "profile": {
                "cpu_cores": settings.get("slot_cpu_cores"),
                "gpu_count": settings.get("slot_gpu_count"),
                "memory_mb": settings.get("slot_memory_mb"),
                "enforcement": settings.get("slot_resource_enforcement"),
            },
        }
    }


def read_slots(repo: Path, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    slots = []
    for index in range(len(snapshot["settings"].get("assigned_gpu_ids") or [])):
        record = read_json(repo / ".slots" / f"slot-{index}.json", {}) or {}
        ticket_id = record.get("ticket_id")
        ticket = (snapshot.get("tickets") or {}).get(str(ticket_id or ""), {})
        slots.append(
            {
                "slot": index,
                "state": record.get("state", "unknown"),
                "device": f"cuda:{record.get('gpu_id', index)}",
                "lease": {
                    "resource_id": f"cuda-{record.get('gpu_id', index)}",
                    "gpu_id": record.get("gpu_id", index),
                    "state": record.get("state", "unknown"),
                },
                "node_id": ticket.get("node_id"),
                "ticket_id": ticket_id,
                "seed": record.get("seed"),
                "pair": ticket.get("kind"),
                "hypothesis": ticket.get("objective") or "",
            }
        )
    return slots


def collect_snapshot(repo: Path, requested: str | None) -> dict[str, Any]:
    run_tag = select_run_tag(repo, requested)
    if run_tag is None:
        return {
            "repo": str(repo),
            "run_tag": None,
            "run_tags": [],
            "generated_at": utc_now(),
            "nodes": [],
            "slots": [],
            "resources": [],
            "events": [],
            "issues": [
                {
                    "severity": "info",
                    "message": "No campaign snapshot is available yet.",
                    "code": "no_campaign",
                }
            ],
            "overview": {},
            "best_node_id": None,
        }

    root = policy_root(repo, run_tag)
    snapshot = read_json(root / "snapshot.json", {}) or {}
    ledger = Ledger(root)
    blueprints, blueprint_history = ledger.load_blueprints()
    records = load_nodes(root)
    anchors = {
        lineage_id: lineage["anchor"]
        for lineage_id, lineage in (snapshot.get("lineages") or {}).items()
        if lineage.get("anchor")
    }
    lineages = snapshot.get("lineages") or {}
    provenance = node_provenance(root, snapshot)
    nodes = [project_node(record, root, anchors, lineages, provenance) for record in records.values()]
    layout(nodes)
    on_path = anchor_path(snapshot, {node["id"]: node for node in nodes})
    for node in nodes:
        node["on_best_path"] = node["id"] in on_path

    ranked = [node for node in nodes if isinstance(node["score"], (int, float))]
    best = max(ranked, key=lambda node: node["score"], default=None)
    slots = read_slots(repo, snapshot) if snapshot.get("settings") else []
    issues = [
        {
            "severity": check["severity"],
            "label": node["short_id"],
            "message": check["message"],
            "code": check["code"],
            "node_id": node["id"],
        }
        for node in nodes
        for check in node["checks"]
        if check["severity"] in {"warn", "error"}
    ]
    return {
        "repo": str(repo),
        "run_tag": run_tag,
        "run_tags": list_run_tags(repo),
        "generated_at": utc_now(),
        "stage": snapshot.get("stage"),
        "campaign_status": snapshot.get("campaign_status"),
        "round": snapshot.get("round"),
        "profile_epoch": snapshot.get("profile_epoch"),
        "research_direction": snapshot.get("research_direction"),
        "saturation_notice": snapshot.get("saturation_notice"),
        "lineages": lineages,
        "anchors": anchors,
        "blueprints": blueprints,
        "blueprint_versions": {
            lineage_id: [item["blueprint_version"] for item in versions]
            for lineage_id, versions in blueprint_history.items()
        },
        "clusters": _load_clusters(root),
        "nodes": nodes,
        "slots": slots,
        "resources": resource_pools(snapshot, slots),
        "events": read_events(root),
        "issues": issues,
        "best_node_id": best["id"] if best else None,
        "overview": {
            "nodes": len(nodes),
            "replicas": sum(len(node["seeds"]) for node in nodes),
            "running_nodes": sum(1 for slot in slots if slot["state"] == "busy"),
            "active_leases": sum(1 for slot in slots if slot["lease"]["state"] == "busy"),
            "best_score": best["score"] if best else None,
            "issues": len(issues),
            "stage": snapshot.get("stage"),
            "round": snapshot.get("round"),
        },
    }


def campaign_context(repo: Path, run_tag: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """The snapshot and node provenance every node detail of one campaign reads.

    Provenance parses the whole event log, so an export of every node computes
    this once and passes it to each ``collect_node_detail`` call.
    """
    root = policy_root(repo, run_tag)
    snapshot = read_json(root / "snapshot.json", {}) or {}
    return snapshot, node_provenance(root, snapshot)


def collect_node_detail(repo: Path, run_tag: str, node_id: str,
                        context: tuple[dict[str, Any], dict[str, dict[str, Any]]] | None = None
                        ) -> dict[str, Any] | None:
    if not NODE_ID_PATTERN.fullmatch(node_id):
        return None
    root = policy_root(repo, run_tag)
    try:
        record = read_json(root / "nodes" / f"{node_id}.json")
    except ProtocolError:
        return None
    if not isinstance(record, dict) or "node_id" not in record:
        return None
    snapshot, provenance = context or campaign_context(repo, run_tag)
    anchors = {
        lineage_id: lineage["anchor"]
        for lineage_id, lineage in (snapshot.get("lineages") or {}).items()
        if lineage.get("anchor")
    }
    detail = project_node(record, root, anchors, snapshot.get("lineages") or {}, provenance)
    task_ids = [str(task) for task in ((snapshot.get("settings") or {}).get("task_ids") or [])]
    replicas = load_replicas(root, node_id)
    counted_seeds = {
        int(replica["seed"])
        for replica in replicas
        if replica.get("execution_status") == "ok"
    }
    detail["tasks"] = node_task_table(
        repo,
        run_tag,
        node_id,
        task_ids,
        counted_seeds,
        {int(replica["seed"]): str(replica.get("seed_kind") or "search") for replica in replicas},
    )
    detail["research_intent"] = record.get("research_intent")
    detail["activation_evidence"] = record.get("activation_evidence")
    detail["observation"] = read_json(root / "curate" / "observations" / f"{node_id}.json")
    detail["replicas"] = [
        {
            "seed": replica["seed"],
            "seed_kind": replica.get("seed_kind"),
            "status": replica["execution_status"],
            "macro_score": replica["macro_score"],
            "per_task_scores": replica["per_task_scores"],
            "oracle_receipt": replica["oracle_receipt"],
            "resource_receipt": replica["resource_receipt"],
        }
        for replica in replicas
    ]
    logs = repo / "runs" / run_tag / "nodes" / node_id
    log_paths = sorted(logs.glob("seed-*/run.log"))
    detail["logs"] = {
        "run": [str(path.relative_to(repo)) for path in log_paths],
        "tail": [
            {"path": str(path.relative_to(repo)), "text": read_log_tail(path)}
            for path in log_paths
        ],
    }
    return detail


# --------------------------------------------------------------------------
# HTTP surface
# --------------------------------------------------------------------------


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "haco-dashboard/2"

    @property
    def dashboard_server(self) -> "DashboardHTTPServer":
        return self.server  # type: ignore[return-value]

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        repo = self.dashboard_server.repo
        if parsed.path == "/api/runs":
            self.send_json({"run_tags": list_run_tags(repo)})
            return
        if parsed.path == "/api/state":
            requested = query.get("run_tag", [self.dashboard_server.run_tag])[0]
            self.send_json(collect_snapshot(repo, requested))
            return
        if parsed.path == "/api/node":
            run_tag = query.get("run_tag", [self.dashboard_server.run_tag or ""])[0]
            node_id = query.get("node_id", [""])[0]
            if not RUN_TAG_PATTERN.fullmatch(run_tag) or not node_id:
                self.send_error(HTTPStatus.BAD_REQUEST, "run_tag and node_id are required")
                return
            detail = collect_node_detail(repo, run_tag, node_id)
            if detail is None:
                self.send_error(HTTPStatus.NOT_FOUND, "Algorithm Node not found")
                return
            self.send_json(detail)
            return
        self.send_static(parsed.path)

    def send_json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # The page polls every few seconds; an unchanged state answers 304 with no body.
        # The tag covers everything but the generation stamp, which changes every call.
        tagged = ({key: value for key, value in payload.items() if key != "generated_at"}
                  if isinstance(payload, dict) and "generated_at" in payload else None)
        tag_bytes = encoded if tagged is None else json.dumps(
            tagged, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        etag = '"' + hashlib.sha256(tag_bytes).hexdigest()[:32] + '"'
        if status == HTTPStatus.OK and self.headers.get("If-None-Match") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(encoded)

    def send_static(self, request_path: str) -> None:
        relative = request_path.lstrip("/") or "index.html"
        target = (STATIC_ROOT / relative).resolve()
        if STATIC_ROOT not in target.parents or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "asset not found")
            return
        body = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", CONTENT_TYPES.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format_string: str, *args: Any) -> None:
        sys.stderr.write(f"dashboard: {format_string % args}\n")


class DashboardHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], repo: Path, run_tag: str | None) -> None:
        super().__init__(address, DashboardHandler)
        self.repo = repo
        self.run_tag = run_tag


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    parser.add_argument("--run-tag")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo = args.repo.resolve()
    run_tag = select_run_tag(repo, args.run_tag)
    server = DashboardHTTPServer((args.host, args.port), repo, run_tag)
    print(f"dashboard: http://{args.host}:{args.port} repo={repo} run_tag={run_tag}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
