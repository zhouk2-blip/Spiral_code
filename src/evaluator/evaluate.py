#!/usr/bin/env python3
"""Evaluate one optimizer on five independent POLI molecular tasks."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Sequence


# Run as a script, this file sees only its own directory; the evaluator modules
# are imported as the ``src.evaluator`` package from the repository root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.evaluator.optimizer_process import Optimizer, OptimizerError, check_interpreter, copy_optimizer
from src.evaluator.evaluation_contract import (
    CandidateEvaluationResult,
    ObjectiveResult,
    STANDARD_BENCHMARK_SUITE,
    BENCHMARK_OBJECTIVES,
)


class OracleError(RuntimeError):
    """POLI or its objective failed independently of the optimizer."""


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def load_config(path: Path) -> dict[str, Any]:
    config = json.loads(path.read_text(encoding="utf-8"))
    if config["suite"] != STANDARD_BENCHMARK_SUITE:
        raise ValueError("search and confirmation both use the five benchmark tasks")
    slugs = tuple(task["slug"] for task in config["tasks"])
    if slugs != BENCHMARK_OBJECTIVES:
        raise ValueError(f"suite {config['suite']!r} tasks must be exactly {BENCHMARK_OBJECTIVES}")
    if int(config["initial_evaluations"]) != 10:
        raise ValueError("the benchmark requires exactly 10 initial molecules")
    if int(config["suggestion_batch_size"]) < 1:
        raise ValueError("suggestion_batch_size must be a positive integer")
    return config


def canonicalize(smiles: str) -> str | None:
    from rdkit import Chem

    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        return None
    return Chem.MolToSmiles(molecule, canonical=True, isomericSmiles=True)


def create_oracle(task: str, seed: int, budget: int):
    """Use POLI's public unified factory; no task-specific wrapper is needed."""
    try:
        import poli

        problem = poli.create(
            task,
            seed=seed,
            batch_size=None,
            parallelize=False,
            evaluation_budget=budget,
            string_representation="SMILES",
            quiet=True,
        )
    except Exception as exc:
        raise OracleError(f"could not create POLI task {task}: {exc}") from exc
    return problem.black_box


def score_smiles(oracle, task: str, smiles: Sequence[str], backend: str) -> list[float]:
    if backend == "fake":
        values = []
        for molecule in smiles:
            raw = hashlib.sha256(f"{task}\0{molecule}".encode()).digest()
            values.append(int.from_bytes(raw[:8], "big") / float(2**64 - 1))
        return values
    try:
        import numpy as np

        values = np.asarray(oracle(np.asarray(smiles, dtype=str)), dtype=float).reshape(-1)
    except Exception as exc:
        raise OracleError(f"POLI task {task} failed: {exc}") from exc
    if len(values) != len(smiles):
        raise OracleError(f"POLI returned {len(values)} scores for {len(smiles)} molecules")
    scores = [float(value) for value in values]
    if any(not math.isfinite(value) or not 0.0 <= value <= 1.0 for value in scores):
        raise OracleError(f"POLI task {task} returned a score outside [0, 1]")
    return scores


def select_batch(message, batch_size, seen, remaining):
    """Return billable canonical molecules and the reason for every rejected proposal."""
    if message.get("type") != "suggest":
        raise OptimizerError("expected a suggest message")
    suggestions = message.get("smiles")
    if not isinstance(suggestions, list) or len(suggestions) != batch_size:
        raise OptimizerError(f"suggest.smiles must contain exactly {batch_size} entries")
    accepted = {}
    rejected = []
    for raw in suggestions:
        if not isinstance(raw, str):
            raise OptimizerError("every suggestion must be a SMILES string")
        canonical = canonicalize(raw)
        if canonical is None:
            reason = "invalid"
        elif canonical in seen or canonical in accepted:
            reason = "duplicate"
        elif len(accepted) >= remaining:
            reason = "budget_full"
        else:
            accepted[canonical] = raw
            continue
        rejected.append({"smiles": raw, "reason": reason})
    return accepted, rejected


