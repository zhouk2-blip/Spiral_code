"""Execution: slots, the replica queue, the Slurm boundary, and receipts.

This module reports execution facts and never decides scientific merit. It
derives Execution Slots from the assigned GPUs, expands a work plan into replica
jobs, runs each job inside the ordinary Slurm resource boundary, and turns the
evaluator's output into the oracle and resource receipts that make a replica
eligible for ranking.

Adding GPUs adds slots and therefore concurrency. It changes nothing about the
evidence a node needs.
"""
from __future__ import annotations

import time
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

from . import ProtocolError, canonical_hash, finite_float, read_json, utc_now, write_json
from .evidence import compute_code_hash, source_complexity

MARKER_PHASES = ("prepared", "artifact_published")


class ExecutionError(ProtocolError):
    """Raised when a slot, lease, or replica job cannot be executed or recovered."""


def slurm_allocation() -> dict[str, Any] | None:
    """Read the live allocation, never a GPU count inherited from an old shell.

    Outside Slurm the saved settings remain usable for offline planning/replay.
    Inside Slurm, controller failures and expired/CPU-only jobs are errors: a
    configured GPU list must not silently stand in for an actual allocation.
    GPU ids here are logical slot labels; srun chooses the physical devices.
    """
    job_id = os.environ.get('SLURM_JOB_ID') or os.environ.get('SLURM_JOBID')
    if not job_id:
        return None
    if not re.fullmatch(r'\d+(?:_\d+)?(?:\+\d+)?', job_id):
        raise ExecutionError('invalid Slurm job id in the environment')
    cluster = os.environ.get('SLURM_CLUSTER_NAME')
    command = ['scontrol', '--oneliner']
    if cluster:
        command += ['--clusters', cluster]
    command += ['show', 'job', job_id]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExecutionError(f'cannot verify Slurm allocation {job_id}: {exc}') from exc
    if result.returncode:
        raise ExecutionError(f'cannot verify Slurm allocation {job_id}: {result.stderr.strip() or result.stdout.strip()}')
    records = [line for line in result.stdout.splitlines() if line.strip()]
    if len(records) != 1:
        raise ExecutionError(f'expected one Slurm allocation for {job_id}')
    fields = dict(re.findall(r'(?:^|\s)(\w+)=(\S*)', records[0]))
    if fields.get('JobState') != 'RUNNING':
        raise ExecutionError(f'Slurm allocation {job_id} is {fields.get("JobState", "unknown")}, not RUNNING')
    owner = re.fullmatch(r'.*\((\d+)\)', fields.get('UserId', ''))
    if not owner or int(owner[1]) != os.getuid():
        raise ExecutionError(f'Slurm allocation {job_id} does not belong to the current user')
    tres = dict(item.split('=', 1) for item in fields.get('AllocTRES', '').split(',') if '=' in item)
    try:
        # Slurm commonly reports both the total and a typed subtotal. Do not
        # count a GPU twice; fall back to typed totals only if needed.
        count = int(tres['gres/gpu']) if 'gres/gpu' in tres else sum(
            int(value) for name, value in tres.items() if name.startswith('gres/gpu:'))
    except ValueError as exc:
        raise ExecutionError(f'invalid allocated GPU count for Slurm job {job_id}') from exc
    if count < 1:
        raise ExecutionError(f'Slurm allocation {job_id} has no allocated GPUs')
    return {'job_id': job_id, 'cluster': cluster, 'node_list': fields.get('NodeList'),
            'assigned_gpu_ids': list(range(count)), 'execution_slot_count': count}


def check_slot_resize(root: Path, gpu_ids: Sequence[int]) -> list[Path]:
    """Preflight a boundary resize without removing any unfinished slot work.

    Return only obsolete idle slot records. The caller holds the shared slot
    lock, persists the new campaign settings, then registers the new pool.
    """
    obsolete = []
    indices = set(range(len(gpu_ids)))
    for path in root.glob('slot-*'):
        match = re.match(r'slot-(\d+)(?:\.|$)', path.name)
        if match:
            indices.add(int(match[1]))
    for path in (root.parent / '.worktrees').glob('slot-*'):
        if path.name.removeprefix('slot-').isdigit():
            indices.add(int(path.name.removeprefix('slot-')))
    for slot in sorted(indices):
        record_path = root / f'slot-{slot}.json'
        record = read_json(record_path) or {}
        unfinished = any((root / f'slot-{slot}.{suffix}.json').exists()
                         for suffix in ('ticket', 'finalized', 'blueprint', 'cleanup'))
        if (record.get('state') == 'busy' or unfinished
                or (root.parent / '.worktrees' / f'slot-{slot}').exists()):
            raise ExecutionError(f'cannot resize execution slots: slot {slot} has unfinished work; reconcile/finalize it first')
        if slot >= len(gpu_ids) and record_path.exists():
            obsolete.append(record_path)
    return obsolete


