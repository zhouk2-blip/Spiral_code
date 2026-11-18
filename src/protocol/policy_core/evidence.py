"""Evidence lifecycle: Algorithm Nodes, Evaluation Replicas, and Curate.

One Code Hash is one Algorithm Node. Seed evaluations are Evaluation Replicas
below that node, never research Children. This module computes the aggregate
score evidence, the two independent result fields — ``mechanism_result`` and
``anchor_eligibility`` — and maintains the immutable Curate ledger and its
append-only Mechanism Clusters. It records evidence; it never selects an Anchor,
closes a Layer, or changes a score.
"""
from __future__ import annotations

import hashlib
import os
import re
import statistics
from pathlib import Path
from contextlib import contextmanager
from typing import Any, Iterable, Iterator, Mapping, Sequence

from src.evaluator import candidate_bundle

from . import (
    ProtocolError,
    canonical_hash,
    finite_float,
    read_json,
    utc_now,
    validate_payload,
    write_json,
)

CURRENT_EVIDENCE_ROUNDS = 3


class EvidenceError(ProtocolError):
    """Raised when an evidence record is inconsistent or would be overwritten."""


def compute_code_hash(source: bytes, dependency_lock: bytes = b"", bundle: bytes = b"") -> str:
    """Hash the effective algorithm source: the program plus its frozen lock.

    Comments and blank lines are stripped so a documentation-only edit does not
    masquerade as a different algorithm, which keeps replica identity honest.
    """
    return candidate_bundle.algorithm_hash(source, dependency_lock, bundle)


def source_complexity(source: bytes) -> int:
    return len(candidate_bundle.effective_source(source).splitlines())


def node_id_for(code_hash: str, profile_epoch: int | None = None) -> str:
    """Address one Algorithm Node by its effective source and its profile epoch.

    ``code_hash`` alone proves that replicas evaluated identical code. Identity
    also carries the profile epoch, because the same code evaluated under a
    different oracle batch or timeout profile produces evidence that is not
    comparable to the old evidence and must not merge into it.
    """
    if not re.fullmatch(r"[0-9a-f]{64}", code_hash or ""):
        raise EvidenceError("code_hash must be a 64-character SHA-256 digest")
    scoped = f"{code_hash}:{int(profile_epoch or 0)}".encode("utf-8")
    return "n-" + hashlib.sha256(scoped).hexdigest()[:12]


def cluster_id_for(definition: str) -> str:
    normalized = " ".join(str(definition).lower().split())
    if not normalized:
        raise EvidenceError("a Mechanism Cluster needs a stable definition")
    return "c-" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:10]


#: Evidence views built while one campaign lock is held. Inside a lock no other
#: process writes the ledger, so a view stays valid until this process writes
#: evidence; every write goes through write_evidence(), which clears them.
_VIEWS: dict[tuple[Any, ...], tuple[dict[str, Any], str | None]] | None = None
#: Tests set this to prove no caller mutates a shared view in place.
CHECK_VIEW_CACHE = os.environ.get("SPIRAL_CHECK_VIEW_CACHE") == "1"


@contextmanager
def view_cache() -> Iterator[None]:
    """Reuse evidence views for the duration of one campaign lock."""
    global _VIEWS
    _VIEWS = {}
    try:
        yield
    finally:
        _check_views()
        _VIEWS = None


def write_evidence(path: Path, payload: Any) -> None:
    """Write one ledger file; any cached evidence view is stale from here on."""
    _check_views()
    if _VIEWS is not None:
        _VIEWS.clear()
    write_json(path, payload)


def _check_views() -> None:
    if CHECK_VIEW_CACHE and _VIEWS:
        for view, digest in _VIEWS.values():
            if canonical_hash(view) != digest:
                raise EvidenceError("a caller mutated a shared evidence view in place")


def macro_mean(node: Mapping[str, Any] | None) -> float | None:
    """A node's macro-mean score, or None when it has none."""
    return finite_float(((node or {}).get("aggregate_score") or {}).get("macro_mean"))


