#!/usr/bin/env python3
"""Read-only viewer for one Agent-Directed Research Graph campaign.

The server reads the durable protocol artifacts under ``runs/RUN_TAG/policy/``
and serves them to the static frontend. It never writes campaign state and never
interprets research merit; every number here was computed by the protocol.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.policy_core import ProtocolError, read_json, utc_now  # noqa: E402
from scripts.policy_core.evidence import Ledger  # noqa: E402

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


def project_node(
    record: Mapping[str, Any], root: Path, anchors: Mapping[str, str]
) -> dict[str, Any]:
    node_id = str(record["node_id"])
    aggregate = record.get("aggregate_score") or {}
    intent = record.get("research_intent") or {}
    activation = record.get("activation_evidence") or {}
    return {
        "id": node_id,
        "short_id": node_id[2:8],
        "parent": record.get("parent_id"),
        "lineage_id": record.get("lineage_id"),
        "stage": record.get("stage"),
        "operator": record.get("role"),
        "layer_id": record.get("layer_id"),
        "profile_epoch": record.get("profile_epoch"),
        "code_hash": record.get("code_hash"),
        "device": "cuda",
        "status": STATUS_LABEL.get(str(record.get("execution_status")), "UNKNOWN"),
        "score": aggregate.get("macro_mean"),
        "score_std": aggregate.get("macro_std"),
        "seeds": record.get("evaluations") or [],
        "seed_scores": aggregate.get("seed_scores") or {},
        "per_task": aggregate.get("per_task_mean") or {},
        "paired_delta": (aggregate.get("paired_delta_versus_anchor") or {}).get("macro_mean"),
        "mechanism_result": record.get("mechanism_result"),
        "anchor_eligibility": record.get("anchor_eligibility"),
        "is_anchor": node_id in set(anchors.values()),
        "hypothesis": str(intent.get("mechanism") or ""),
        "finding": str(activation.get("implementation_receipt") or ""),
        "pair": str((intent.get("mechanism_signature") or "")),
        "retained_mechanisms": record.get("retained_mechanisms") or [],
        "source_complexity": record.get("source_complexity"),
        "oracle_calls": record.get("oracle_usage"),
        "checks": [check.as_dict() for check in node_checks(record)],
        "artifact_dir": str(root.parent / "nodes" / node_id),
    }


def layout(nodes: list[dict[str, Any]]) -> None:
    """Assign depth, children, and grid coordinates for the graph view."""
    by_id = {node["id"]: node for node in nodes}
    children: dict[str, list[str]] = {node["id"]: [] for node in nodes}
    for node in nodes:
        parent = node.get("parent")
        if parent in children:
            children[parent].append(node["id"])

    def depth_of(node_id: str, seen: frozenset[str] = frozenset()) -> int:
        node = by_id.get(node_id)
        parent = node.get("parent") if node else None
        if not node or not parent or parent not in by_id or parent in seen:
            return 0
        return 1 + depth_of(parent, seen | {node_id})

    rows: dict[int, int] = {}
    for node in sorted(nodes, key=lambda item: item["id"]):
        node["children"] = sorted(children[node["id"]])
        node["depth"] = depth_of(node["id"])
        column = rows.get(node["depth"], 0)
        rows[node["depth"]] = column + 1
        node["x"] = node["depth"]
        node["y"] = column


def anchor_path(snapshot: Mapping[str, Any], nodes: Mapping[str, Any]) -> set[str]:
    """The inheritance chain behind each lineage's current Anchor."""
    path: set[str] = set()
    for lineage in (snapshot.get("lineages") or {}).values():
        current = lineage.get("anchor")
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


def read_slots(repo: Path, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    slots = []
    for index in range(len(snapshot["settings"]["assigned_gpu_ids"])):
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
    nodes = [project_node(record, root, anchors) for record in records.values()]
    layout(nodes)
    on_path = anchor_path(snapshot, {node["id"]: node for node in nodes})
    for node in nodes:
        node["on_best_path"] = node["id"] in on_path

    ranked = [node for node in nodes if isinstance(node["score"], (int, float))]
    best = max(ranked, key=lambda node: node["score"], default=None)
    slots = read_slots(repo, snapshot) if snapshot.get("settings") else []
    issues = [
        {"severity": check["severity"], "message": f"{node['short_id']}: {check['message']}",
         "code": check["code"], "node_id": node["id"]}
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
        "lineages": snapshot.get("lineages") or {},
        "anchors": anchors,
        "blueprints": blueprints,
        "blueprint_versions": {
            lineage_id: [item["blueprint_version"] for item in versions]
            for lineage_id, versions in blueprint_history.items()
        },
        "clusters": _load_clusters(root),
        "nodes": nodes,
        "slots": slots,
        "resources": [
            {"device": slot["device"], "state": slot["state"], "slot": slot["slot"]}
            for slot in slots
        ],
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


def collect_node_detail(repo: Path, run_tag: str, node_id: str) -> dict[str, Any] | None:
    if not NODE_ID_PATTERN.fullmatch(node_id):
        return None
    root = policy_root(repo, run_tag)
    try:
        record = read_json(root / "nodes" / f"{node_id}.json")
    except ProtocolError:
        return None
    if not isinstance(record, dict) or "node_id" not in record:
        return None
    snapshot = read_json(root / "snapshot.json", {}) or {}
    anchors = {
        lineage_id: lineage["anchor"]
        for lineage_id, lineage in (snapshot.get("lineages") or {}).items()
        if lineage.get("anchor")
    }
    detail = project_node(record, root, anchors)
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
        for replica in load_replicas(root, node_id)
    ]
    logs = repo / "runs" / run_tag / "nodes" / node_id
    detail["logs"] = {
        "run": sorted(str(path.relative_to(repo)) for path in logs.glob("seed-*/run.log"))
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
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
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
