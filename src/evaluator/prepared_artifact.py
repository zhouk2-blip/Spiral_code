"""Publish immutable, unlabeled Candidate preparation outputs.

The public interface is intentionally narrow: callers describe the preparation
identity and provide one producer that writes a private staging directory.  The
store hides cache identity, concurrent publication, integrity manifests, and
the atomic transition to a read-only Prepared Artifact.

A controlled preparation runs in a sandbox; its producer returns the trusted
record of what the sandbox could read, and the store keeps that record in the
artifact's manifest. Only such an artifact may ever be inherited as an upstream
checkpoint, and ``resolve_inputs`` is the one place that decides it.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import stat
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Mapping, Sequence

from src.evaluator import candidate_bundle


PREPARED_ARTIFACT_SCHEMA_VERSION = 1
PREPARATION_CONTRACT_VERSION = 1
MANIFEST_NAME = "prepared-artifact.json"
#: The identity mark of a preparation that ran in the controlled sandbox.
CONTROLLED_PREPARATION = "controlled-v1"
#: What a controlled preparation may read besides the system.
CONTROLLED_INPUT_KINDS = frozenset({"interpreter", "candidate_bundle", "model_asset", "corpus", "upstream_checkpoint"})


class PreparedArtifactError(RuntimeError):
    """A Prepared Artifact could not be safely published or reused."""


class PreparedArtifactIntegrityError(PreparedArtifactError):
    """A published artifact does not match its immutable manifest."""


class PreparedArtifactPolicyViolation(PreparedArtifactError):
    """Candidate preparation emitted content forbidden by the artifact contract."""


@dataclass(frozen=True)
class PreparedArtifactSpec:
    """Public inputs that determine one Prepared Artifact identity."""

    candidate_source: Path
    data_manifest: Path
    dependency_lock: Path | None
    package_manifests: Sequence[Path]
    device: str
    runtime_identity: Mapping[str, object] | None = None
    seed: int = 0
    controlled: bool = False


@dataclass(frozen=True)
class PreparedArtifact:
    """A verified, immutable artifact safe to mount into Objective Sessions."""

    path: Path
    artifact_id: str
    content_sha256: str
    file_count: int
    byte_count: int
    preparation: Mapping[str, object] | None = None
    controlled: bool = False

    def audit_record(self) -> dict[str, object]:
        record: dict[str, object] = {
            "schema_version": PREPARED_ARTIFACT_SCHEMA_VERSION,
            "artifact_id": self.artifact_id,
            "content_sha256": self.content_sha256,
            "file_count": self.file_count,
            "byte_count": self.byte_count,
        }
        if self.preparation is not None:
            inheritable, reason = inheritance_status(self)
            record["preparation"] = {"record_sha256": _canonical_sha256(self.preparation),
                                     "inheritable": inheritable, "reason": reason}
        return record


class PreparedArtifactStore:
    """Materialize Prepared Artifacts behind one atomic publication interface."""

    def __init__(
        self,
        cache_root: Path,
        *,
        lock_timeout_seconds: float = 3600.0,
        lease_seconds: float = 120.0,
        poll_interval_seconds: float = 0.1,
    ) -> None:
        if lock_timeout_seconds <= 0:
            raise ValueError("lock_timeout_seconds must be positive")
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        if poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        self._cache_root = cache_root.resolve()
        self._lock_timeout_seconds = lock_timeout_seconds
        self._lease_seconds = lease_seconds
        self._poll_interval_seconds = poll_interval_seconds

    def materialize(
        self,
        spec: PreparedArtifactSpec,
        producer: Callable[[Path], None],
    ) -> PreparedArtifact:
        """Return one verified artifact, publishing it exactly once when absent."""
        identity = _identity_record(spec)
        artifact_id = _canonical_sha256(identity)
        final_path = self._cache_root / artifact_id
        self._cache_root.mkdir(parents=True, exist_ok=True)
        (self._cache_root / ".locks").mkdir(exist_ok=True)
        (self._cache_root / ".staging").mkdir(exist_ok=True)
        (self._cache_root / ".quarantine").mkdir(exist_ok=True)

        with self._publication_lock(artifact_id) as lease:
            if final_path.exists():
                try:
                    return _load_published(final_path, artifact_id, identity)
                except PreparedArtifactIntegrityError:
                    self._quarantine_invalid(final_path, artifact_id)

            self._discard_abandoned_staging(artifact_id)
            staging = self._cache_root / ".staging" / f"{artifact_id}.{uuid.uuid4().hex}"
            staging.mkdir(mode=0o700)
            try:
                preparation = producer(staging)
                if spec.controlled and not isinstance(preparation, Mapping):
                    raise PreparedArtifactError("a controlled preparation must return its sandbox record")
                if (staging / MANIFEST_NAME).exists():
                    raise PreparedArtifactPolicyViolation(
                        f"Candidate preparation may not create reserved {MANIFEST_NAME}"
                    )
                try:
                    files = _content_files(staging)
                except OSError as exc:
                    raise PreparedArtifactPolicyViolation(
                        "Candidate preparation output is not fully readable"
                    ) from exc
                content_sha256 = _canonical_sha256(files)
                manifest = {
                    "schema_version": PREPARED_ARTIFACT_SCHEMA_VERSION,
                    "artifact_id": artifact_id,
                    "identity": identity,
                    "content_sha256": content_sha256,
                    "files": files,
                }
                if spec.controlled:
                    manifest["preparation"] = dict(preparation)
                _write_json(staging / MANIFEST_NAME, manifest)
                lease.require_owned()
                # macOS refuses to rename a mode-0555 source directory.  Its
                # contents are immutable before publication; the root becomes
                # read-only immediately after the atomic rename while the
                # per-artifact publication lock is still held.
                _make_read_only(staging, include_root=False)
                _sync_tree(staging)
                try:
                    os.rename(staging, final_path)
                except OSError:
                    if final_path.exists():
                        return _load_published(final_path, artifact_id, identity)
                    raise
                final_path.chmod(0o555)
                _sync_directory(final_path)
                _sync_directory(self._cache_root)
                return _load_published(final_path, artifact_id, identity)
            finally:
                if staging.exists():
                    _make_writable(staging)
                    shutil.rmtree(staging, ignore_errors=True)

    @contextmanager
    def _publication_lock(self, artifact_id: str) -> Iterator[_PublicationLease]:
        lock_path = self._cache_root / ".locks" / f"{artifact_id}.lock"
        token = uuid.uuid4().hex
        deadline = time.monotonic() + self._lock_timeout_seconds
        while True:
            try:
                lock_path.mkdir(mode=0o700)
            except FileExistsError:
                if self._recover_expired_lock(lock_path):
                    continue
                if time.monotonic() >= deadline:
                    raise PreparedArtifactError(
                        f"timed out waiting to publish Prepared Artifact {artifact_id}"
                    )
                time.sleep(self._poll_interval_seconds)
                continue
            break
        stop_heartbeat = threading.Event()
        owner = {
            "token": token,
            "pid": os.getpid(),
            "hostname": socket.gethostname(),
            "heartbeat_unix": time.time(),
            "lease_seconds": self._lease_seconds,
        }
        _write_json(lock_path / "owner.json", owner)
        heartbeat = threading.Thread(
            target=self._heartbeat,
            args=(lock_path, owner, stop_heartbeat),
            name=f"prepared-artifact-{artifact_id[:12]}",
            daemon=True,
        )
        heartbeat.start()
        try:
            yield _PublicationLease(lock_path, token)
        finally:
            stop_heartbeat.set()
            heartbeat.join(timeout=max(self._poll_interval_seconds * 2.0, 0.1))
            try:
                owner = json.loads(
                    (lock_path / "owner.json").read_text(encoding="utf-8")
                )
            except (FileNotFoundError, json.JSONDecodeError, OSError):
                owner = {}
            if owner.get("token") == token:
                shutil.rmtree(lock_path, ignore_errors=True)

    def _heartbeat(
        self,
        lock_path: Path,
        owner: dict[str, object],
        stop: threading.Event,
    ) -> None:
        interval = max(min(self._lease_seconds / 3.0, 30.0), 0.01)
        while not stop.wait(interval):
            try:
                current = json.loads(
                    (lock_path / "owner.json").read_text(encoding="utf-8")
                )
                if current.get("token") != owner["token"]:
                    return
                refreshed = dict(owner)
                refreshed["heartbeat_unix"] = time.time()
                _write_json(lock_path / "owner.json", refreshed)
            except (FileNotFoundError, json.JSONDecodeError, OSError):
                return

    def _recover_expired_lock(self, lock_path: Path) -> bool:
        try:
            owner = json.loads(
                (lock_path / "owner.json").read_text(encoding="utf-8")
            )
            heartbeat = float(owner["heartbeat_unix"])
            lease_seconds = float(owner["lease_seconds"])
        except (
            FileNotFoundError,
            KeyError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
            OSError,
        ):
            try:
                heartbeat = lock_path.stat().st_mtime
            except FileNotFoundError:
                return True
            lease_seconds = self._lease_seconds
        if time.time() <= heartbeat + lease_seconds:
            return False
        abandoned = lock_path.with_name(
            f".{lock_path.name}.abandoned.{uuid.uuid4().hex}"
        )
        try:
            os.rename(lock_path, abandoned)
        except (FileNotFoundError, FileExistsError, OSError):
            return False
        _make_writable(abandoned)
        shutil.rmtree(abandoned, ignore_errors=True)
        return True

    def _discard_abandoned_staging(self, artifact_id: str) -> None:
        staging_root = self._cache_root / ".staging"
        for path in staging_root.glob(f"{artifact_id}.*"):
            abandoned = staging_root / f".abandoned.{uuid.uuid4().hex}"
            try:
                os.rename(path, abandoned)
            except (FileNotFoundError, OSError):
                continue
            _make_writable(abandoned)
            shutil.rmtree(abandoned, ignore_errors=True)

    def _quarantine_invalid(self, path: Path, artifact_id: str) -> None:
        quarantine = (
            self._cache_root
            / ".quarantine"
            / f"{artifact_id}.{int(time.time())}.{uuid.uuid4().hex}"
        )
        _make_writable(path)
        try:
            os.rename(path, quarantine)
        except OSError as exc:
            raise PreparedArtifactIntegrityError(
                f"could not quarantine corrupt Prepared Artifact {artifact_id}"
            ) from exc


@dataclass(frozen=True)
class _PublicationLease:
    path: Path
    token: str

    def require_owned(self) -> None:
        try:
            owner = json.loads(
                (self.path / "owner.json").read_text(encoding="utf-8")
            )
        except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
            raise PreparedArtifactError(
                "Prepared Artifact publication lease was lost"
            ) from exc
        if owner.get("token") != self.token:
            raise PreparedArtifactError("Prepared Artifact publication lease was lost")


def _identity_record(spec: PreparedArtifactSpec) -> dict[str, object]:
    if spec.device not in {"cpu", "cuda"}:
        raise ValueError("Prepared Artifact device must be cpu or cuda")
    record = {
        "preparation_contract_version": PREPARATION_CONTRACT_VERSION,
        "candidate_sha256": _required_file_sha256(
            spec.candidate_source, "Candidate source"
        ),
        "data_manifest_sha256": _required_file_sha256(
            spec.data_manifest, "data manifest"
        ),
        "dependency_lock_sha256": (
            _required_file_sha256(spec.dependency_lock, "dependency lock")
            if spec.dependency_lock is not None
            else None
        ),
        "package_manifest_sha256s": sorted(
            _required_file_sha256(path, "package manifest")
            for path in spec.package_manifests
        ),
        "device": spec.device,
        "runtime_identity": dict(spec.runtime_identity or {}),
        "seed": spec.seed,
    }
    if spec.controlled:
        # A controlled artifact never shares a cache identity with an earlier,
        # uncontrolled preparation of the same Candidate.
        record["preparation"] = CONTROLLED_PREPARATION
    try:
        extensions = candidate_bundle.extension_identity(spec.candidate_source)
    except (OSError, candidate_bundle.CandidateBundleError) as exc:
        raise PreparedArtifactError(str(exc)) from exc
    if extensions:
        record["candidate_bundle_sha256"] = hashlib.sha256(extensions).hexdigest()
    return record


def _required_file_sha256(path: Path, label: str) -> str:
    if not path.is_file():
        raise PreparedArtifactError(f"{label} is missing: {path}")
    return _file_sha256(path)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _content_files(root: Path) -> list[dict[str, object]]:
    files: list[dict[str, object]] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        for entry in sorted(os.scandir(directory), key=lambda item: item.name):
            path = Path(entry.path)
            relative = path.relative_to(root).as_posix()
            metadata = path.lstat()
            mode = metadata.st_mode
            if stat.S_ISLNK(mode):
                raise PreparedArtifactPolicyViolation(
                    f"Prepared Artifact may not contain a symbolic link: {relative}"
                )
            if stat.S_ISDIR(mode):
                pending.append(path)
                continue
            if not stat.S_ISREG(mode):
                raise PreparedArtifactPolicyViolation(
                    f"Prepared Artifact may contain only files and directories: {relative}"
                )
            if metadata.st_nlink != 1:
                raise PreparedArtifactPolicyViolation(
                    f"Prepared Artifact files must have exactly one hard link: {relative}"
                )
            files.append(
                {
                    "path": relative,
                    "size": metadata.st_size,
                    "sha256": _file_sha256(path),
                }
            )
    files.sort(key=lambda item: str(item["path"]))
    return files


def _load_published(
    path: Path, artifact_id: str, identity: dict[str, object]
) -> PreparedArtifact:
    if path.is_symlink() or not path.is_dir():
        raise PreparedArtifactIntegrityError(
            f"Prepared Artifact path is not a real directory: {artifact_id}"
        )
    try:
        _require_read_only_tree(path, artifact_id)
    except OSError as exc:
        raise PreparedArtifactIntegrityError(
            f"Prepared Artifact permissions cannot be verified: {artifact_id}"
        ) from exc
    manifest_path = path / MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        raise PreparedArtifactIntegrityError(
            f"Prepared Artifact manifest is missing or invalid: {artifact_id}"
        ) from exc
    if not isinstance(manifest, dict):
        raise PreparedArtifactIntegrityError(
            f"Prepared Artifact manifest is not an object: {artifact_id}"
        )
    if (
        manifest.get("schema_version") != PREPARED_ARTIFACT_SCHEMA_VERSION
        or manifest.get("artifact_id") != artifact_id
        or manifest.get("identity") != identity
    ):
        raise PreparedArtifactIntegrityError(
            f"Prepared Artifact manifest identity mismatch: {artifact_id}"
        )
    try:
        files = _content_files(path)
    except (OSError, PreparedArtifactPolicyViolation) as exc:
        raise PreparedArtifactIntegrityError(
            f"Prepared Artifact files cannot be verified: {artifact_id}"
        ) from exc
    files = [item for item in files if item["path"] != MANIFEST_NAME]
    content_sha256 = _canonical_sha256(files)
    if (
        manifest.get("files") != files
        or manifest.get("content_sha256") != content_sha256
    ):
        raise PreparedArtifactIntegrityError(
            f"Prepared Artifact content mismatch: {artifact_id}"
        )
    return PreparedArtifact(
        path=path.resolve(),
        artifact_id=artifact_id,
        content_sha256=content_sha256,
        file_count=len(files),
        byte_count=sum(int(item["size"]) for item in files),
        preparation=manifest.get("preparation"),
        controlled=identity.get("preparation") == CONTROLLED_PREPARATION,
    )


def load(cache_root: Path, artifact_id: str) -> PreparedArtifact:
    """A published artifact by its fixed identity, verified like any reuse."""
    path = Path(cache_root).resolve() / artifact_id
    try:
        manifest = json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (FileNotFoundError, NotADirectoryError):
        raise PreparedArtifactError(f"Prepared Artifact {artifact_id} is not published") from None
    except (json.JSONDecodeError, OSError) as exc:
        raise PreparedArtifactIntegrityError(f"Prepared Artifact manifest is missing or invalid: {artifact_id}") from exc
    identity = manifest.get("identity") if isinstance(manifest, dict) else None
    if not isinstance(identity, dict) or _canonical_sha256(identity) != artifact_id:
        raise PreparedArtifactIntegrityError(f"Prepared Artifact identity does not match its ID: {artifact_id}")
    return _load_published(path, artifact_id, identity)


def inheritance_status(artifact: PreparedArtifact) -> tuple[bool, str]:
    """Whether an artifact may be inherited, from its trusted preparation record alone.

    A file the Candidate wrote, a claim of being unlabeled, or an older
    artifact without a controlled record never qualifies.
    """
    record = artifact.preparation
    if not artifact.controlled or not isinstance(record, Mapping):
        return False, "no controlled preparation record (an uncontrolled or legacy artifact)"
    if record.get("mechanism") != "bubblewrap" or record.get("network") != "none" or record.get("exit_code") != 0:
        return False, "the preparation record does not show a completed sandboxed run without network"
    if sorted(record.get("writable") or []) != ["artifact", "scratch"]:
        return False, "the preparation could write outside its artifact and scratch"
    kinds = {item.get("kind") for item in record.get("read_only") or [] if isinstance(item, Mapping)}
    if not kinds or kinds - CONTROLLED_INPUT_KINDS:
        return False, "the preparation read inputs outside the allowed kinds"
    eligibility = record.get("eligibility") or {}
    if eligibility.get("inheritable") is not True:
        return False, str(eligibility.get("reason") or "the preparation record does not grant inheritance")
    return True, str(eligibility.get("reason") or "controlled preparation")


def resolve_inputs(declaration: Mapping[str, object] | None, cache_root: Path) -> list[dict[str, object]]:
    """Resolve a Candidate's declared upstream checkpoints, or explain the refusal.

    The one interface setup, preparation, sealing and audit share. Each
    reference must name a published, intact artifact whose content and files
    match exactly, in a format trusted code can check, and whose trusted record
    allows inheritance; so must every ancestor its record names, without a
    cycle. Detailed provenance stays in each artifact's manifest.
    """
    resolved = []
    for item in (declaration or {}).get("inputs") or []:
        label = f"preparation input {item['name']}"
        artifact = _checked_input(item, cache_root, label)
        own, ancestors = _ancestry(artifact, Path(cache_root), label, (artifact.artifact_id,))
        resolved.append({
            "name": item["name"], "source_node_id": item["source_node_id"],
            "artifact_id": artifact.artifact_id, "content_sha256": artifact.content_sha256,
            "record_sha256": _canonical_sha256(artifact.preparation),
            "load": (item.get("load") or {"mode": "full"})["mode"],
            "files": [{"path": entry["path"], "sha256": entry["sha256"], "location": str(artifact.path / entry["path"])}
                      for entry in item["files"]],
            "upstream_preparation_seconds": own + ancestors})
    return resolved


def _checked_input(item, cache_root, label):
    try:
        artifact = load(cache_root, item["artifact_id"])
    except PreparedArtifactError as exc:
        raise PreparedArtifactError(f"{label}: {exc}") from exc
    if artifact.content_sha256 != item["content_sha256"]:
        raise PreparedArtifactError(f"{label}: content differs from the declared content hash")
    files = {entry["path"]: entry["sha256"] for entry in
             json.loads((artifact.path / MANIFEST_NAME).read_text(encoding="utf-8"))["files"]}
    for entry in item["files"]:
        if files.get(entry["path"]) != entry["sha256"]:
            raise PreparedArtifactError(f"{label}: {entry['path']} is not in the artifact with the declared hash")
        try:
            _readable_format(artifact.path / entry["path"])
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            raise PreparedArtifactError(f"{label}: {entry['path']} is corrupt or unreadable: {exc}") from exc
    inheritable, reason = inheritance_status(artifact)
    if not inheritable:
        raise PreparedArtifactError(f"{label}: not inheritable: {reason}")
    return artifact


def _ancestry(artifact, cache_root, label, path):
    """This artifact's preparation time and its verified ancestors' preparation time."""
    total = 0.0
    for parent in (artifact.preparation.get("inputs") or {}).get("upstream") or []:
        identity = parent.get("artifact_id")
        if identity in path:
            raise PreparedArtifactError(f"{label}: the upstream chain has a cycle at {str(identity)[:12]}")
        try:
            upstream = load(cache_root, identity)
        except PreparedArtifactError as exc:
            raise PreparedArtifactError(f"{label}: ancestor {str(identity)[:12]}: {exc}") from exc
        if upstream.content_sha256 != parent.get("content_sha256"):
            raise PreparedArtifactError(f"{label}: ancestor {identity[:12]} no longer has its recorded content")
        inheritable, reason = inheritance_status(upstream)
        if not inheritable:
            raise PreparedArtifactError(f"{label}: ancestor {identity[:12]} is not inheritable: {reason}")
        own, ancestors = _ancestry(upstream, cache_root, label, (*path, identity))
        total += own + ancestors
    record = artifact.preparation
    return float(record.get("finished_unix", 0) or 0) - float(record.get("started_unix", 0) or 0), total


def _readable_format(path: Path) -> None:
    if path.suffix.lower() == ".safetensors":
        safetensors_header(path)
    elif path.suffix.lower() == ".json":
        json.loads(path.read_text(encoding="utf-8"))
    else:
        path.read_text(encoding="utf-8")


def safetensors_header(path: Path) -> dict[str, dict[str, object]]:
    """Parameter names, dtypes and shapes of a safetensors file, checked against its size."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        prefix = stream.read(8)
        if len(prefix) != 8:
            raise ValueError("not a safetensors file")
        length = int.from_bytes(prefix, "little")
        if length < 2 or 8 + length > size:
            raise ValueError("safetensors header length is outside the file")
        header = json.loads(stream.read(length))
    tensors = {key: value for key, value in header.items() if key != "__metadata__"}
    data = size - 8 - length
    for key, value in tensors.items():
        offsets, shape = value.get("data_offsets"), value.get("shape")
        if (not isinstance(value.get("dtype"), str) or not isinstance(shape, list)
                or not all(isinstance(dim, int) and dim >= 0 for dim in shape)
                or not isinstance(offsets, list) or len(offsets) != 2 or not 0 <= offsets[0] <= offsets[1] <= data):
            raise ValueError(f"safetensors entry {key} is malformed")
    return tensors


