#!/usr/bin/env python3
"""Fetch pinned public model assets before a Research-in-Depth evaluation."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.evaluator import candidate_bundle as bundle
from src.candidate.candidate_environment import build_target
from src.protocol.policy_core import write_json


def fetch(asset: dict, cache: Path, *, max_bytes: int = 20 * 1024**3) -> Path:
    """Publish only a complete blob whose caller-supplied SHA-256 matches."""
    if max_bytes < 1:
        raise ValueError("model download size limit must be positive")
    target = bundle.asset_path(cache, asset)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.parent.resolve().is_relative_to(cache.resolve()):
        raise ValueError("model asset cache path leaves its cache")
    if target.exists() or target.is_symlink():
        if target.is_symlink() or not target.is_file() or bundle.file_digest(target) != asset["sha256"]:
            raise ValueError("cached model asset is corrupt")
        size = target.stat().st_size
        if not size or size > max_bytes or (asset["size"] and size != asset["size"]):
            raise ValueError("cached model asset size is invalid")
        asset["size"] = size
        target.chmod(0o444)
        return target
    descriptor, temporary = tempfile.mkstemp(prefix=".download-", dir=target.parent)
    try:
        size = 0
        request = urllib.request.Request(asset["source"], headers={"User-Agent": "SPIRAL-model-assets/1"})
        with os.fdopen(descriptor, "wb") as output, urllib.request.urlopen(request, timeout=60) as response:
            if not response.geturl().startswith("https://"):
                raise ValueError("model download redirected outside HTTPS")
            while block := response.read(1024 * 1024):
                size += len(block)
                if size > max_bytes:
                    raise ValueError("model asset exceeds the download size limit")
                output.write(block)
            output.flush()
            os.fsync(output.fileno())
        if bundle.file_digest(Path(temporary)) != asset["sha256"]:
            raise ValueError("downloaded model asset does not match the pinned SHA-256")
        if not size:
            raise ValueError("model asset is empty")
        if asset["size"] and asset["size"] != size:
            raise ValueError("downloaded model asset size changed")
        asset["size"] = size
        Path(temporary).chmod(0o444)
        os.replace(temporary, target)
        return target
    finally:
        Path(temporary).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("add", "remove", "hydrate", "verify"))
    parser.add_argument("worktree", type=Path)
    parser.add_argument("run_tag")
    parser.add_argument("--name")
    parser.add_argument("--filename")
    parser.add_argument("--source")
    parser.add_argument("--sha256")
    parser.add_argument("--revision")
    parser.add_argument("--license")
    parser.add_argument("--training-data")
    parser.add_argument("--purpose")
    parser.add_argument("--no-benchmark-labels", action="store_true",
                        help="Declare that reviewed training-data provenance contains no benchmark labels or answers.")
    parser.add_argument("--max-bytes", type=int, default=20 * 1024**3)
    args = parser.parse_args()
    worktree, _, reservation, _ = build_target(REPO, args.worktree, args.run_tag,
                                              mutable=args.action in {"add", "remove"})
    stage = (reservation.get("stage_profile") or {}).get("stage") or reservation.get("ticket", {}).get("stage")
    # Research in Depth introduces a model. Finetune refines what its node already
    # carries: it may use or drop an inherited model, never register a new one.
    inherited = {"finetune": {"hydrate", "verify", "remove"}, "confirmation": {"hydrate", "verify"}}
    if stage != "research_in_depth" and args.action not in inherited.get(stage, set()):
        parser.error("external model assets are introduced only in Research in Depth; "
                     "Finetune and confirmation use the ones their node inherited")
    cache = REPO / ".candidate-assets"
    assets = bundle.read_assets(worktree / "optimize.py")
    if args.action == "add":
        keys = ("name", "filename", "source", "sha256", "revision", "license", "training_data", "purpose")
        if any(not getattr(args, key) for key in keys):
            parser.error("add requires name, filename, source, sha256, revision, license, training-data and purpose")
        if not args.no_benchmark_labels:
            parser.error("add requires --no-benchmark-labels after reviewing model provenance")
        asset = {key: getattr(args, key) for key in keys}
        asset.update(size=1, benchmark_labels=False)
        # Validate provenance before accessing a source; size is finalized below.
        with tempfile.TemporaryDirectory(prefix="asset-validate-") as temporary:
            write_json(Path(temporary) / "assets.json", {"schema_version": 1, "assets": [asset]})
            bundle.read_assets(Path(temporary) / "optimize.py")
        asset["size"] = 0
        fetch(asset, cache, max_bytes=args.max_bytes)
        assets = [item for item in assets if item["name"] != asset["name"]] + [asset]
        write_json(worktree / "assets.json", {"schema_version": 1, "assets": sorted(assets, key=lambda item: item["name"])})
    elif args.action == "remove":
        if not args.name or not any(item["name"] == args.name for item in assets):
            parser.error("remove requires an existing asset name")
        write_json(worktree / "assets.json", {"schema_version": 1,
                   "assets": [item for item in assets if item["name"] != args.name]})
    elif args.action == "hydrate":
        for asset in assets:
            fetch(asset, cache, max_bytes=args.max_bytes)
    bundle.verify_assets(worktree / "optimize.py", cache, allowed=True)
    print("candidate_asset ok: " + args.action)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit("candidate_asset: " + str(exc))