# --------------------------------------------------------------------------
# Execution Slots
# --------------------------------------------------------------------------


class SlotPool:
    """One Execution Slot per assigned GPU, each running one replica at a time."""

    def __init__(self, root: Path, assigned_gpu_ids: Sequence[int]) -> None:
        self.root = Path(root)
        self.gpu_ids = [int(value) for value in assigned_gpu_ids]
        if len(set(self.gpu_ids)) != len(self.gpu_ids):
            raise ExecutionError("assigned_gpu_ids must be distinct")

    @property
    def count(self) -> int:
        return len(self.gpu_ids)

    def register(self) -> list[dict[str, Any]]:
        """Materialise the slot records; the count follows the assigned GPUs."""
        slots = []
        for index, gpu_id in enumerate(self.gpu_ids):
            record = {
                "slot": index,
                "gpu_id": gpu_id,
                "state": "idle",
                "ticket_id": None,
                "seed": None,
                "registered_at": utc_now(),
            }
            path = self._path(index)
            existing = read_json(path)
            if existing and existing.get('state') == 'busy' and existing.get('gpu_id') != gpu_id:
                raise ExecutionError('cannot remap a GPU while its slot belongs to an active ticket')
            if isinstance(existing, dict) and existing.get("gpu_id") == gpu_id:
                record = existing
            write_json(path, record)
            slots.append(record)
        return slots

    def claim(self, slot: int, ticket_id: str, seed: int) -> dict[str, Any]:
        record = self._require(slot)
        if record["state"] == "busy" and record.get("ticket_id") != ticket_id:
            raise ExecutionError(f"slot {slot} is already running {record['ticket_id']}")
        record.update(
            {"state": "busy", "ticket_id": ticket_id, "seed": int(seed), "claimed_at": utc_now()}
        )
        write_json(self._path(slot), record)
        return record

    def release(self, slot: int) -> dict[str, Any]:
        record = self._require(slot)
        record.update({"state": "idle", "ticket_id": None, "seed": None, "released_at": utc_now()})
        write_json(self._path(slot), record)
        return record

    def idle(self) -> list[int]:
        return [
            index
            for index in range(self.count)
            if (read_json(self._path(index)) or {}).get("state") != "busy"
        ]

    def _path(self, slot: int) -> Path:
        return self.root / f"slot-{int(slot)}.json"

    def _require(self, slot: int) -> dict[str, Any]:
        record = read_json(self._path(slot))
        if not isinstance(record, dict):
            raise ExecutionError(f"Execution Slot {slot} is not registered")
        return record


# --------------------------------------------------------------------------
# Replica queue
# --------------------------------------------------------------------------