#: The Candidate's account of how its preparation loaded each upstream file.
LOAD_REPORT = "preparation-load.json"


def check_load(upstream: Sequence[Mapping[str, object]], staging: Path) -> dict[str, object] | None:
    """Hold a Child's published checkpoint to the upstream parameters it says it loaded.

    Every upstream parameter is adopted or discarded; a full load discards none.
    An adopted parameter must appear in the Child's own safetensors with the
    upstream dtype and shape, and an adopted vocabulary or configuration file is
    published unchanged. A mismatch is an incompatible load, never a silent
    re-initialization.
    """
    if not upstream:
        return None
    try:
        report = json.loads((staging / LOAD_REPORT).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PreparedArtifactPolicyViolation(f"the preparation must report how it loaded its upstream checkpoints in {LOAD_REPORT}") from exc
    child = {}
    for path in sorted(staging.rglob("*.safetensors")):
        try:
            child.update(safetensors_header(path))
        except (OSError, ValueError) as exc:
            raise PreparedArtifactPolicyViolation(f"published checkpoint {path.name} is malformed: {exc}") from exc
    summary = {}
    for item in upstream:
        entry = ((report.get("inputs") or {}).get(item["name"]) or {}).get("files") or {}
        counts = {"adopted": 0, "discarded": 0}
        for file in item["files"]:
            claim = entry.get(file["path"])
            label = f"upstream {item['name']}/{file['path']}"
            if not isinstance(claim, dict):
                raise PreparedArtifactPolicyViolation(f"{label} is missing from {LOAD_REPORT}")
            if file["path"].endswith(".safetensors"):
                parameters = safetensors_header(Path(file["location"]))
                adopted, discarded = set(claim.get("adopted") or []), set(claim.get("discarded") or [])
                if adopted & discarded or adopted | discarded != set(parameters):
                    raise PreparedArtifactPolicyViolation(f"{label}: every upstream parameter must be adopted or discarded")
                if item["load"] == "full" and discarded:
                    raise PreparedArtifactPolicyViolation(f"{label}: a full load cannot discard {sorted(discarded)[:5]}")
                if not adopted:
                    raise PreparedArtifactPolicyViolation(f"{label}: adopts no parameter")
                for key in sorted(adopted):
                    expected = (parameters[key]["dtype"], parameters[key]["shape"])
                    found = child.get(key)
                    if found is None or (found["dtype"], found["shape"]) != expected:
                        raise PreparedArtifactPolicyViolation(
                            f"{label}: adopted parameter {key} is missing or incompatible in the published checkpoint")
                counts["adopted"] += len(adopted)
                counts["discarded"] += len(discarded)
            else:
                published = staging / file["path"]
                if claim.get("adopted") is True:
                    if not published.is_file() or _file_sha256(published) != file["sha256"]:
                        raise PreparedArtifactPolicyViolation(f"{label}: an adopted representation must be published unchanged")
                    counts["adopted"] += 1
                elif item["load"] == "full":
                    raise PreparedArtifactPolicyViolation(f"{label}: a full load must adopt it")
                else:
                    counts["discarded"] += 1
        summary[item["name"]] = counts
    return {"report_sha256": _file_sha256(staging / LOAD_REPORT), "inputs": summary}


def controlled_record(sandbox: Mapping[str, object], upstream: Sequence[Mapping[str, object]], staging: Path,
                      **inputs: object) -> dict[str, object]:
    """The trusted record of one controlled preparation, written by the evaluator.

    It holds what the sandbox mounted, the fixed inputs, how the preparation used
    each verified upstream checkpoint, the preparation time of this artifact and
    of its whole upstream chain, and whether the artifact may be inherited.
    Every search seed of a Child starts from the same fixed upstream artifacts.
    """
    seed, device = inputs.pop("seed"), inputs.pop("device")
    return {**sandbox, "seed": seed, "device": device,
            "inputs": {**inputs, "upstream": [{key: item[key] for key in (
                "name", "source_node_id", "artifact_id", "content_sha256", "record_sha256", "load")}
                for item in upstream]},
            "load": check_load(upstream, staging),
            "investment": {"preparation_seconds": float(sandbox["finished_unix"]) - float(sandbox["started_unix"]),
                           "upstream_preparation_seconds": sum(float(item["upstream_preparation_seconds"])
                                                               for item in upstream)},
            "eligibility": {"inheritable": True, "reason": "controlled preparation from fixed inputs"
                            + (" and verified upstream checkpoints" if upstream else "")}}


def retained(cache_root: Path, declarations: Sequence[Mapping[str, object]]) -> set[str]:
    """Artifacts that archived declarations still depend on, through every ancestor.

    Cache maintenance must keep them; a missing one makes its dependents fail
    rather than start cold.
    """
    keep: set[str] = set()
    pending = [item["artifact_id"] for declaration in declarations for item in (declaration or {}).get("inputs") or []]
    while pending:
        identity = pending.pop()
        if identity in keep:
            continue
        keep.add(identity)
        try:
            artifact = load(cache_root, identity)
        except PreparedArtifactError:
            continue
        pending += [parent["artifact_id"] for parent in
                    ((artifact.preparation or {}).get("inputs") or {}).get("upstream") or []]
    return keep

def _require_read_only_tree(path: Path, artifact_id: str) -> None:
    for item in (path, *path.rglob("*")):
        mode = item.lstat().st_mode
        expected = 0o555 if stat.S_ISDIR(mode) else 0o444
        if stat.S_IMODE(mode) != expected:
            raise PreparedArtifactIntegrityError(
                f"Prepared Artifact permissions are not immutable: {artifact_id}"
            )


def _write_json(path: Path, payload: object) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _make_read_only(root: Path, *, include_root: bool = True) -> None:
    for path in sorted(root.rglob("*"), reverse=True):
        path.chmod(0o555 if path.is_dir() else 0o444)
    if include_root:
        root.chmod(0o555)


def _make_writable(root: Path) -> None:
    try:
        root.chmod(0o700)
    except OSError:
        return
    for path in root.rglob("*"):
        try:
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o700)
        except OSError:
            pass


def _sync_tree(root: Path) -> None:
    for path in sorted(root.rglob("*")):
        if path.is_file():
            with path.open("rb") as handle:
                os.fsync(handle.fileno())
    for path in sorted(
        (item for item in root.rglob("*") if item.is_dir()), reverse=True
    ):
        _sync_directory(path)
    _sync_directory(root)


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