def evaluate_task(task, seed, budget, initial_smiles, optimizer: Optimizer, artifact_dir,
                  corpus, output_dir: Path, device, backend, config) -> ObjectiveResult:
    """Run one anonymous optimizer process and retain its decisions and billed scores."""
    started = time.monotonic()
    deadline = started + config["task_timeout_seconds"]
    trajectory_path = output_dir / "trajectories" / f"{task}.jsonl"
    trace_path = output_dir / "decisions" / f"{task}.jsonl"
    stderr_path = output_dir / "logs" / f"{task}.log"
    for path in (trajectory_path, trace_path, stderr_path):
        path.parent.mkdir(exist_ok=True, parents=True)

    oracle = None if backend == "fake" else create_oracle(task, seed, budget)
    before_oracle = time.monotonic()
    initial_scores = score_smiles(oracle, task, initial_smiles, backend)
    oracle_seconds = time.monotonic() - before_oracle
    seen = dict(zip(initial_smiles, initial_scores))
    initial_best = best = max(initial_scores)
    best_curve = [best] * len(seen)  # The optimizer receives all ten starting observations together.
    attempts = Counter()
    batch_size = config["suggestion_batch_size"]

    with (trajectory_path.open("w", encoding="utf-8") as trajectory,
          trace_path.open("w", encoding="utf-8") as trace):
        observations = []
        for index, (smiles, score) in enumerate(seen.items(), start=1):
            observation = {"smiles": smiles, "score": score}
            observations.append(observation)
            row = {**observation, "evaluation": index, "source": "initial", "best_so_far": best}
            trajectory.write(json.dumps(row) + "\n")
        trajectory.flush()

        with optimizer.objective(artifact_dir, device, stderr_path, deadline) as session:
            session.send({
                "type": "init", "protocol_version": 1, "seed": seed,
                "suggestion_batch_size": batch_size, "initial_observations": observations,
                "budget_remaining": budget - len(seen), "corpus_path": str(corpus),
                "artifact_dir": str(artifact_dir), "device": device,
            })
            while len(seen) < budget:
                message = session.receive(deadline)
                if sum(attempts.values()) + batch_size > config["proposal_limit"]:
                    raise OptimizerError("proposal limit exceeded")
                batch, rejected = select_batch(message, batch_size, seen, budget - len(seen))
                attempts.update(item["reason"] for item in rejected)
                accepted = []
                if batch:
                    before_oracle = time.monotonic()
                    scores = score_smiles(oracle, task, list(batch), backend)
                    oracle_seconds += time.monotonic() - before_oracle
                    for (canonical, raw), score in zip(batch.items(), scores):
                        seen[canonical] = score
                        best = max(score, best)
                        best_curve.append(best)
                        entry = {"smiles": raw, "canonical_smiles": canonical, "score": score}
                        accepted.append(entry)
                        row = {**entry, "evaluation": len(seen), "source": "optimizer", "best_so_far": best}
                        trajectory.write(json.dumps(row) + "\n")
                    trajectory.flush()
                    attempts["accepted"] += len(accepted)
                feedback = {"type": "observe", "accepted": accepted, "rejected": rejected,
                            "evaluations_used": len(seen), "budget_remaining": budget - len(seen),
                            "best_so_far": best}
                trace.write(json.dumps({"suggestion": message, "feedback": feedback}) + "\n")
                trace.flush()
                session.send(feedback)
            session.send({"type": "stop", "reason": "budget_exhausted",
                          "evaluations_used": budget, "final_best": best})
            session.finish_after_stop(config["stop_grace_seconds"])

    return ObjectiveResult.success(
        task=task, seed=seed, oracle_calls=len(seen), initial_top1=initial_best,
        final_top1=best, auc=sum(best_curve) / len(best_curve),
        accepted_attempts=attempts["accepted"], invalid_attempts=attempts["invalid"],
        duplicate_attempts=attempts["duplicate"], budget_full_attempts=attempts["budget_full"],
        oracle_seconds=oracle_seconds, wall_seconds=time.monotonic() - started,
        trajectory=trajectory_path.relative_to(output_dir).as_posix(),
    )


def safe_evaluate_task(**kwargs) -> ObjectiveResult:
    started = time.monotonic()
    task = kwargs["task"]
    seed = kwargs["seed"]
    status = ""
    error_kind = ""
    error = ""
    trajectory = kwargs["output_dir"] / "trajectories" / f"{task}.jsonl"
    trajectory.unlink(missing_ok=True)
    try:
        result = evaluate_task(**kwargs)
    except OptimizerError as exc:
        status = "buggy"
        error_kind = "candidate"
        error = str(exc) or type(exc).__name__
    except Exception as exc:
        status = "retryable"
        error_kind = "infrastructure"
        error = str(exc) or type(exc).__name__
    if status:
        oracle_calls = (
            sum(1 for line in trajectory.read_text(encoding="utf-8").splitlines() if line)
            if trajectory.is_file()
            else 0
        )
        result = ObjectiveResult.failure(
            status=status,
            error_kind=error_kind,
            error=error,
            task=task,
            seed=seed,
            oracle_calls=oracle_calls,
            wall_seconds=time.monotonic() - started,
            trajectory=trajectory.relative_to(kwargs["output_dir"]).as_posix(),
        )
    write_json(
        kwargs["output_dir"] / "tasks" / f"{task}.json", result.to_dict()
    )
    return result