class Ledger:
    """Durable evidence store for one campaign."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.nodes_dir = self.root / "nodes"
        self.replicas_dir = self.root / "replicas"
        self.observations_dir = self.root / "curate" / "observations"
        self.clusters_dir = self.root / "curate" / "clusters"
        self.blueprints_dir = self.root / "blueprints"

    # -- public interface -------------------------------------------------

    def record(self, completed_result: Mapping[str, Any], snapshot: Mapping[str, Any]) -> str:
        """Record one completed evaluation and return its Algorithm Node id.

        Re-running an existing Code Hash on a seed it already has is recovery:
        the replica is replaced and its attempt counter advances, so it can
        never be counted as an additional independent seed.
        """
        if not completed_result.get("replicas"):
            raise EvidenceError(
                "a completed result carries no Evaluation Replica; a ticket with no seeds "
                "is bound, not recorded"
            )
        code_hash = str(completed_result["code_hash"])
        epoch = completed_result.get("profile_epoch")
        node_id = node_id_for(code_hash, epoch)
        target = completed_result.get("target_node_id")
        if target and target != node_id:
            raise EvidenceError(
                f"this ticket must add evidence to {target}, but the evaluated source "
                f"hashes to {node_id}; re-running a different Code Hash is a new "
                "Algorithm Node, not an additional independent seed"
            )
        node = self._load_node(node_id)
        intent = validate_payload(
            "research_intent", dict(completed_result["research_intent"]), label="research intent"
        )
        if node is None:
            node = self._create_node(node_id, code_hash, intent, completed_result)
        elif canonical_hash(node["research_intent"]) != canonical_hash(intent):
            raise EvidenceError(
                f"node {node_id} already carries a different Research Intent for the same "
                "Code Hash; one Algorithm Node represents one Code Hash and one intent"
            )

        seeds = list(snapshot["settings"]["search_seeds"])
        confirmation = set(snapshot["settings"]["confirmation_seeds"])
        for raw in completed_result["replicas"]:
            replica = self._store_replica(node_id, code_hash, raw, confirmation)
            if replica["seed"] not in node["evaluations"] and replica["seed"] in set(seeds) | confirmation:
                node["evaluations"].append(replica["seed"])
        node["evaluations"] = sorted(set(node["evaluations"]))

        implementation = completed_result.get("implementation_record")
        if implementation and not node.get("implementation_record"):
            node["implementation_record"] = dict(implementation)

        analysis = completed_result.get("analysis")
        if analysis is not None:
            report = validate_payload("analysis_report", dict(analysis), label="analysis report")
            node["activation_evidence"] = {
                "finding_summary": report["finding_summary"],
                "observable_measurements": report["observable_measurements"],
                "implementation_receipt": report.get("implementation_receipt"),
                "falsifier_status": report["falsifier_status"],
                "possible_failure_causes": report["possible_failure_causes"],
                "applicability_conditions": report.get("applicability_conditions", []),
            }
            if report.get('hypothesis_implications'):
                node['activation_evidence']['hypothesis_implications'] = report['hypothesis_implications']
            if report.get('execution_failure'):
                node['activation_evidence']['execution_failure'] = report['execution_failure']
            if report.get('evidence_interpretation'):
                node['activation_evidence']['evidence_interpretation'] = report['evidence_interpretation']
            node["mechanism_result"] = report["mechanism_result"]
            node["mechanism_signature"] = report.get("mechanism_signature") or intent.get(
                "mechanism_signature", node["mechanism_signature"]
            )
            node["retained_mechanisms"] = list(
                report.get("retained_mechanisms") or node.get("retained_mechanisms") or []
            )

        self._refresh(node, snapshot)
        write_evidence(self.nodes_dir / f"{node_id}.json", node)
        return node_id

    def view(self, scope: str, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        """The immutable evidence view the protocol and agents read.

        Inside a campaign lock the view is built once per scope and snapshot
        boundary and reused; each caller gets its own top-level containers.
        """
        if _VIEWS is None:
            return self._build_view(scope, snapshot)
        settings = snapshot["settings"]
        key = (str(self.root.resolve()), scope, snapshot["stage"], snapshot["round"],
               tuple(settings["confirmation_seeds"]), tuple(settings["search_seeds"]))
        if key not in _VIEWS:
            built = self._build_view(scope, snapshot)
            _VIEWS[key] = (built, canonical_hash(built) if CHECK_VIEW_CACHE else None)
        else:
            _check_views()
        view = _VIEWS[key][0]
        return {name: (dict(value) if isinstance(value, dict) else list(value) if isinstance(value, list) else value)
                for name, value in view.items()}

    def _build_view(self, scope: str, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        hidden = set(snapshot["settings"]["confirmation_seeds"])
        nodes: dict[str, Any] = {}
        by_lineage: dict[str, list[str]] = {}
        for path in sorted(self.nodes_dir.glob("n-*.json")):
            node = read_json(path)
            if not isinstance(node, dict):
                continue
            if scope != "campaign" and node.get("lineage_id") != scope:
                continue
            # Confirmation Seeds are withheld from the entire search, including
            # every evidence view an agent or a dossier ever reads.
            node["evaluations"] = [
                seed for seed in (node.get("evaluations") or []) if seed not in hidden
            ]
            node_id = str(node["node_id"])
            nodes[node_id] = node
            by_lineage.setdefault(str(node["lineage_id"]), []).append(node_id)
        current_blueprints, blueprint_history = self.load_blueprints()
        observations = self._load_all(self.observations_dir, "n-*.json", "node_id")
        return {
            "scope": scope,
            "nodes": nodes,
            "replicas": {node_id: {str(seed): replica for seed in snapshot['settings']['search_seeds']
                if (replica := self._load_replica(node_id, seed)) is not None} for node_id in nodes}
                if snapshot['stage'] == 'research_in_depth' else {},
            "by_lineage": {key: sorted(value) for key, value in by_lineage.items()},
            "observations": observations,
            "clusters": self._load_all(self.clusters_dir, "c-*.json", "cluster_id"),
            "blueprints": current_blueprints,
            "blueprint_history": blueprint_history,
            "mechanisms_with_current_evidence": self._current_mechanisms(nodes, observations, snapshot),
        }

    def successful_seeds(self, node_id: str, seeds: Sequence[int]) -> list[int]:
        """The seeds whose replica ran to completion, hidden seeds included."""
        return [
            int(seed)
            for seed in seeds
            if (self._load_replica(node_id, int(seed)) or {}).get("execution_status") == "ok"
        ]

    # -- Curate -----------------------------------------------------------

    def observe(
        self,
        node_id: str,
        snapshot: Mapping[str, Any],
        *,
        injection: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Write the immutable Curate observation for one Algorithm Node."""
        path = self.observations_dir / f"{node_id}.json"
        existing = read_json(path)
        if isinstance(existing, dict):
            return existing
        node = self._require_node(node_id)
        activation = node.get("activation_evidence") or {}
        observation = {
            "node_id": node_id,
            "parent_id": node.get("parent_id"),
            "lineage_id": node["lineage_id"],
            "stage": node["stage"],
            "blueprint_version": node.get("blueprint_version"),
            "layer_id": node.get("layer_id"),
            "mechanism_signature": node.get("mechanism_signature") or "unspecified",
            "research_intent": node["research_intent"],
            "implementation_receipt": activation.get("implementation_receipt"),
            "finding_summary": activation.get("finding_summary"),
            "activation_evidence": node.get("activation_evidence"),
            "mechanism_result": node.get("mechanism_result") or "inconclusive",
            "replica_scores": {
                str(seed): finite_float(value)
                for seed, value in (node.get("aggregate_score") or {}).get("seed_scores", {}).items()
            },
            "aggregate_score": node.get("aggregate_score"),
            "anchor_eligibility": node.get("anchor_eligibility") or "inconclusive",
            "falsifier_status": activation.get("falsifier_status"),
            "applicability_conditions": list(
                activation.get("applicability_conditions")
                or node["research_intent"].get("applicability_conditions")
                or []
            ),
            "possible_failure_causes": list(activation.get("possible_failure_causes") or []),
            "round_injection_disposition": dict(injection) if injection else None,
            "cluster_id": None,
            "round": int(snapshot["round"]),
            "recorded_at": utc_now(),
        }
        validate_payload("curate_observation", observation, label="curate observation")
        write_evidence(path, observation)
        return observation

    def apply_curate_report(
        self, report: Mapping[str, Any], observations: Sequence[Mapping[str, Any]], round_number: int
    ) -> list[dict[str, Any]]:
        """Fold one Curate report into the append-only Mechanism Clusters."""
        payload = validate_payload("curate_report", dict(report), label="curate report")
        by_node = {str(item["node_id"]): dict(item) for item in observations}
        updated: list[dict[str, Any]] = []
        for update in payload["cluster_updates"]:
            cluster_id = cluster_id_for(update["stable_definition"])
            if update["cluster_id"] != cluster_id:
                raise EvidenceError(
                    f"cluster_id {update['cluster_id']} does not match its stable definition"
                )
            cluster = self._load_cluster(cluster_id, update["stable_definition"], round_number)
            claimed = [str(node_id) for node_id in update["node_ids"]]
            unknown = sorted(set(claimed) - set(by_node))
            if unknown:
                raise EvidenceError(
                    f"cluster {cluster_id} claims observations {unknown} that this round "
                    "did not produce"
                )
            for node_id in claimed:
                observation = by_node[node_id]
                if observation.get("cluster_id") not in (None, cluster_id):
                    raise EvidenceError(
                        f"observation {node_id} already belongs to cluster "
                        f"{observation['cluster_id']}; membership is immutable"
                    )
                if node_id in cluster["node_ids"]:
                    continue
                cluster["node_ids"].append(node_id)
                cluster["attempts"] += 1
                self._count_observation(cluster, observation)
                observation["cluster_id"] = cluster_id
                write_evidence(self.observations_dir / f"{node_id}.json", observation)
            cluster["last_seen_round"] = int(round_number)
            summary = cluster.setdefault("summary", [])
            # Re-entering a round must not grow the append-only summary again.
            if not any(int(entry["round"]) == int(round_number) for entry in summary):
                summary.append({"round": int(round_number), "text": update["summary_append"]})
            for condition in update.get("applicability_summary", []):
                if condition not in cluster["applicability_summary"]:
                    cluster["applicability_summary"].append(condition)
            write_evidence(self.clusters_dir / f"{cluster_id}.json", cluster)
            updated.append(cluster)
        return updated

    def may_reopen(self, cluster_id: str, intent: Mapping[str, Any]) -> None:
        """Check that a revisited Knowledge-only or refuted cluster is justified."""
        cluster = read_json(self.clusters_dir / f"{cluster_id}.json")
        if not isinstance(cluster, dict):
            raise EvidenceError(f"unknown Mechanism Cluster {cluster_id}")
        settled = int(cluster.get("refuted_count", 0)) + int(cluster.get("knowledge_only_count", 0))
        if settled and not (intent.get("revisit_rationale") or "").strip():
            raise EvidenceError(
                f"cluster {cluster_id} already settled this mechanism; a new Research "
                "Intent must explain why the earlier result does not settle the new case"
            )

    # -- dossiers ---------------------------------------------------------

    def dossier(self, lineage_id: str, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        """Build the read-only human-gate dossier for one frozen lineage."""
        view = self.view(lineage_id, snapshot)
        lineage = snapshot["lineages"][lineage_id]
        anchor_id = lineage.get("anchor")
        anchor = view["nodes"].get(str(anchor_id or ""), {})
        representative = view["nodes"].get(str(lineage.get("representative") or ""), {})
        blueprint = view["blueprints"].get(lineage_id)
        observations = [
            item for item in view["observations"].values() if item["lineage_id"] == lineage_id
        ]
        anchor_mean = macro_mean(anchor)
        base_mean = macro_mean(representative)
        dossier = {
            "lineage_id": lineage_id,
            "method_thesis": str((lineage.get("method_proposal") or {}).get("method_thesis") or ""),
            "best_anchor": anchor_id,
            "aggregate_score": anchor.get("aggregate_score"),
            "change_from_discovery_representative": (
                anchor_mean - base_mean if anchor_mean is not None and base_mean is not None else None
            ),
            "workflow_decomposition": blueprint,
            "layer_status": dict(lineage.get("layer_status") or {}),
            "anchor_history": list(lineage.get("anchor_history") or []),
            "retained_mechanisms": list(anchor.get("retained_mechanisms") or []),
            "knowledge_only_findings": [
                item
                for item in observations
                if item["mechanism_result"] == "confirmed"
                and item["anchor_eligibility"] in {"rejected", "inconclusive"}
            ],
            "refuted_or_exhausted": [
                item for item in observations if item["mechanism_result"] == "refuted"
            ],
            "ablation_receipts": [
                item
                for item in observations
                if (view["nodes"].get(item["node_id"]) or {}).get("role") == "ablation"
            ],
            "source_complexity": anchor.get("source_complexity"),
            "retained_mechanism_count": len(anchor.get("retained_mechanisms") or []),
            "remaining_headroom": sorted(
                {
                    condition
                    for item in observations
                    for condition in item.get("applicability_conditions", [])
                }
            ),
            "suggested_deep_research_questions": sorted(
                {
                    question
                    for layer in (blueprint or {}).get("workflow_layers", [])
                    for question in layer.get("research_questions", [])
                }
            ),
            "usage": {
                "nodes": len(view["nodes"]),
                "children_used": int(lineage.get("children_used", 0)),
                "waves_used": int(lineage.get("waves_used", 0)),
                "replicas": sum(len(node.get("evaluations") or []) for node in view["nodes"].values()),
                "oracle_calls": sum(
                    int((node.get("oracle_usage") or 0)) for node in view["nodes"].values()
                ),
            },
            "cross_lineage_comparison": [],
        }
        return validate_payload("lineage_dossier", dossier, label="lineage dossier")

    def confirmation_report(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        node_id = str(snapshot["nominated_node"])
        node = self._require_node(node_id)
        seeds = list(snapshot["settings"]["confirmation_seeds"])
        replicas = [self._load_replica(node_id, seed) for seed in seeds]
        present = [item for item in replicas if item is not None]
        scores = [finite_float(item["macro_score"]) for item in present]
        mean, deviation = _aggregate(scores)
        per_task = _per_task_statistics(present)
        report = {
            "node_id": node_id,
            "code_hash": node["code_hash"],
            "seed_results": {
                str(item["seed"]): finite_float(item["macro_score"]) for item in present
            },
            "macro_mean": mean,
            "macro_std": deviation,
            "per_task_mean": per_task["mean"],
            "per_task_std": per_task["std"],
            "profile_epoch": node.get("profile_epoch"),
            "suggestion_batch_size": int(node["research_intent"]["oracle_suggestion_batch_size"]),
            "locked": bool(snapshot.get("locked")),
            "completed_at": utc_now(),
        }
        return validate_payload("confirmation_report", report, label="confirmation report")

    def store_blueprint(self, blueprint: Mapping[str, Any]) -> dict[str, Any]:
        """Persist one Blueprint version beside its predecessors.

        A revision creates a new version. A historical version is never
        rewritten, so the Layer decomposition a past wave was judged under
        stays readable.
        """
        payload = dict(blueprint)
        write_evidence(self.blueprint_path(payload["lineage_id"], payload["blueprint_version"]), payload)
        return payload

    def blueprint_path(self, lineage_id: str, version: int) -> Path:
        return self.blueprints_dir / f"{lineage_id}-v{int(version):03d}.json"

    # -- internals --------------------------------------------------------

    def _create_node(
        self,
        node_id: str,
        code_hash: str,
        intent: Mapping[str, Any],
        result: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {
            "node_id": node_id,
            "parent_id": result.get("parent_node_id"),
            "lineage_id": str(result["lineage_id"]),
            "code_hash": code_hash,
            "stage": str(result["stage"]),
            "role": str(result.get("role") or "improve"),
            "blueprint_version": result.get("blueprint_version"),
            "layer_id": result.get("layer_id"),
            "profile_epoch": result.get("profile_epoch"),
            "research_intent": dict(intent),
            "mechanism_signature": intent.get("mechanism_signature") or "unspecified",
            "evaluations": [],
            "aggregate_score": None,
            "activation_evidence": None,
            "mechanism_result": None,
            "anchor_eligibility": None,
            "retained_mechanisms": list(result.get("retained_mechanisms") or []),
            "source_complexity": result.get("source_complexity"),
            "created_at": utc_now(),
        }

    def _store_replica(
        self,
        node_id: str,
        code_hash: str,
        raw: Mapping[str, Any],
        confirmation_seeds: Iterable[int],
    ) -> dict[str, Any]:
        seed = int(raw["seed"])
        previous = self._load_replica(node_id, seed)
        if (previous and raw.get('recording_hash') and
                previous.get('recording_hash') == raw['recording_hash'] and
                previous.get('accepted_ticket_id') == raw.get('accepted_ticket_id')):
            return previous
        replica = {
            "node_id": node_id,
            "code_hash": code_hash,
            "seed": seed,
            "seed_kind": "confirmation" if seed in set(confirmation_seeds) else "search",
            "execution_status": str(raw["execution_status"]),
            "macro_score": finite_float(raw.get("macro_score")),
            "per_task_scores": {
                str(task): finite_float(value)
                for task, value in dict(raw.get("per_task_scores") or {}).items()
            },
            "oracle_receipt": dict(raw["oracle_receipt"]),
            "resource_receipt": dict(raw["resource_receipt"]),
            "logs_and_artifacts": raw.get("logs_and_artifacts"),
            "attempt": int(previous["attempt"]) + 1 if previous else 1,
            "recorded_at": utc_now(),
        }
        for key in ('artifact_ref', 'accepted_ticket_id', 'recording_hash', 'execution_receipt'):
            if key in raw:
                replica[key] = raw[key]
        validate_payload("evaluation_replica", replica, label=f"replica {node_id} seed {seed}")
        write_evidence(self.replicas_dir / node_id / f"seed-{seed}.json", replica)
        return replica

    def _refresh(self, node: dict[str, Any], snapshot: Mapping[str, Any]) -> None:
        """Recompute aggregate evidence and the two independent result fields."""
        settings = snapshot["settings"]
        search_seeds = list(settings["search_seeds"])
        replicas = [self._load_replica(node["node_id"], seed) for seed in search_seeds]
        present = [item for item in replicas if item is not None]
        successful = [item for item in present if item["execution_status"] == "ok"]

        scores = [item["macro_score"] for item in successful]
        mean, deviation = _aggregate(scores)
        per_task = _per_task_statistics(successful)
        parent = self._load_node(str(node.get("parent_id") or "")) if node.get("parent_id") else None
        node["aggregate_score"] = {
            "seed_count": len(successful),
            "macro_mean": mean,
            "macro_std": deviation,
            "seed_scores": {str(item["seed"]): item["macro_score"] for item in present},
            "per_task_mean": per_task["mean"],
            "per_task_std": per_task["std"],
            "paired_delta_versus_anchor": _paired_delta(successful, parent, self),
            "complete": len(successful) == len(search_seeds),
        }
        node["execution_status"] = _rollup_status(present)
        node["oracle_usage"] = sum(
            int(item["oracle_receipt"].get("total_calls") or 0) for item in present
        )
        node["receipts_valid"] = bool(present) and all(
            item["oracle_receipt"].get("compliant") is True for item in present
        )
        node["task_safe"] = _task_safe(node, parent, settings)
        node["anchor_eligibility"] = _anchor_eligibility(node, parent, settings)
        validate_payload("algorithm_node", node, label=f"node {node['node_id']}")

    @staticmethod
    def _current_mechanisms(
        nodes: Mapping[str, Any], observations: Mapping[str, Any], snapshot: Mapping[str, Any]
    ) -> list[str]:
        """Mechanisms whose contribution was probed within the recent rounds."""
        cutoff = int(snapshot["round"]) - CURRENT_EVIDENCE_ROUNDS
        current: set[str] = set()
        for observation in observations.values():
            node = nodes.get(str(observation["node_id"]))
            if node is None or node.get("role") != "ablation":
                continue
            if int(observation.get("round", 0)) >= cutoff:
                current.add(str(observation["mechanism_signature"]))
        return sorted(current)

    def _load_cluster(self, cluster_id: str, definition: str, round_number: int) -> dict[str, Any]:
        existing = read_json(self.clusters_dir / f"{cluster_id}.json")
        if isinstance(existing, dict):
            return existing
        return {
            "cluster_id": cluster_id,
            "stable_definition": str(definition),
            "node_ids": [],
            "attempts": 0,
            "activation_confirmed_count": 0,
            "promotion_count": 0,
            "knowledge_only_count": 0,
            "refuted_count": 0,
            "inconclusive_count": 0,
            "best_mean_delta": None,
            "first_seen_round": int(round_number),
            "last_seen_round": int(round_number),
            "applicability_summary": [],
            "summary": [],
        }

    @staticmethod
    def _count_observation(cluster: dict[str, Any], observation: Mapping[str, Any]) -> None:
        mechanism = observation["mechanism_result"]
        eligibility = observation["anchor_eligibility"]
        if mechanism == "confirmed":
            cluster["activation_confirmed_count"] += 1
            if eligibility == "candidate":
                cluster["promotion_count"] += 1
            else:
                cluster["knowledge_only_count"] += 1
        elif mechanism == "refuted":
            cluster["refuted_count"] += 1
        else:
            cluster["inconclusive_count"] += 1
        delta = ((observation.get("aggregate_score") or {}).get("paired_delta_versus_anchor") or {}).get(
            "macro_mean"
        )
        value = finite_float(delta)
        best = finite_float(cluster.get("best_mean_delta"))
        if value is not None and (best is None or value > best):
            cluster["best_mean_delta"] = value

    def _load_node(self, node_id: str) -> dict[str, Any] | None:
        node = read_json(self.nodes_dir / f"{node_id}.json")
        return node if isinstance(node, dict) else None

    def _require_node(self, node_id: str) -> dict[str, Any]:
        node = self._load_node(node_id)
        if node is None:
            raise EvidenceError(f"unknown Algorithm Node {node_id}")
        return node

    def replicas(self, node_id: str, seeds) -> dict[str, Any]:
        """The recorded replica of every seed that has one, keyed by the seed as a string."""
        return {str(seed): read_json(path) for seed in seeds
                if (path := self.replicas_dir / str(node_id) / f"seed-{seed}.json").is_file()}

    def _load_replica(self, node_id: str, seed: int) -> dict[str, Any] | None:
        replica = read_json(self.replicas_dir / node_id / f"seed-{int(seed)}.json")
        return replica if isinstance(replica, dict) else None

    def load_blueprints(self) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
        """Return the newest Blueprint per lineage, and every version behind it."""
        current: dict[str, Any] = {}
        history: dict[str, list[dict[str, Any]]] = {}
        for path in sorted(self.blueprints_dir.glob("L*-v*.json")):
            record = read_json(path)
            if not isinstance(record, dict):
                continue
            lineage_id = str(record["lineage_id"])
            history.setdefault(lineage_id, []).append(record)
            current[lineage_id] = record
        return current, history

    @staticmethod
    def _load_all(directory: Path, pattern: str, key: str) -> dict[str, Any]:
        records: dict[str, Any] = {}
        for path in sorted(directory.glob(pattern)):
            record = read_json(path)
            if isinstance(record, dict) and key in record:
                records[str(record[key])] = record
        return records


# --------------------------------------------------------------------------
# Score aggregation and the two-part result
# --------------------------------------------------------------------------


def _aggregate(scores: Sequence[Any]) -> tuple[float | None, float | None]:
    values = [value for value in (finite_float(score) for score in scores) if value is not None]
    if not values:
        return None, None
    return statistics.fmean(values), (statistics.pstdev(values) if len(values) > 1 else 0.0)


def _per_task_statistics(replicas: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float | None]]:
    collected: dict[str, list[float]] = {}
    for replica in replicas:
        for task, value in (replica.get("per_task_scores") or {}).items():
            number = finite_float(value)
            if number is not None:
                collected.setdefault(str(task), []).append(number)
    return {
        "mean": {task: statistics.fmean(values) for task, values in sorted(collected.items())},
        "std": {
            task: (statistics.pstdev(values) if len(values) > 1 else 0.0)
            for task, values in sorted(collected.items())
        },
    }


def _paired_delta(
    replicas: Sequence[Mapping[str, Any]], parent: Mapping[str, Any] | None, ledger: "Ledger"
) -> dict[str, Any] | None:
    """Per-seed delta against the Parent, which is the comparison baseline."""
    if parent is None:
        return None
    deltas: dict[str, float] = {}
    for replica in replicas:
        baseline = ledger._load_replica(str(parent["node_id"]), int(replica["seed"]))
        child_score = finite_float(replica.get("macro_score"))
        parent_score = finite_float((baseline or {}).get("macro_score"))
        if child_score is not None and parent_score is not None:
            deltas[str(replica["seed"])] = child_score - parent_score
    if not deltas:
        return None
    mean, deviation = _aggregate(list(deltas.values()))
    return {"by_seed": deltas, "macro_mean": mean, "macro_std": deviation}


def _rollup_status(replicas: Sequence[Mapping[str, Any]]) -> str:
    if not replicas:
        return "retryable"
    statuses = {item["execution_status"] for item in replicas}
    if "retryable" in statuses:
        return "retryable"
    if "buggy" in statuses:
        return "buggy"
    return "ok"


def _task_safe(
    node: Mapping[str, Any], parent: Mapping[str, Any] | None, settings: Mapping[str, Any]
) -> bool:
    """No material regression on a non-degenerate task."""
    if parent is None:
        return True
    degenerate = set(settings.get("degenerate_task_ids") or [])
    margins = settings["task_regression_margins"]
    child_tasks = (node.get("aggregate_score") or {}).get("per_task_mean") or {}
    parent_tasks = (parent.get("aggregate_score") or {}).get("per_task_mean") or {}
    for task, value in child_tasks.items():
        if task in degenerate:
            continue
        child_score = finite_float(value)
        parent_score = finite_float(parent_tasks.get(task))
        if child_score is None or parent_score is None:
            continue
        if parent_score - child_score > float(margins.get(task, 0.0)):
            return False
    return True


def _anchor_eligibility(
    node: Mapping[str, Any], parent: Mapping[str, Any] | None, settings: Mapping[str, Any]
) -> str:
    """Answer whether this node has enough score evidence to compete for Anchor.

    ``mechanism_result`` answers a different question — whether the intended
    mechanism happened — so a confirmed but materially inferior mechanism stays
    Knowledge-only rather than becoming a failure.
    """
    mechanism = node.get("mechanism_result")
    if mechanism == "refuted":
        return "ineligible"
    aggregate = node.get("aggregate_score") or {}
    if node.get("execution_status") != "ok" or not aggregate.get("complete"):
        return "inconclusive"
    if not node.get("receipts_valid", False):
        return "ineligible"
    if mechanism is None or mechanism == "inconclusive":
        return "inconclusive"
    if not node.get("task_safe", True):
        return "rejected"
    delta = (aggregate.get("paired_delta_versus_anchor") or {}).get("macro_mean")
    value = finite_float(delta)
    if value is None:
        return "candidate" if parent is None else "inconclusive"
    threshold = minimum_mean_effect(settings, str(node.get("stage") or "discovery"))
    return "rejected" if value < -threshold else "candidate"


def minimum_mean_effect(settings: Mapping[str, Any], stage: str) -> float:
    """The smallest mean score effect that counts in this stage.

    A stage the settings do not name takes the Research-in-Depth value: Finetune
    refines under that stage's profile, and so does hidden confirmation.
    """
    by_stage = settings["minimum_mean_effect_by_stage"]
    return float(by_stage[stage] if stage in by_stage else by_stage["research_in_depth"])
