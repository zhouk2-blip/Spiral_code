#!/usr/bin/env python3
"""Resolve a node's declared dependencies, publish wheels, and sync it offline."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.candidate import wheelhouse
from src.protocol.policy_core import read_json, write_json



def _uv_env() -> dict[str, str]:
    """Copy packages out of uv's shared cache: a Candidate editing its own
    site-packages must never edit files other environments share."""
    return {**os.environ, "UV_LINK_MODE": "copy"}

def build_target(repo: Path, worktree: Path, run_tag: str, *, mutable: bool = True):
    repo, worktree = repo.resolve(), worktree.resolve()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", run_tag) or ".." in run_tag:
        raise ValueError("unsafe campaign run tag")
    relative = worktree.relative_to(repo)
    if len(relative.parts) != 2 or relative.parts[0] != ".worktrees" or not re.fullmatch(r"slot-\d+", relative.parts[1]):
        raise ValueError("WORKTREE must be one .worktrees/slot-N")
    reservation = read_json(repo / ".slots" / (relative.parts[1] + ".ticket.json"))
    campaign = (read_json(repo / "runs" / run_tag / "policy/settings.json")
                or read_json(repo / "runs" / run_tag / "campaign.json"))
    if not reservation or not campaign:
        raise ValueError("campaign or reserved ticket is missing")
    ticket = reservation.get("ticket", reservation)
    if reservation.get("run_tag", run_tag) != run_tag:
        raise ValueError("reserved ticket belongs to a different campaign")
    staging = worktree / "runs/staging"
    if mutable and (ticket.get("kind") in {"replication", "baseline"} or
                    (staging / "candidate-seal.json").exists() or
                    any(staging.glob("seed-*/summary.json")) or any(staging.glob("seed-*/execution.json"))):
        raise ValueError("the evaluated node is frozen; change dependencies or assets in a new Child")
    return worktree, staging, reservation, campaign


def declared_requirements(path: Path) -> list[str]:
    return [wheelhouse.validate_requirement(line.strip()) for line in path.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def initial_requirements(base: Path, lock: Path, *, legacy: bool = False) -> list[str]:
    """Base versions are initial choices, not constraints on future Children."""
    if legacy:
        return [wheelhouse.normalized_name(line.split("==", 1)[0]) for line in lock.read_text().splitlines()
                if line.strip() and not line.startswith("#")]
    from packaging.requirements import Requirement
    return [str(Requirement(value).name) for value in declared_requirements(base)]


def update_requirements(values: list[str], addition: str | None, removal: str | None) -> list[str]:
    from packaging.requirements import Requirement
    keyed = {wheelhouse.normalized_name(Requirement(value).name): value for value in values}
    if addition:
        value = wheelhouse.validate_requirement(addition)
        keyed[wheelhouse.normalized_name(Requirement(value).name)] = value
    if removal:
        name = wheelhouse.normalized_name(removal)
        if name not in keyed:
            raise ValueError("dependency is not declared: " + removal)
        del keyed[name]
    return [keyed[key] for key in sorted(keyed)]


def normalize_lock(path: Path) -> None:
    from packaging.requirements import Requirement
    values = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        value = Requirement(line.strip())
        if value.url or value.marker:
            raise ValueError("node lock must resolve direct URLs and environment markers before installation")
        spec = str(value.specifier)
        if not re.fullmatch(r"==[^\s,*]+", spec):
            raise ValueError("node dependencies must be exactly frozen")
        values.append(wheelhouse.normalized_name(value.name) + spec)
    path.write_text("\n".join(sorted(values)) + "\n")


def record_ready(worktree: Path) -> None:
    """Capture the declaration installed by setup or a successful sync."""
    from src.evaluator.candidate_bundle import file_digest
    declaration = worktree / 'requirements.in'
    if declaration.is_file():
        staging = worktree / 'runs/staging'
        write_json(staging / 'environment-build.json', {'status': 'ready',
                   'declaration_sha256': file_digest(declaration),
                   'lock_sha256': file_digest(staging / 'requirements.lock')})


def sync_node(repo: Path, worktree: Path, run_tag: str, *, addition: str | None = None,
              removal: str | None = None, offline: bool = False) -> None:
    worktree, staging, _, campaign = build_target(repo, worktree, run_tag)
    marker = read_json(repo / ".slots" / f"{worktree.name}.env") or {}
    if marker.get("status") == "installing":
        raise ValueError("the node environment is still installing; change dependencies once "
                         f".slots/{worktree.name}.env reads ready")
    uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
    if not Path(uv).is_file():
        raise ValueError("uv is required")
    candidate_python = staging / ".venv/bin/python"
    if not candidate_python.exists():
        raise ValueError("current node venv is missing")
    declaration, lock = worktree / "requirements.in", staging / "requirements.lock"
    values = (declared_requirements(declaration) if declaration.is_file()
              else initial_requirements(repo / "requirements-candidate.txt", lock, legacy=True))
    values = update_requirements(values, addition, removal)
    declaration.write_text("\n".join(values) + "\n")
    state = staging / "environment-build.json"
    write_json(state, {"status": "building"})
    base_house, node_house = repo / "runs" / run_tag / "wheelhouse", staging / "wheelhouse"
    wheelhouse.verify_wheelhouse(base_house)
    houses = [base_house]
    if (node_house / "manifest.json").is_file():
        wheelhouse.verify_wheelhouse(node_house)
        houses.append(node_house)
    torch_index = (campaign.get("torch_index_url") or os.environ.get("TORCH_INDEX_URL")
                   or "https://download.pytorch.org/whl/cu121")
    index = ["--index-url", "https://pypi.org/simple", "--extra-index-url", torch_index]
    with tempfile.TemporaryDirectory(prefix="node-resolve-", dir=staging) as temporary:
        temporary = Path(temporary)
        resolved = temporary / "requirements.lock"
        if lock.is_file():
            shutil.copyfile(lock, resolved)
        command = [uv, "pip", "compile", str(declaration), "--python", str(candidate_python),
                   "--only-binary", ":all:", "--no-header", "--no-annotate", "--output-file", str(resolved)]
        if offline:
            command += ["--offline", "--no-index"]
        else:
            command += index
        for house in houses:
            command += ["--find-links", str(house / "index")]
        subprocess.run(command, check=True, env=_uv_env())
        normalize_lock(resolved)
        if not offline and resolved.read_text().strip():
            downloads = temporary / "wheels"
            downloads.mkdir()
            subprocess.run([sys.executable, "-m", "pip", "--isolated", "download", "--quiet",
                            "--only-binary=:all:", *index, "--dest", str(downloads), "-r", str(resolved)], check=True)
            wheelhouse.ingest_wheels(downloads, node_house)
            if node_house not in houses:
                houses.append(node_house)
        wheelhouse.verify_lock(resolved, houses)
        command = [uv, "pip", "sync", "--python", str(candidate_python), "--no-index", "--compile-bytecode"]
        for house in houses:
            command += ["--find-links", str(house / "index")]
        subprocess.run([*command, str(resolved)], check=True, env=_uv_env())
        subprocess.run([uv, "pip", "check", "--python", str(candidate_python)], check=True, env=_uv_env())
        shutil.copyfile(resolved, lock)
    record_ready(worktree)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("run_tag")
    parser.add_argument("requirement", nargs="?")
    parser.add_argument("--remove")
    parser.add_argument("--sync", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if bool(args.requirement) + bool(args.remove) + bool(args.sync) != 1:
        parser.error("supply one requirement, --remove PACKAGE, or --sync")
    sync_node(REPO, args.worktree, args.run_tag, addition=args.requirement, removal=args.remove, offline=args.offline)
    print("candidate_dependency ok: node dependencies resolved, verified and synchronized")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit("candidate_dependency: " + str(exc))
