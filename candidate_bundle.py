"""Identity, snapshots and model assets for one complete Candidate program.

The runtime remains offline. Model blobs are fetched by the trusted build tool;
the Candidate owns the manifest, source and dependency declarations, never the
shared blob store. Legacy single-file Candidates retain their existing hash.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
from pathlib import Path
from urllib.parse import urlparse


ROOT_FILES = ("optimize.py", "assets.json", "requirements.in")
IGNORED_DIRS = {"__pycache__", ".git", ".venv"}
MODEL_SUFFIXES = {".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".pkl", ".pickle", ".bin"}


class CandidateBundleError(ValueError):
    """The Candidate bundle or its registered assets cannot be verified."""


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def effective_source(source: bytes) -> bytes:
    return b"\n".join(line.strip() for line in source.splitlines()
                      if line.strip() and not line.strip().startswith(b"#"))


def algorithm_hash(source: bytes, lock: bytes = b"", extensions: bytes = b"") -> str:
    digest = hashlib.sha256(effective_source(source) + b"\x00" + lock.strip())
    if extensions:
        digest.update(b"\x00candidate-bundle-v1\x00" + extensions)
    return digest.hexdigest()


def candidate_files(entrypoint: Path) -> list[Path]:
    """List owned files, rejecting links and files outside the Candidate package."""
    root = entrypoint.absolute().parent
    paths = [entrypoint.absolute()] + [root / name for name in ROOT_FILES[1:]
                                      if (root / name).exists() or (root / name).is_symlink()]
    external = root / "external"
    if external.is_symlink():
        raise CandidateBundleError("external/ must be a regular Candidate directory")
    if external.exists():
        if not external.is_dir():
            raise CandidateBundleError("external/ must be a directory")
        for path in sorted(external.rglob("*")):
            relative = path.relative_to(external)
            if (any(part in IGNORED_DIRS for part in relative.parts)
                    or path.suffix in {'.pyc', '.pyo'} or path.name == '.DS_Store'):
                continue
            metadata = path.lstat()
            if stat.S_ISDIR(metadata.st_mode):
                continue
            paths.append(path)
    for path in paths:
        if not stat.S_ISREG(path.lstat().st_mode) or path.is_symlink():
            raise CandidateBundleError("Candidate files must be regular files: " + str(path))
        if path != entrypoint.absolute() and path.suffix.lower() in MODEL_SUFFIXES:
            raise CandidateBundleError("register model weights in assets.json using candidate_asset.py: " + str(path))
    return sorted(paths)


def manifest(entrypoint: Path) -> dict:
    root = entrypoint.absolute().parent
    return {"schema_version": 1, "files": [
        {"path": path.relative_to(root).as_posix(), "sha256": file_digest(path), "size": path.stat().st_size}
        for path in candidate_files(entrypoint) if path != entrypoint.absolute()
    ]}


def extension_identity(entrypoint: Path) -> bytes:
    record = manifest(entrypoint)
    return canonical_bytes(record) if record["files"] else b""


def code_hash(entrypoint: Path, lock: bytes = b"") -> str:
    return algorithm_hash(entrypoint.read_bytes(), lock, extension_identity(entrypoint))


def source_complexity(entrypoint: Path) -> int:
    return sum(len(effective_source(path.read_bytes()).splitlines())
               for path in candidate_files(entrypoint) if path.suffix == ".py")


def snapshot(entrypoint: Path, destination: Path) -> None:
    """Copy exactly the owned package; environments and model blobs are rebuilt."""
    root = entrypoint.absolute().parent
    files = candidate_files(entrypoint)
    for name in ("external", "assets.json", "requirements.in"):
        target = destination / name
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
    for path in files:
        target = destination / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def read_assets(entrypoint: Path) -> list[dict]:
    path = entrypoint.absolute().parent / "assets.json"
    if path.is_symlink():
        raise CandidateBundleError("assets.json must be a regular file")
    if not path.exists():
        return []
    if not path.is_file():
        raise CandidateBundleError("assets.json must be a regular file")
    try:
        payload = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise CandidateBundleError("invalid assets.json") from exc
    if not isinstance(payload, dict) or set(payload) != {"schema_version", "assets"} or payload["schema_version"] != 1:
        raise CandidateBundleError("assets.json requires schema_version=1 and assets")
    if not isinstance(payload["assets"], list):
        raise CandidateBundleError("assets must be a list")
    names = set()
    required = {"name", "filename", "sha256", "size", "source", "revision", "license", "training_data", "purpose", "benchmark_labels"}
    for asset in payload["assets"]:
        if not isinstance(asset, dict) or set(asset) != required:
            raise CandidateBundleError("each model asset requires complete provenance and a content hash")
        for key in ("name", "filename"):
            if not isinstance(asset[key], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", asset[key]) or ".." in asset[key]:
                raise CandidateBundleError("unsafe model asset " + key)
        if asset["name"] in names:
            raise CandidateBundleError("duplicate model asset name")
        names.add(asset["name"])
        if not isinstance(asset["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", asset["sha256"]):
            raise CandidateBundleError("invalid model asset SHA-256")
        if isinstance(asset["size"], bool) or not isinstance(asset["size"], int) or asset["size"] < 1:
            raise CandidateBundleError("invalid model asset size")
        if not isinstance(asset["source"], str):
            raise CandidateBundleError("model asset source must be an HTTPS URL")
        try:
            url = urlparse(asset["source"])
            hostname = url.hostname
        except ValueError as exc:
            raise CandidateBundleError("invalid model asset source URL") from exc
        if url.scheme != "https" or not hostname or url.username or url.password:
            raise CandidateBundleError("model assets require a public HTTPS source")
        for key in ("revision", "license", "training_data", "purpose"):
            if not isinstance(asset[key], str) or not asset[key].strip():
                raise CandidateBundleError("model asset provenance is missing " + key)
        if asset["revision"].strip().lower() in {"main", "master", "latest", "head"}:
            raise CandidateBundleError("model asset revision must name a fixed release or commit")
        if asset["training_data"].strip().lower() in {"unknown", "unspecified", "n/a"}:
            raise CandidateBundleError("model training-data provenance is unresolved")
        if asset["benchmark_labels"] is not False:
            raise CandidateBundleError("external assets must not contain benchmark labels or answers")
    return payload["assets"]


def asset_path(cache: Path, asset: dict) -> Path:
    return cache / "objects" / asset["sha256"] / asset["filename"]


def verify_assets(entrypoint: Path, cache: Path | None, *, allowed: bool) -> dict[str, str]:
    assets = read_assets(entrypoint)
    if assets and not allowed:
        raise CandidateBundleError("external model assets are allowed only in Research in Depth")
    if assets and cache is None:
        raise CandidateBundleError("external model asset cache is missing")
    resolved = {}
    for asset in assets:
        path = asset_path(cache, asset)
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(cache.resolve()):
            raise CandidateBundleError("model asset is missing: " + asset["name"])
        if path.stat().st_size != asset["size"] or file_digest(path) != asset["sha256"]:
            raise CandidateBundleError("model asset content hash mismatch: " + asset["name"])
        if path.stat().st_mode & 0o222:
            raise CandidateBundleError("model assets must be mounted read-only: " + asset["name"])
        resolved[asset["name"]] = str(path.resolve())
    return resolved
