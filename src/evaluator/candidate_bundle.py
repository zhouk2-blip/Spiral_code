"""Identity, snapshots and model assets for one complete Candidate program.

The runtime remains offline. Model blobs are fetched by the trusted build tool;
the Candidate owns the manifest, source and dependency declarations, never the
shared blob store. Legacy single-file Candidates retain their existing hash.

An optional ``preparation_inputs.json`` asks for a controlled preparation and
names, by fixed Prepared Artifact identity and content, the upstream
checkpoints that preparation starts from. Like every owned file it is part of
the Candidate's identity; it carries references, never weights or paths.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import time
from pathlib import Path
from urllib.parse import urlparse


PREPARATION_INPUTS = "preparation_inputs.json"
ROOT_FILES = ("optimize.py", "assets.json", "requirements.in", PREPARATION_INPUTS)
IGNORED_DIRS = {"__pycache__", ".git", ".venv"}
MODEL_SUFFIXES = {".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".pkl", ".pickle", ".bin"}


class CandidateBundleError(ValueError):
    """The Candidate bundle or its registered assets cannot be verified."""


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_HEX64 = re.compile(r"[a-f0-9]{64}")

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
    for name in ("external", *ROOT_FILES[1:]):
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
            if not isinstance(asset[key], str) or not _SAFE_NAME.fullmatch(asset[key]) or ".." in asset[key]:
                raise CandidateBundleError("unsafe model asset " + key)
        if asset["name"] in names:
            raise CandidateBundleError("duplicate model asset name")
        names.add(asset["name"])
        if not isinstance(asset["sha256"], str) or not _HEX64.fullmatch(asset["sha256"]):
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


_INPUT_KEYS = {"name", "source_node_id", "artifact_id", "content_sha256", "files", "purpose"}
#: Formats whose content trusted code can check before a Child loads it.
INHERITABLE_SUFFIXES = {".safetensors", ".json", ".txt"}


def _safe_relative(path: object) -> bool:
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path:
        return False
    parts = path.split("/")
    return all(part not in {"", ".", ".."} and _SAFE_NAME.fullmatch(part) for part in parts)


def read_preparation_inputs(entrypoint: Path) -> dict | None:
    """The Candidate's preparation declaration, or None when it requests none.

    Each upstream input names a logical ``name``, its ``source_node_id``, the
    fixed Prepared Artifact ``artifact_id`` and ``content_sha256``, the
    ``files`` it uses (safe relative path and SHA-256) and the ``purpose`` it
    serves in preparation, and optionally ``load``: ``{"mode": "full"}`` (the
    default) or ``{"mode": "partial", "reason": ...}``. There is no moving
    reference such as latest, no machine path, and no self-declared eligibility:
    whether an upstream artifact may be inherited comes only from its trusted
    preparation record.
    """
    path = entrypoint.absolute().parent / PREPARATION_INPUTS
    if path.is_symlink():
        raise CandidateBundleError(PREPARATION_INPUTS + " must be a regular file")
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise CandidateBundleError("invalid " + PREPARATION_INPUTS) from exc
    if not isinstance(payload, dict) or set(payload) != {"schema_version", "inputs"} or payload["schema_version"] != 1:
        raise CandidateBundleError(PREPARATION_INPUTS + " requires schema_version=1 and inputs")
    if not isinstance(payload["inputs"], list):
        raise CandidateBundleError("preparation inputs must be a list")
    names = set()
    for item in payload["inputs"]:
        if not isinstance(item, dict) or not _INPUT_KEYS <= set(item) <= _INPUT_KEYS | {"load"}:
            raise CandidateBundleError("each preparation input names exactly " + ", ".join(sorted(_INPUT_KEYS))
                                       + " and optionally load")
        load = item.get("load", {"mode": "full"})
        if (not isinstance(load, dict) or load.get("mode") not in {"full", "partial"}
                or set(load) - {"mode", "reason"} or (load["mode"] == "partial" and not str(load.get("reason") or "").strip())):
            raise CandidateBundleError("preparation input load is {mode: full} or {mode: partial, reason}")
        if not isinstance(item["name"], str) or not _SAFE_NAME.fullmatch(item["name"]) or item["name"] in names:
            raise CandidateBundleError("preparation input names must be safe and unique")
        names.add(item["name"])
        if not isinstance(item["source_node_id"], str) or not re.fullmatch(r"n-[0-9a-f]{12}", item["source_node_id"]):
            raise CandidateBundleError("preparation input source_node_id must name an Algorithm Node")
        for key in ("artifact_id", "content_sha256"):
            if not isinstance(item[key], str) or not _HEX64.fullmatch(item[key]):
                raise CandidateBundleError(f"preparation input {key} must be a fixed SHA-256 identity")
        if not isinstance(item["files"], list) or not item["files"]:
            raise CandidateBundleError("preparation input files must name the files it uses")
        for entry in item["files"]:
            if (not isinstance(entry, dict) or set(entry) != {"path", "sha256"} or not _safe_relative(entry["path"])
                    or not isinstance(entry["sha256"], str) or not _HEX64.fullmatch(entry["sha256"])):
                raise CandidateBundleError("preparation input files need a safe relative path and SHA-256")
            if Path(entry["path"]).suffix.lower() not in INHERITABLE_SUFFIXES:
                raise CandidateBundleError("an inherited file must be safetensors, JSON or text, which can be "
                                           "checked before loading: " + entry["path"])
        if not isinstance(item["purpose"], str) or not item["purpose"].strip():
            raise CandidateBundleError("preparation input purpose is required")
    return payload


def asset_path(cache: Path, asset: dict) -> Path:
    return cache / "objects" / asset["sha256"] / asset["filename"]


#: Assets this process already hashed in full, by path: their digest and the inode
#: fingerprint they had then. Any write, replacement or mode change alters
#: ctime, the inode or the mode, none of which an unprivileged process can restore.
#: Like git's racily-clean rule, a file is trusted by fingerprint only if it was
#: unchanged across the hash and last changed well before it.
_VERIFIED_ASSETS: dict[str, tuple[str, tuple[int, ...]]] = {}


def _asset_fingerprint(path: Path) -> tuple[int, ...]:
    status = path.stat()
    return (status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns,
            status.st_ctime_ns, status.st_mode)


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
        # One evaluation checks its assets before preparation and every session;
        # hash each in full once, then confirm its inode has not changed since.
        fingerprint = _asset_fingerprint(path)
        if _VERIFIED_ASSETS.get(str(path)) != (asset["sha256"], fingerprint):
            hashed_at = time.time_ns()
            if fingerprint[2] != asset["size"] or file_digest(path) != asset["sha256"]:
                raise CandidateBundleError("model asset content hash mismatch: " + asset["name"])
            if _asset_fingerprint(path) == fingerprint and fingerprint[4] < hashed_at - 1_000_000_000:
                _VERIFIED_ASSETS[str(path)] = (asset["sha256"], fingerprint)
        if path.stat().st_mode & 0o222:
            raise CandidateBundleError("model assets must be mounted read-only: " + asset["name"])
        resolved[asset["name"]] = str(path.resolve())
    return resolved
