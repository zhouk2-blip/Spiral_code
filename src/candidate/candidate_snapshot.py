#!/usr/bin/env python3
"""Seal the complete algorithm before its first formal Evaluation Replica."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.evaluator import candidate_bundle as bundle
from src.protocol.policy_core import read_json, write_json


def seal(worktree: Path, stage: str, cache: Path) -> dict:
    source = worktree / "optimize.py"
    staging = worktree / "runs/staging"
    lock = staging / "requirements.lock"
    state = read_json(staging / "environment-build.json")
    if state and (state.get("status") != "ready" or state.get("lock_sha256") != bundle.file_digest(lock)
                  or state.get("declaration_sha256") != bundle.file_digest(worktree / "requirements.in")):
        raise ValueError("node environment declaration changed or its build is incomplete; sync dependencies first")
    bundle.verify_assets(source, cache, allowed=stage in {"research_in_depth", "finetune", "confirmation"})
    current = {"schema_version": 1, "code_hash": bundle.code_hash(source, lock.read_bytes()),
               "candidate_bundle": bundle.manifest(source), "lock_sha256": bundle.file_digest(lock)}
    path = staging / "candidate-seal.json"
    previous = read_json(path)
    if previous is not None and previous != current:
        raise ValueError("Candidate changed between replicas; register a new Child instead")
    if previous is None:
        write_json(path, current)
    return current


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("stage", choices=("discovery", "research_in_depth", "finetune", "confirmation"))
    parser.add_argument("asset_cache", type=Path)
    args = parser.parse_args()
    try:
        seal(args.worktree.resolve(), args.stage, args.asset_cache.resolve())
    except (ValueError, OSError) as exc:
        raise SystemExit("candidate_snapshot: " + str(exc))