def build_queue(work_plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Expand a work plan into replica jobs.

    One Child normally produces one job per Search Seed. A slot executes them
    one at a time, so the queue may be longer than the slot count without
    changing the evidence any node requires.
    """
    jobs: list[dict[str, Any]] = []
    for ticket in work_plan["tickets"]:
        for seed in ticket["seeds"]:
            jobs.append(
                {
                    "job_id": f"{ticket['ticket_id']}-s{int(seed)}",
                    "ticket_id": ticket["ticket_id"],
                    "kind": ticket["kind"],
                    "lineage_id": ticket["lineage_id"],
                    "seed": int(seed),
                    "stage": work_plan["stage"],
                    "suggestion_batch_size": int(work_plan["suggestion_batch_size"]),
                    "task_timeout_seconds": int(work_plan["task_timeout_seconds"]),
                    "node_timeout_seconds": int(work_plan["node_timeout_seconds"]),
                    "status": "pending",
                }
            )
    return jobs


def run(
    work_plan: Mapping[str, Any],
    assigned_resources: Mapping[str, Any],
    runner: Callable[[Mapping[str, Any], int, int], Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Execute every replica job in the plan and return the completed results.

    ``runner`` performs one evaluation on one slot and returns its raw facts.
    Concurrency comes from the slot count alone; the queue order and the
    evidence requirements are identical for one slot or eight.
    """
    pool = SlotPool(Path(assigned_resources["slots_root"]), assigned_resources["assigned_gpu_ids"])
    pool.register()
    completed: list[dict[str, Any]] = []
    for job in build_queue(work_plan):
        slot = _next_idle(pool)
        gpu_id = pool.gpu_ids[slot]
        pool.claim(slot, job["ticket_id"], job["seed"])
        try:
            completed.append(dict(runner(job, slot, gpu_id)))
        finally:
            pool.release(slot)
    return completed


def _next_idle(pool: SlotPool, *, poll_seconds: float = 1.0) -> int:
    while True:
        idle = pool.idle()
        if idle:
            return idle[0]
        time.sleep(poll_seconds)


# --------------------------------------------------------------------------
# Slurm boundary
# --------------------------------------------------------------------------


def srun_command(profile: Mapping[str, Any], command: Sequence[str]) -> list[str]:
    """Build the ordinary Slurm resource boundary for one Execution Slot.

    ``srun`` bounds the resources a cooperative Candidate may use. It is not a
    hostile-code sandbox, and the separate Candidate and Evaluator environments
    are what prevent dependency contamination.
    """
    if profile["resource_enforcement"] != "slurm-exclusive-exact":
        raise ExecutionError(
            f"unsupported resource enforcement {profile['resource_enforcement']}"
        )
    return [
        "srun",
        "--exclusive",
        "--exact",
        "--nodes=1",
        "--ntasks=1",
        f"--cpus-per-task={int(profile['cpu_cores'])}",
        f"--mem={int(profile['memory_mb'])}M",
        f"--gres=gpu:{int(profile.get('gpu_count', 1))}",
        *command,
    ]


# --------------------------------------------------------------------------
# Receipts
# --------------------------------------------------------------------------


def oracle_receipt(summary: Mapping[str, Any], profile: Mapping[str, Any]) -> dict[str, Any]:
    """Prove that one replica respected the frozen oracle budget and batch size.

    A result that exceeds the budget, or cannot prove it stayed inside it, is
    ineligible for ranking and Anchor selection.
    """
    budget = int(profile["oracle_budget_per_task"])
    batch = int(profile["suggestion_batch_size"])
    tasks = [task for task in summary.get("tasks", []) if isinstance(task, Mapping)]
    calls = {str(task.get("task")): int(task.get("oracle_calls") or 0) for task in tasks}
    total = sum(calls.values())

    violation: str | None = None
    if int(summary.get("budget_per_task") or 0) != budget:
        violation = f"replica ran with budget_per_task={summary.get('budget_per_task')}, not {budget}"
    elif int(summary.get("suggestion_batch_size") or batch) != batch:
        violation = (
            f"replica ran with suggestion batch {summary.get('suggestion_batch_size')}, "
            f"not the frozen {batch}"
        )
    elif any(value > budget for value in calls.values()):
        violation = "an objective exceeded its oracle-call budget"
    elif summary.get("status") == "ok" and any(value != budget for value in calls.values()):
        violation = "a successful objective did not exhaust its oracle budget"
    elif int(summary.get("total_oracle_evaluations", -1)) != total:
        violation = "total_oracle_evaluations disagrees with the per-objective ledger"

    return {
        "budget_per_task": budget,
        "suggestion_batch_size": batch,
        "calls_by_task": calls,
        "total_calls": total,
        "compliant": violation is None,
        "violation": violation,
    }


def resource_receipt(
    *,
    slot: int,
    gpu_id: int,
    profile: Mapping[str, Any],
    wall_seconds: float | None = None,
) -> dict[str, Any]:
    return {
        "slot": int(slot),
        "gpu_id": int(gpu_id),
        "stage": str(profile["stage"]),
        "task_timeout_seconds": int(profile["task_timeout_seconds"]),
        "prepare_timeout_seconds": int(profile["prepare_timeout_seconds"]),
        "node_timeout_seconds": int(profile["node_timeout_seconds"]),
        "cpu_cores": int(profile["cpu_cores"]),
        "memory_mb": int(profile["memory_mb"]),
        "gpu_count": int(profile.get("gpu_count", 1)),
        "resource_enforcement": str(profile["resource_enforcement"]),
        "wall_seconds": finite_float(wall_seconds),
        "settings_hash": str(profile["settings_hash"]),
    }


def replica_from_summary(
    summary: Mapping[str, Any],
    *,
    seed: int,
    slot: int,
    gpu_id: int,
    profile: Mapping[str, Any],
    artifact_dir: Path | None = None,
) -> dict[str, Any]:
    """Turn one evaluator summary into an Evaluation Replica payload."""
    tasks = [task for task in summary.get("tasks", []) if isinstance(task, Mapping)]
    return {
        "seed": int(seed),
        "execution_status": str(summary.get("status") or "retryable"),
        "macro_score": finite_float(summary.get("val_score")),
        "per_task_scores": {
            str(task.get("task")): finite_float(task.get("final_top1")) for task in tasks
        },
        "oracle_receipt": oracle_receipt(summary, profile),
        "resource_receipt": resource_receipt(
            slot=slot,
            gpu_id=gpu_id,
            profile=profile,
            wall_seconds=summary.get("wall_seconds"),
        ),
        "logs_and_artifacts": str(artifact_dir) if artifact_dir else None,
    }


def completed_result(
    ticket: Mapping[str, Any],
    *,
    source: bytes,
    dependency_lock: bytes,
    research_intent: Mapping[str, Any],
    replicas: Sequence[Mapping[str, Any]],
    analysis: Mapping[str, Any] | None = None,
    molecular: Mapping[str, Any] | None = None,
    profile_epoch: int | None = None,
    candidate_bundle_identity: bytes = b"",
    candidate_source_complexity: int | None = None,
) -> dict[str, Any]:
    """Assemble what the evidence ledger records for one finished ticket."""
    return {
        "ticket_id": ticket["ticket_id"],
        "lineage_id": ticket["lineage_id"],
        "parent_node_id": ticket.get("parent_node_id"),
        "target_node_id": ticket.get("node_id"),
        "stage": ticket["stage"],
        "role": _node_role(ticket),
        "layer_id": ticket.get("layer_id"),
        "blueprint_version": ticket.get("blueprint_version"),
        "profile_epoch": profile_epoch,
        "code_hash": compute_code_hash(source, dependency_lock, candidate_bundle_identity),
        "source_complexity": (candidate_source_complexity if candidate_source_complexity is not None
                              else source_complexity(source)),
        "research_intent": dict(research_intent),
        "replicas": [dict(item) for item in replicas],
        "analysis": dict(analysis) if analysis else None,
        "molecular": dict(molecular) if molecular else None,
        "seeds": sorted({int(item["seed"]) for item in replicas}),
    }


def replica_from_artifacts(directory, *, seed, slot, gpu_id, profile, run_tag, ticket_id):
    """Record a real execution failure without inventing scores or oracle usage."""
    from src.evaluator.evaluation_contract import EvaluationContractError, validate_candidate_evaluation_payload
    receipt = read_json(directory / 'execution.json')
    expected = {'run_tag': run_tag, 'ticket_id': ticket_id, 'slot': slot, 'seed': seed,
                'profile_hash': canonical_hash(profile)}
    if receipt and any(receipt.get(key) != value for key, value in expected.items()):
        raise ExecutionError('failure receipt belongs to a different ticket, seed or profile')
    invalid = None
    try:
        summary = read_json(directory / 'summary.json')
    except ProtocolError as exc:
        if not isinstance(exc.__cause__, json.JSONDecodeError):
            raise
        summary = None
        invalid = str(exc)
    if summary is not None:
        try:
            validate_candidate_evaluation_payload(summary)
            if summary['seed'] != seed:
                raise ExecutionError('summary seed differs from its ticket directory')
            replica = replica_from_summary(summary, seed=seed, slot=slot, gpu_id=gpu_id,
                                           profile=profile, artifact_dir=directory)
            if receipt:
                replica['execution_receipt'] = receipt
                if receipt['status'] != 'ok':
                    replica['execution_status'] = receipt['status']
            return replica
        except EvaluationContractError as exc:
            invalid = str(exc)
    if receipt is None:
        if invalid:
            raise ExecutionError('invalid summary has no trusted execution receipt: ' + invalid)
        return None
    if receipt.get('status') not in {'retryable', 'buggy', 'invalid'}:
        raise ExecutionError('a missing/invalid summary cannot represent a successful evaluation')
    return {'seed': seed, 'execution_status': receipt['status'], 'macro_score': None,
            'per_task_scores': {}, 'logs_and_artifacts': str(directory),
            'oracle_receipt': {'budget_per_task': profile['oracle_budget_per_task'],
                'suggestion_batch_size': profile['suggestion_batch_size'], 'calls_by_task': {},
                'compliant': False, 'violation': 'Evaluator summary unavailable; oracle consumption is unknown.'},
            'resource_receipt': resource_receipt(slot=slot, gpu_id=gpu_id, profile=profile),
            'execution_receipt': receipt}


def _node_role(ticket: Mapping[str, Any]) -> str:
    """Classify the node this ticket produces.

    A replication or baseline re-runs an existing algorithm, so it is never a
    research Child. An integration wave is scoped to contribution measurement,
    so it is an ablation even though its ticket kind is ``improve``.
    """
    kind = str(ticket["kind"])
    if kind == "draft":
        return "root"
    if kind in {"replication", "baseline"}:
        return "replication"
    if kind in {"ablation", "recovery"}:
        return kind
    if str(ticket.get("role") or "") == "probe_or_ablation":
        return "ablation"
    return "improve"


# --------------------------------------------------------------------------
# Restart-safe finalization
# --------------------------------------------------------------------------


def begin_marker(path: Path, identity: Mapping[str, Any]) -> dict[str, Any]:
    """Record the durable intent to finalize one slot before it is acted on."""
    required = {"run_tag", "slot", "ticket_id", "seed"}
    missing = sorted(required - set(identity))
    if missing:
        raise ExecutionError(f"Finalization Marker is missing identity fields {missing}")
    marker = {**dict(identity), "phase": MARKER_PHASES[0], "created_at": utc_now()}
    write_json(path, marker)
    return marker


def advance_marker(path: Path, phase: str) -> dict[str, Any]:
    if phase not in MARKER_PHASES:
        raise ExecutionError(f"unknown finalization phase {phase}")
    marker = read_json(path)
    if not isinstance(marker, dict):
        raise ExecutionError(f"no Finalization Marker at {path}")
    if MARKER_PHASES.index(phase) < MARKER_PHASES.index(marker["phase"]):
        return marker
    marker["phase"] = phase
    marker["updated_at"] = utc_now()
    write_json(path, marker)
    return marker


def marker_ready(path: Path) -> bool:
    marker = read_json(path)
    return isinstance(marker, dict) and marker.get("phase") == MARKER_PHASES[-1]


def recover(pool: SlotPool, markers_root: Path, *, run_tag=None, settings_hash=None) -> list[dict[str, Any]]:
    """Reconcile slots after a restart; a stale claim never blocks the queue."""
    recovered: list[dict[str, Any]] = []
    for index in range(pool.count):
        owner = read_json(markers_root / f'slot-{index}.ticket.json', {})
        if run_tag is not None and owner:
            if owner.get('run_tag', run_tag) != run_tag or (owner.get('stage_profile') or {}).get('settings_hash') != settings_hash:
                continue
        record = read_json(pool._path(index))
        if not isinstance(record, dict) or record.get("state") != "busy":
            continue
        marker = markers_root / f"slot-{index}.finalized.json"
        recovered.append(
            {
                "slot": index,
                "ticket_id": record.get("ticket_id"),
                "seed": record.get("seed"),
                "finalizable": marker_ready(marker),
            }
        )
        pool.release(index)
    return recovered


def iter_summaries(artifact_root: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    """Yield ``(seed, summary)`` for every evaluator summary under one node."""
    for path in sorted(artifact_root.glob("seed-*/summary.json")):
        seed = int(path.parent.name.split("-", 1)[1])
        summary = read_json(path)
        if isinstance(summary, dict):
            yield seed, summary
