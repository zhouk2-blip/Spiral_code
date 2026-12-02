#!/usr/bin/env python3
"""Browse a SPIRAL campaign live, or export the same research record for static hosting."""
from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
import sys
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_ROOT = Path(__file__).resolve().parent / "static"
RUN_TAG_PATTERN = re.compile(r"[A-Za-z0-9._-]+")
NODE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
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


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def list_run_tags(repo: Path) -> list[str]:
    runs = repo / "runs"
    if not runs.is_dir():
        return []
    return sorted(
        child.name
        for child in runs.iterdir()
        if child.is_dir() and RUN_TAG_PATTERN.fullmatch(child.name)
        and ((child / "campaign.json").is_file() or (child / "policy" / "snapshot.json").is_file())
    )


def select_run_tag(repo: Path, requested: str | None) -> str | None:
    available = list_run_tags(repo)
    if requested:
        return requested if requested in available else None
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
        "artifact_dir": f"nodes/{node_id}",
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
    directory = artifact_root / "search" if (artifact_root / "search").is_dir() else artifact_root
    for path in sorted(directory.glob("seed-*/summary.json")):
        try:
            seed = int(path.parent.name.removeprefix("seed-"))
        except ValueError:
            continue
        summary = read_json(path)
        if not isinstance(summary, dict):
            continue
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


def optimizer_node(record, campaign, rounds_by_child, roots):
    """Project one optimizer's decision, measured search score and analysis for the inspector."""
    identity = record["id"]
    lineage = record["lineage"]
    root = roots[lineage]
    idea = root["idea"]
    analysis = record.get("analysis") or {}
    score = record.get("mean")
    status = "pending"
    if record.get("failure"):
        status = "failed"
    elif score is not None:
        status = "ok"
    elif record.get("search"):
        status = "partial"
    elif record.get("code_hash"):
        status = "submitted"
    finding = analysis.get("finding") or record.get("failure") or ""
    panel = [float(value) for value in analysis.get("task_deltas", [])]
    insights = " · ".join(f"{delta:+.4f}" for delta in panel)
    sources = root.get("method_proposal", {}).get("references") or idea.get("sources") or []
    references = [{"title": s, "url": s, "supports": idea["name"]} if isinstance(s, str)
                  else {**s, "title": s.get("title") or s.get("citation", "")}
                  for s in sources if isinstance(s, (str, dict))]
    nominated = (campaign.get("confirmation") or {}).get("node") == identity
    return {
        "id": identity, "short_id": identity, "parent": record.get("parent"),
        "lineage_id": lineage, "branches": [lineage], "round": record.get("round_number", rounds_by_child.get(identity, 0)),
        "operator": "Debug" if record.get("failed_node") else ("Improve" if record.get("parent") else "Draft"),
        "code_hash": record.get("code_hash"), "artifact_dir": f"nodes/{identity}",
        "method_name": idea["name"], "method_references": references,
        "hypothesis": record.get("hypothesis"), "research_trust": "Nominated" if nominated else "Search",
        "approach": {"method_basis": idea.get("design") or idea["name"], "novelty": record.get("prediction")},
        "score": score, "status": status.upper(), "status_key": status,
        "finding": finding, "finding_summary": (record.get("analysis_report") or {}).get("finding_summary") or ({
            "headline": analysis.get("activation") or status.upper(), "results": finding,
            "insights": f"Five task deltas against Parent: {insights}" if panel else "",
        } if finding else None),
    }


def workflow_snapshot(directory, repo):
    """Load the shared research record, exposing only public confirmation fields."""
    campaign = read_json(directory / "campaign.json")
    rounds = campaign["rounds"]
    rounds_by_child = {child: r["number"] for r in rounds for child in r["children"]}
    roots = {n["lineage"]: n for n in campaign["nodes"].values() if not n["parent"]}
    nodes = [optimizer_node(n, campaign, rounds_by_child, roots) for n in campaign["nodes"].values()]
    measured = [n for n in nodes if n["score"] is not None]
    best = max(measured, key=lambda n: n["score"], default={})
    confirmation = campaign.get("confirmation") or {}
    return {
        "repo": str(repo), "run_tag": directory.name, "run_tags": list_run_tags(repo),
        "generated_at": utc_now(), "workflow": "explore_exploit", "nodes": nodes,
        "question": campaign["settings"]["research_question"], "rounds": rounds,
        "claims": campaign["claims"], "confirmation": {
            key: confirmation[key] for key in ("node", "status", "mean") if key in confirmation
        },
        "best_node_id": best.get("id"),
        "overview": {"nodes": len(nodes), "measured": len(measured), "best_score": best.get("score")},
    }


