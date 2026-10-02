"""Execute cooperative Candidate programs behind one narrow process seam.

The evaluator owns message meaning, oracle access, seeds, and scoring. This
module owns process creation, JSONL transport, timeouts, process-tree cleanup,
and fresh Objective Session scratch directories. The Candidate reaches the
oracle only through the ``observe`` message, and only inside the Slurm resource
step that bounds one Execution Slot.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

import candidate_bundle


class CandidateExecutionError(RuntimeError):
    """The Candidate process failed or violated the transport contract."""


class CandidatePolicyViolation(CandidateExecutionError):
    """The Candidate contains a dependency or source forbidden by policy."""


@dataclass(frozen=True)
class CandidateProgram:
    """Immutable entrypoint and interpreter for one Candidate."""

    entrypoint: Path
    python_executable: Path
    asset_cache: Path | None = None
    allow_external_models: bool = False


@dataclass(frozen=True)
class PrepareRequest:
    """Inputs visible while a Candidate creates its Prepared Artifact."""

    program: CandidateProgram
    corpus: Path
    artifact_dir: Path
    stderr_path: Path
    device: str
    timeout_seconds: float
    seed: int = 0


@dataclass(frozen=True)
class ObjectiveSessionRequest:
    """Inputs visible during one isolated Objective Session."""

    objective: str
    program: CandidateProgram
    corpus: Path
    artifact_dir: Path
    stderr_path: Path
    device: str


class CandidateExecution(Protocol):
    """Public seam used by the Evaluator for Candidate process execution."""

    formal: bool
    name: str

    def prepare(self, request: PrepareRequest) -> None: ...

    def start_objective(
        self, request: ObjectiveSessionRequest
    ) -> CandidateSession: ...

    def audit_record(self) -> dict[str, Any]: ...


class CandidateSession:
    """Bidirectional JSONL channel to one Candidate Objective Session."""

    def __init__(
        self,
        process: subprocess.Popen[str],
        stderr_file,
        scratch_dir: Path,
        corpus_path: Path,
        artifact_dir: Path,
        public_device: str,
        objective: str,
        summary_sink: Callable[[dict[str, Any]], None],
    ) -> None:
        self._process = process
        self._stderr_file = stderr_file
        self._scratch_dir = scratch_dir
        self.corpus_path = corpus_path
        self.artifact_dir = artifact_dir
        self.public_device = public_device
        self._objective = objective
        self._summary_sink = summary_sink
        self._closed = False
        self._selector = selectors.DefaultSelector()
        if process.stdout is None:
            self.close()
            raise CandidateExecutionError("candidate stdout pipe was not created")
        self._selector.register(process.stdout, selectors.EVENT_READ)

    def __enter__(self) -> CandidateSession:
        return self

    def __exit__(self, _type, _value, _traceback) -> None:
        self.close()

    def send(self, payload: dict[str, Any]) -> None:
        if self._process.stdin is None:
            raise CandidateExecutionError("candidate stdin is closed")
        try:
            self._process.stdin.write(
                json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n"
            )
            self._process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise CandidateExecutionError("candidate closed its input") from exc

    def receive(self, deadline: float) -> dict[str, Any]:
        if self._process.stdout is None:
            raise CandidateExecutionError("candidate stdout is closed")
        import time

        remaining = deadline - time.monotonic()
        if remaining <= 0 or not self._selector.select(remaining):
            raise CandidateExecutionError("candidate Objective Session timed out")
        line = self._process.stdout.readline()
        if not line:
            raise CandidateExecutionError(
                f"candidate exited early with code {self._process.poll()}"
            )
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CandidateExecutionError(
                "candidate stdout must contain only JSONL messages"
            ) from exc
        if not isinstance(message, dict):
            raise CandidateExecutionError("candidate message must be a JSON object")
        return message

    def finish_after_stop(self, grace_seconds: float) -> None:
        """Require a clean, silent exit after the evaluator sends stop."""
        try:
            return_code = self._process.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired as exc:
            raise CandidateExecutionError("candidate did not exit after stop") from exc
        if return_code != 0:
            raise CandidateExecutionError(
                f"candidate exited with code {return_code} after stop"
            )
        assert self._process.stdout is not None
        if self._process.stdout.read():
            raise CandidateExecutionError("candidate wrote extra stdout after stop")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._selector.close()
        _terminate_process_group(self._process)
        for stream in (self._process.stdin, self._process.stdout):
            if stream is not None:
                stream.close()
        self._stderr_file.close()
        self._summary_sink(_scratch_summary(self._scratch_dir, self._objective))
        shutil.rmtree(self._scratch_dir, ignore_errors=True)


class LocalSubprocessAdapter:
    """The single Candidate adapter, bounded by the Slurm resource step.

    This is an explicit cooperative-Candidate trust model. Separate Candidate
    and Evaluator environments prevent dependency contamination, ``srun``
    limits the resources one Execution Slot may consume, and the evaluator
    keeps the oracle, the seeds, and every private artifact on its own side of
    the JSONL protocol. It is not a hostile-code filesystem or network sandbox.

    A run is ``formal`` only inside an allocated ``srun`` step, so the real
    oracle can never be reached from an unbounded shell.
    """

    name = "local-subprocess"

    def __init__(self, scratch_root: Path) -> None:
        self._scratch_root = scratch_root.resolve()
        self._scratch_root.mkdir(parents=True, exist_ok=True)
        self._objective_sessions: list[dict[str, Any]] = []

    @property
    def formal(self) -> bool:
        return bool(os.environ.get("SLURM_STEP_ID"))

    def prepare(self, request: PrepareRequest) -> None:
        scratch_dir = self._new_scratch("prepare")
        request.artifact_dir.mkdir(parents=True, exist_ok=True)
        request.stderr_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            str(request.program.python_executable),
            str(request.program.entrypoint),
            "prepare",
            "--corpus",
            str(request.corpus),
            "--artifact-dir",
            str(request.artifact_dir),
            "--seed",
            str(request.seed),
            "--device",
            _public_device(request.device),
        ]
        try:
            with request.stderr_path.open("w", encoding="utf-8") as log:
                try:
                    process = subprocess.Popen(
                        command,
                        cwd=scratch_dir,
                        env=_candidate_environment(request.device, scratch_dir, request.program),
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                except OSError as exc:
                    raise CandidateExecutionError(
                        f"could not launch candidate prepare: {exc}"
                    ) from exc
                try:
                    return_code = process.wait(timeout=request.timeout_seconds)
                except subprocess.TimeoutExpired as exc:
                    raise CandidateExecutionError("candidate prepare timed out") from exc
                finally:
                    _terminate_process_group(process)
            if return_code != 0:
                raise CandidateExecutionError(
                    "candidate prepare failed; see candidate_prepare.log"
                )
        finally:
            shutil.rmtree(scratch_dir, ignore_errors=True)

    def start_objective(self, request: ObjectiveSessionRequest) -> CandidateSession:
        scratch_dir = self._new_scratch(request.objective)
        request.stderr_path.parent.mkdir(parents=True, exist_ok=True)
        stderr_file = request.stderr_path.open("w", encoding="utf-8")
        command = [
            str(request.program.python_executable),
            str(request.program.entrypoint),
            "run",
            "--artifact-dir",
            str(request.artifact_dir),
            "--device",
            _public_device(request.device),
        ]
        try:
            process = subprocess.Popen(
                command,
                cwd=scratch_dir,
                env=_candidate_environment(request.device, scratch_dir, request.program),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr_file,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
        except Exception:
            stderr_file.close()
            shutil.rmtree(scratch_dir, ignore_errors=True)
            raise
        return CandidateSession(
            process,
            stderr_file,
            scratch_dir,
            request.corpus,
            request.artifact_dir,
            _public_device(request.device),
            request.objective,
            self._objective_sessions.append,
        )

    def audit_record(self) -> dict[str, Any]:
        return {
            "adapter": self.name,
            "formal": self.formal,
            "session_scratch_policy": "fresh-and-delete",
            "trust_model": "cooperative-candidate",
            "resource_enforcement": "slurm-exclusive-exact" if self.formal else "none",
            "slurm_job_id": os.environ.get("SLURM_JOB_ID"),
            "slurm_step_id": os.environ.get("SLURM_STEP_ID"),
            "objective_sessions": list(self._objective_sessions),
        }

    def _new_scratch(self, label: str) -> Path:
        safe_label = "".join(
            character if character.isalnum() or character in "-_" else "-"
            for character in label
        )
        return Path(
            tempfile.mkdtemp(prefix=f"{safe_label}-", dir=self._scratch_root)
        ).resolve()


def validate_candidate_program(
    program: CandidateProgram,
    dependency_lock: Path | None,
    package_manifests: Sequence[Path] = (),
) -> dict[str, Any]:
    """Validate visible Candidate source/dependencies and return its identity."""
    entrypoint = program.entrypoint.resolve()
    if not entrypoint.is_file():
        raise CandidatePolicyViolation("Candidate entrypoint is missing")
    try:
        files = candidate_bundle.candidate_files(program.entrypoint)
        bundle = candidate_bundle.manifest(program.entrypoint)
        assets = candidate_bundle.verify_assets(program.entrypoint, program.asset_cache,
                                                allowed=program.allow_external_models)
        source = entrypoint.read_text(encoding="utf-8")
    except (candidate_bundle.CandidateBundleError, OSError, UnicodeDecodeError) as exc:
        raise CandidatePolicyViolation(str(exc)) from exc
    sources = []
    for path in files:
        if path.suffix != ".py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
            sources.append((text, ast.parse(text, filename=str(path))))
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            raise CandidatePolicyViolation(f"Candidate source is not valid Python: {exc}") from exc

    forbidden_imports = {"poli", "tdc"}
    imported = set()
    for text, tree in sources:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".", 1)[0])
        if re.search(r"benchmark_tasks\.json|evaluate\.py|evaluation_contract\.py", text):
            raise CandidatePolicyViolation("Candidate source may not inspect evaluator internals")
    forbidden_source_imports = sorted(imported & forbidden_imports)
    if forbidden_source_imports:
        raise CandidatePolicyViolation(
            "Candidate source imports forbidden oracle packages: "
            + ", ".join(forbidden_source_imports)
        )

    task_slugs = {
        "zaleplon_mpo",
        "deco_hop",
        "drd2_docking",
        "median_2",
        "sitagliptin_mpo",
    }
    mentioned_tasks = sorted(slug for slug in task_slugs if any(slug in text for text, _ in sources))
    if mentioned_tasks:
        raise CandidatePolicyViolation(
            "Candidate source mentions hidden Objective slugs: "
            + ", ".join(mentioned_tasks)
        )

    lock_sha256 = None
    if dependency_lock is not None:
        lock = dependency_lock.resolve()
        if not lock.is_file():
            raise CandidatePolicyViolation("Candidate dependency lock is missing")
        lock_text = lock.read_text(encoding="utf-8")
        forbidden_packages = {"poli", "poli-core", "tdc", "pytdc"}
        installed = {
            package
            for line in lock_text.splitlines()
            if (package := _locked_package_name(line)) is not None
        }
        forbidden_installed = sorted(installed & forbidden_packages)
        if forbidden_installed:
            raise CandidatePolicyViolation(
                "Candidate dependency lock contains forbidden oracle packages: "
                + ", ".join(forbidden_installed)
            )
        lock_sha256 = hashlib.sha256(lock_text.encode("utf-8")).hexdigest()

    package_manifest_sha256 = []
    for package_manifest in package_manifests:
        path = package_manifest.resolve()
        if not path.is_file():
            raise CandidatePolicyViolation("Candidate package manifest is missing")
        package_manifest_sha256.append(_sha256_file(path))

    return {
        "entrypoint": entrypoint.name,
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "dependency_lock_sha256": lock_sha256,
        "package_manifest_sha256": package_manifest_sha256,
        "python_abi": _candidate_python_abi(program),
        "candidate_bundle": bundle,
        "external_assets": assets,
    }


def _public_device(device: str) -> str:
    if device not in {"cpu", "cuda"}:
        raise ValueError("device must be cpu or cuda")
    return device


def _candidate_environment(device: str, scratch_dir: Path, program: CandidateProgram | None = None) -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        upper = key.upper()
        if (
            upper.endswith("_API_KEY")
            or upper.endswith("_TOKEN")
            or upper.endswith("_SECRET")
            or upper in {"PYTHONHOME", "PYTHONPATH"}
        ):
            env.pop(key, None)
    cpu_cores = env.get("HACO_CPU_CORES", "1")
    if not cpu_cores.isdigit() or int(cpu_cores) < 1:
        cpu_cores = "1"
    env.update(
        {
            "HOME": str(scratch_dir),
            "TMPDIR": str(scratch_dir),
            "XDG_CACHE_HOME": str(scratch_dir / ".cache"),
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "socks5://127.0.0.1:9",
            "NO_PROXY": "",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "DO_NOT_TRACK": "1",
            "OMP_NUM_THREADS": cpu_cores,
            "MKL_NUM_THREADS": cpu_cores,
            "OPENBLAS_NUM_THREADS": cpu_cores,
            "PYTHONUNBUFFERED": "1",
        }
    )
    assets = candidate_bundle.verify_assets(program.entrypoint, program.asset_cache,
                                           allowed=program.allow_external_models) if program else {}
    env["SPIRAL_EXTERNAL_ASSETS"] = json.dumps(assets, sort_keys=True)
    if device == "cpu":
        env["CUDA_VISIBLE_DEVICES"] = ""
    return env


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _scratch_summary(scratch_dir: Path, objective: str) -> dict[str, Any]:
    digest = hashlib.sha256()
    file_count = 0
    total_bytes = 0
    for path in sorted(scratch_dir.rglob("*")):
        try:
            metadata = path.lstat()
        except OSError:
            continue
        if stat.S_ISDIR(metadata.st_mode):
            continue
        file_count += 1
        relative = path.relative_to(scratch_dir).as_posix().encode("utf-8")
        digest.update(relative)
        digest.update(b"\0")
        if stat.S_ISLNK(metadata.st_mode):
            try:
                target = os.readlink(path).encode("utf-8")
            except OSError:
                target = b"<unreadable-link>"
            total_bytes += len(target)
            digest.update(b"<symlink>")
            digest.update(hashlib.sha256(target).digest())
        elif stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
            total_bytes += metadata.st_size
            try:
                with path.open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
            except OSError:
                digest.update(b"<unreadable>")
        else:
            total_bytes += metadata.st_size
            digest.update(f"<special:{metadata.st_mode}>".encode("ascii"))
    return {
        "objective": objective,
        "files": file_count,
        "bytes": total_bytes,
        "sha256": digest.hexdigest(),
    }


def _locked_package_name(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or stripped.startswith(("#", "-r", "--")):
        return None
    if "#egg=" in stripped:
        raw_name = stripped.split("#egg=", 1)[1].split("&", 1)[0]
    else:
        raw_name = re.split(
            r"(?:===|==|~=|!=|<=|>=|<|>|\s+@\s+|\[)", stripped, maxsplit=1
        )[0]
    normalized = re.sub(r"[-_.]+", "-", raw_name.strip()).lower()
    return normalized or None


def _candidate_site_packages(environment_root: Path) -> tuple[Path, str]:
    candidates = sorted(environment_root.glob("lib/python*/site-packages"))
    if len(candidates) != 1 or not candidates[0].is_dir():
        raise CandidateExecutionError("Candidate environment must contain one Python site-packages")
    version_directory = candidates[0].parent.name
    match = re.fullmatch(r"python(\d+\.\d+)", version_directory)
    if match is None:
        raise CandidateExecutionError("Candidate environment has an unrecognized Python ABI")
    return candidates[0], match.group(1)


def _candidate_python_abi(program: CandidateProgram) -> str:
    environment_root = program.python_executable.parent.parent.resolve()
    try:
        _, python_abi = _candidate_site_packages(environment_root)
        return python_abi
    except CandidateExecutionError:
        return f"{os.sys.version_info.major}.{os.sys.version_info.minor}"


def _terminate_process_group(process: subprocess.Popen[str]) -> None:
    process_group = process.pid
    if process.poll() is None:
        try:
            os.killpg(process_group, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
    # The leader can exit while a Candidate child that ignores SIGTERM remains.
    # Kill the owned process group even after the leader has been reaped.
    try:
        os.killpg(process_group, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if process.poll() is None:
        process.wait()