def run_tasks(common: dict[str, Any], device: str) -> list[ObjectiveResult]:
    """Run the suite's Objectives serially on the node's explicitly selected device."""
    results = []
    for task in BENCHMARK_OBJECTIVES:
        result = safe_evaluate_task(**common, task=task, device=device)
        results.append(result)
        if result.status == "retryable":
            break
    return results


def main(argv=None) -> int:
    """Prepare the optimizer for one seed, run five independent tasks, and save their mean."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--optimizer", "--candidate", dest="optimizer", type=Path, required=True,
                        help="Path to optimize.py.")
    parser.add_argument("--optimizer-python", "--candidate-python", dest="optimizer_python", type=Path,
                        help="Interpreter with optimizer libraries.")
    parser.add_argument("--config", type=Path, default=_REPO_ROOT / "data/benchmark_tasks.json")
    parser.add_argument("--data-dir", type=Path, default=_REPO_ROOT / "data/guacamol")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--suggestion-batch-size", type=int)
    parser.add_argument("--task-timeout-seconds", type=int)
    parser.add_argument("--prepare-timeout-seconds", type=int)
    parser.add_argument("--smoke", action="store_true", help="Use a fake oracle for one feedback batch per task.")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    for setting in ("suggestion_batch_size", "task_timeout_seconds", "prepare_timeout_seconds"):
        value = getattr(args, setting)
        if value is not None:
            if value < 1:
                parser.error(f"{setting} must be positive")
            config[setting] = value

    if not args.smoke:
        if not os.environ.get("SLURM_STEP_ID", "").isdigit():
            parser.error("formal evaluation must run inside an srun step")
        if not args.optimizer_python:
            parser.error("formal evaluation requires a separate --optimizer-python interpreter")
    initial = config["initial_evaluations"]
    batch = config["suggestion_batch_size"]
    budget = initial + batch if args.smoke else config["evaluation_budget"]
    if config["evaluation_budget"] != 300:
        parser.error("formal benchmark budget must be 300 per task")
    fields = dict(suite=config["suite"], seed=args.seed, budget_per_task=budget,
                  initial_evaluations=initial, suggestion_batch_size=batch)
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    data = args.data_dir.resolve()
    corpus = data / "guacamol_v1_train.smiles"
    started = time.monotonic()

    try:
        initial_smiles = json.loads((data / "initial_smiles.json").read_text(encoding="utf-8"))["smiles"]
        if not corpus.is_file() or not isinstance(initial_smiles, list) or len(initial_smiles) != initial:
            raise ValueError("prepare the GuacaMol corpus and ten initial molecules before evaluation")
        with tempfile.TemporaryDirectory(prefix="spiral-") as directory:
            source = Path(directory) / "optimize.py"
            copy_optimizer(args.optimizer, source)
            # Do not resolve a venv interpreter symlink to its base installation.
            python = (args.optimizer_python or Path(sys.executable)).absolute()
            if not args.smoke:
                check_interpreter(python)
            initial_smiles = [canonicalize(smiles) for smiles in initial_smiles]
            if None in initial_smiles or len(set(initial_smiles)) != initial:
                raise ValueError("initial molecules must be valid and unique")
            optimizer = Optimizer(source, python)
            prepared = Path(directory) / "prepared"
            optimizer.prepare(corpus, prepared, args.seed, args.device,
                              config["prepare_timeout_seconds"], output / "candidate_prepare.log")
            inputs = dict(seed=args.seed, budget=budget, initial_smiles=initial_smiles,
                          optimizer=optimizer, artifact_dir=prepared, corpus=corpus, output_dir=output,
                          backend="fake" if args.smoke else "poli", config=config)
            results = run_tasks(inputs, args.device)
        result = CandidateEvaluationResult.from_objectives(
            **fields, standard=not args.smoke, objectives=results, wall_seconds=time.monotonic() - started)
    except (OptimizerError, OSError, ValueError, KeyError, ImportError) as exc:
        candidate_error = isinstance(exc, OptimizerError)
        result = CandidateEvaluationResult.preflight_failure(
            **fields, status="buggy" if candidate_error else "retryable",
            error_kind="candidate" if candidate_error else "infrastructure",
            error=str(exc), wall_seconds=time.monotonic() - started)
    write_json(output / "summary.json", result.to_dict())
    print(f"status: {result.status}\noracle_calls: {result.total_oracle_evaluations}\nval_score: {result.val_score}")
    return 0 if result.status == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