def optimizer_detail(directory, node_id, context):
    """Read per-seed measurements and the evaluated source for one registered optimizer."""
    campaign = context[0] if context else read_json(directory / "campaign.json")
    record = campaign["nodes"].get(node_id)
    if record is None:
        return None
    search = record.get("search") or {}
    seeds = {int(seed) for seed in search}
    source = directory / "nodes" / node_id / "optimize.py"
    verified_source = None
    if record.get("code_hash") and source.is_file():
        content = source.read_bytes()
        if hashlib.sha256(content).hexdigest() == record["code_hash"]:
            verified_source = content.decode("utf-8-sig", errors="replace")
    rows = node_task_table(directory.parent.parent, directory.name, node_id, [], seeds)
    if not rows:
        for index, score in enumerate(record.get("scores") or []):
            rows.append({"task": f"Objective {chr(65 + index)}", "status": "ok", "final_top1": score,
                         "seeds_scored": len(seeds), "seeds_recorded": len(seeds)})
    return {
        **optimizer_node(record, campaign, {child: r["number"] for r in campaign["rounds"] for child in r["children"]},
                         {n["lineage"]: n for n in campaign["nodes"].values() if not n["parent"]}),
        "tasks": rows, "replicas": [
            {"seed": int(seed), "seed_kind": "search", "status": "ok", "macro_score": _mean(scores)}
            for seed, scores in search.items()
        ],
        "source": verified_source,
    }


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
    if (root.parent / "campaign.json").is_file():
        return workflow_snapshot(root.parent, repo)
    snapshot = read_json(root / "snapshot.json", {}) or {}
    records = load_nodes(root)
    anchors = {
        lineage_id: lineage["anchor"]
        for lineage_id, lineage in (snapshot.get("lineages") or {}).items()
        if lineage.get("anchor")
    }
    lineages = snapshot.get("lineages") or {}
    provenance = node_provenance(root, snapshot)
    nodes = [project_node(record, root, anchors, lineages, provenance) for record in records.values()]
    on_path = anchor_path(snapshot, {node["id"]: node for node in nodes})
    for node in nodes:
        node["on_best_path"] = node["id"] in on_path

    ranked = [node for node in nodes if isinstance(node["score"], (int, float))]
    best = max(ranked, key=lambda node: node["score"], default=None)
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
        "nodes": nodes,
        "archive": True,
        "events": read_events(root),
        "issues": issues,
        "best_node_id": best["id"] if best else None,
        "overview": {
            "nodes": len(nodes),
            "replicas": sum(len(node["seeds"]) for node in nodes),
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
    if (root.parent / "campaign.json").is_file():
        return read_json(root.parent / "campaign.json"), {}
    snapshot = read_json(root / "snapshot.json", {}) or {}
    return snapshot, node_provenance(root, snapshot)


def collect_node_detail(repo: Path, run_tag: str, node_id: str,
                        context: tuple[dict[str, Any], dict[str, dict[str, Any]]] | None = None
                        ) -> dict[str, Any] | None:
    if not NODE_ID_PATTERN.fullmatch(node_id):
        return None
    root = policy_root(repo, run_tag)
    if run_tag not in list_run_tags(repo):
        return None
    if (root.parent / "campaign.json").is_file():
        return optimizer_detail(root.parent, node_id, context)
    record = read_json(root / "nodes" / f"{node_id}.json")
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


STATIC_FILES = ("index.html", "app.js", "node_search.js", "styles.css")
LINKED_ASSETS = ("app.js", "node_search.js", "styles.css")
CONFIG_MARKER = "<!-- site-config -->"
DATA_DIR = "data"
OPERATIONAL_SNAPSHOT_KEYS = {
    "slots": [],
    "resources": {},
    "events": [],
    "issues": [],
}
OPERATIONAL_OVERVIEW_KEYS = {"active_leases": 0, "issues": 0}
OPERATIONAL_DETAIL_KEYS = {
    "logs": {"run": [], "tail": []},
    "implementation_receipt": None,
    "checks": [],
}
# Read only by the inspector, so they travel in the node's own file.
INSPECTOR_NODE_KEYS = (
    "implementation_receipt",
    "finding_summary",
    "observed_bottleneck",
    "literature_review",
    "method_change",
    "approach",
    "method_references",
    "method_thesis",
    "method_tags",
    "retained_mechanisms",
    "per_task",
    "seed_scores",
)
# Raw protocol records the page never reads; the server archive keeps them.
RAW_DETAIL_KEYS = ("source",)


def sanitize_snapshot(snapshot: dict[str, Any], run_tags: list[str]) -> dict[str, Any]:
    """Drop the operations plane; keep every research projection untouched."""
    published = dict(snapshot)
    published["repo"] = ""
    published["run_tags"] = list(run_tags)
    published.update(OPERATIONAL_SNAPSHOT_KEYS)
    overview = dict(published.get("overview") or {})
    overview.update(OPERATIONAL_OVERVIEW_KEYS)
    published["overview"] = overview
    published["nodes"] = [
        {key: value for key, value in node.items() if key not in INSPECTOR_NODE_KEYS}
        | ({"checks": []} if "checks" in node else {})
        if isinstance(node, dict) else node
        for node in published.get("nodes") or []
    ]
    return published


def sanitize_detail(detail: dict[str, Any], *, keep_logs: bool = False) -> dict[str, Any]:
    published = {key: value for key, value in detail.items() if key not in RAW_DETAIL_KEYS}
    for key, blank in OPERATIONAL_DETAIL_KEYS.items():
        if key == "logs" and keep_logs:
            continue
        if key in published:
            published[key] = blank
    return published


def _write_json(path: Path, payload: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(encoded, encoding="utf-8")
    return len(encoded.encode("utf-8"))


def _write_js_global(path: Path, name: str, payload: Any) -> int:
    # "</script" cannot appear inside an inline script; JSON allows the escape.
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    text = f"window.{name} = {encoded};\n"
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def collect_campaign(
    repo: Path, run_tag: str, run_tags: list[str], *, keep_logs: bool
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    snapshot = sanitize_snapshot(collect_snapshot(repo, run_tag), run_tags)
    details: dict[str, dict[str, Any]] = {}
    context = campaign_context(repo, run_tag)
    for node in snapshot.get("nodes") or []:
        node_id = str(node.get("id") or "")
        detail = collect_node_detail(repo, run_tag, node_id, context) if node_id else None
        if detail is not None:
            details[node_id] = sanitize_detail(detail, keep_logs=keep_logs)
    return snapshot, details


def _asset_version(out: Path, names: tuple[str, ...]) -> str:
    """Short digest over every asset index.html links to.

    Pinning the links to it stops a browser pairing a cached index.html with
    assets from a different export, which is how a stale site-config.js once
    survived alongside an index.html that no longer loaded site-data.js.
    """
    digest = hashlib.sha256()
    for name in sorted(names):
        digest.update((out / name).read_bytes())
    return digest.hexdigest()[:12]


def export_site(
    repo: Path,
    out: Path,
    *,
    run_tags: list[str] | None = None,
    default_run: str | None = None,
    inline: bool = False,
    keep_logs: bool = False,
    title: str | None = None,
    eyebrow: str | None = None,
) -> dict[str, Any]:
    """Write the static site under ``out`` and return a small manifest."""
    available = list_run_tags(repo)
    selected = list(run_tags) if run_tags else available
    missing = [tag for tag in selected if tag not in available]
    if missing:
        raise SystemExit(f"export_site: unknown run tag(s): {', '.join(missing)}")
    if not selected:
        raise SystemExit(f"export_site: no campaign snapshot found under {repo / 'runs'}")
    if default_run is None:
        default_run = selected[-1]
    if default_run not in selected:
        raise SystemExit(f"export_site: default run {default_run!r} is not being exported")

    out = out.resolve()
    repo = repo.resolve()
    data_root = out / DATA_DIR
    if out == repo or repo / "runs" in (out, *out.parents):
        raise ValueError("Choose an export directory outside the campaign records.")
    if data_root.exists() and not (out / "site-config.js").is_file():
        raise ValueError(f"Refusing to replace an existing data directory: {data_root}")
    if data_root.resolve() != out.resolve() / DATA_DIR:
        raise ValueError(f"Refusing to replace a linked directory: {data_root}")
    if data_root.exists():
        shutil.rmtree(data_root)
    out.mkdir(parents=True, exist_ok=True)
    inline_data: dict[str, Any] = {"runs": {}}
    manifest: dict[str, Any] = {"runs": {}, "bytes": 0}

    for run_tag in selected:
        snapshot, details = collect_campaign(repo, run_tag, selected, keep_logs=keep_logs)
        if inline:
            inline_data["runs"][run_tag] = {"state": snapshot, "nodes": details}
            written = len(json.dumps(inline_data["runs"][run_tag], ensure_ascii=False).encode())
        else:
            run_dir = data_root / run_tag
            written = _write_json(run_dir / "state.json", snapshot)
            for node_id, detail in details.items():
                written += _write_json(run_dir / "nodes" / f"{node_id}.json", detail)
        manifest["runs"][run_tag] = {"nodes": len(details), "bytes": written}
        if not inline:
            manifest["bytes"] += written

    for name in STATIC_FILES:
        shutil.copyfile(STATIC_ROOT / name, out / name)
    (out / ".nojekyll").write_text("", encoding="utf-8")

    config: dict[str, Any] = {
        "run_tags": selected,
        "default_run": default_run,
        "data_root": DATA_DIR,
        "inline": inline,
        "generated_at": utc_now(),
    }
    if title:
        config["title"] = title
    if eyebrow:
        config["eyebrow"] = eyebrow
    manifest["bytes"] += _write_js_global(out / "site-config.js", "HACO_STATIC", config)
    if inline:
        manifest["bytes"] += _write_js_global(
            out / "site-data.js", "HACO_STATIC_DATA", inline_data
        )
    else:
        # A leftover site-data.js from an earlier --inline export is dead weight
        # and misleads anyone reading the output directory.
        (out / "site-data.js").unlink(missing_ok=True)

    index = (out / "index.html").read_text(encoding="utf-8")
    if CONFIG_MARKER not in index:
        raise SystemExit("export_site: index.html has no site-config marker")
    generated = ("site-config.js", "site-data.js") if inline else ("site-config.js",)
    version = _asset_version(out, LINKED_ASSETS + generated)
    tags = [f'<script src="{name}?v={version}"></script>' for name in generated]
    index = index.replace(CONFIG_MARKER, "\n    ".join(tags))
    for name in LINKED_ASSETS:
        index = index.replace(f'"{name}"', f'"{name}?v={version}"')
    (out / "index.html").write_text(index, "utf-8")
    manifest["out"] = str(out)
    return manifest


def same_published_content(before: Path, after: Path) -> bool:
    """Ignore the export clock and its HTML cache key when deciding if a commit is useful."""
    if not before.is_file() or not after.is_file():
        return False
    if filecmp.cmp(before, after, shallow=False):
        return True
    if after.name == "index.html":
        pattern = rb'\?v=[0-9a-f]{12}(?=")'
    elif after.name in {"state.json", "site-config.js"}:
        pattern = rb'"generated_at":"[^"]+"'
    else:
        return False
    count = 0 if after.name == "index.html" else 1
    return (re.sub(pattern, b"", before.read_bytes(), count=count)
            == re.sub(pattern, b"", after.read_bytes(), count=count))


def publish_site(repo: Path, checkout: Path, *, remote=None, branch="main", dry_run=False, **options):
    """Preview or publish exported research records using a separate fast-forward-only Git checkout."""
    # This module is also an executable script. Import the campaign lock only for publication.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from src.workflow import file_lock

    repo, checkout = repo.resolve(), checkout.resolve()
    if checkout == repo or repo.is_relative_to(checkout) or checkout.is_relative_to(repo / "runs"):
        raise ValueError("Use a separate Pages checkout outside the campaign archive.")

    def git(*args, directory=checkout):
        result = subprocess.run(["git", "-C", str(directory), *args], text=True, capture_output=True,
                                encoding="utf-8", errors="replace")
        if result.returncode:
            raise ValueError(result.stderr.strip() or result.stdout.strip() or f"git {args[0]} failed")
        return result.stdout.rstrip("\n")

    with file_lock(checkout.parent / ".scratch" / f"{checkout.name}-publish.lock"), tempfile.TemporaryDirectory() as temp:
        git("check-ref-format", "--branch", branch, directory=repo)
        if not (checkout / ".git").exists():
            url = remote or "git@github.com:zhouk2-blip/Spiral-site.git"
            git("clone", "--quiet", "--branch", branch, "--", url, str(checkout), directory=repo)
        if git("symbolic-ref", "--short", "HEAD") != branch:
            raise ValueError(f"The Pages checkout must be on {branch}.")
        if remote:
            actual = git("remote", "get-url", "--push", "origin")
            local = repo / remote
            if remote != actual and not (local.exists() and local.resolve() == (checkout / actual).resolve()):
                raise ValueError("The configured publication remote differs from the checkout's push URL.")
        if git("status", "--porcelain"):
            raise ValueError("The Pages checkout has local edits. Preserve them before publishing.")
        git("fetch", "--quiet", "origin", branch)
        git("merge", "--ff-only", "--quiet", "FETCH_HEAD")

        preview = repo / ".scratch" / "site-preview" if dry_run else Path(temp)
        export_site(repo, preview, **options)
        generated = {p.relative_to(preview).as_posix() for p in preview.rglob("*") if p.is_file()}
        if any((preview / name).stat().st_size > 95 * 1024**2 for name in generated):
            raise ValueError("An exported file exceeds the 95 MiB publication limit.")
        owned = (*STATIC_FILES, ".nojekyll", "site-config.js", "site-data.js", DATA_DIR)
        tracked = set(filter(None, git("ls-files", "-z", "--", *owned).split("\0")))
        if (checkout / DATA_DIR).exists() and not (checkout / "site-config.js").is_file():
            raise ValueError("The checkout contains an existing data directory from another project.")
        changed = sorted(name for name in generated | tracked
                         if not same_published_content(checkout / name, preview / name))
        if dry_run:
            return f"Preview: {preview}\n{len(changed)} changed publication files. No commit or push."
        if changed:
            # Exported HTML and its cache-busted assets must advance together.
            for name in generated | tracked:
                path = checkout / name
                if path.resolve() != path:
                    raise ValueError(f"Linked output path in Pages checkout: {name}")
            for name in tracked - generated:
                (checkout / name).unlink()
            for name in generated:
                dest = checkout / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(preview / name, dest)
            git("add", "-A", "--", *[name for name in owned if (checkout / name).exists() or name in tracked])
            git("commit", "--quiet", "-m", "Update SPIRAL campaign record")
        if git("rev-list", "--count", "FETCH_HEAD..HEAD") != "0":
            git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}")
            return f"Published {git('rev-parse', '--short', 'HEAD')} on {branch}."
        return "Published research record is current."


def main(argv=None) -> int:
    """Serve a live campaign, or write the same projections for static hosting."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="open the read-only live dashboard")
    export = commands.add_parser("export", help="write a static dashboard")
    publish = commands.add_parser("publish", help="publish a static dashboard to a separate Pages checkout")
    for command in (serve, export, publish):
        command.add_argument("--repo", type=Path, default=REPO_ROOT)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--run-tag")
    for command in (export, publish):
        command.add_argument("--run-tag", action="append", dest="run_tags")
        command.add_argument("--default-run")
        command.add_argument("--out", type=Path)
        command.add_argument("--keep-logs", action="store_true")
        command.add_argument("--title")
        command.add_argument("--eyebrow")
    export.add_argument("--inline", action="store_true")
    publish.add_argument("--dry-run", action="store_true")
    publish.add_argument("--remote", default=os.getenv("SPIRAL_SITE_REMOTE"))
    publish.add_argument("--branch", default=os.getenv("SPIRAL_SITE_BRANCH", "main"))
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    if args.command in {"export", "publish"}:
        options = dict(run_tags=args.run_tags, default_run=args.default_run, keep_logs=args.keep_logs,
                       title=args.title, eyebrow=args.eyebrow)
        if args.command == "export":
            result = export_site(repo, args.out or repo / "site", inline=args.inline, **options)
            print(f"Exported {len(result['runs'])} campaigns to {result['out']}")
        else:
            checkout = args.out or Path(os.getenv("SPIRAL_SITE_DIR", repo / "site"))
            options["title"] = args.title or os.getenv("SPIRAL_SITE_TITLE", "SPIRAL campaign")
            try:
                print(publish_site(repo, checkout, remote=args.remote, branch=args.branch,
                                   dry_run=args.dry_run, **options))
            except (ValueError, OSError) as exc:
                parser.exit(1, f"Publication failed: {exc}\n")
        return 0
    if args.run_tag and args.run_tag not in list_run_tags(repo):
        parser.error(f"Unknown campaign: {args.run_tag}")
    with DashboardHTTPServer((args.host, args.port), repo, args.run_tag) as server:
        print(f"Dashboard: http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
