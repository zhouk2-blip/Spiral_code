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
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

from src.evaluator import candidate_bundle
from src.evaluator import prepared_artifact


class CandidateExecutionError(RuntimeError):
    """The Candidate process failed or violated the transport contract."""


class CandidatePolicyViolation(CandidateExecutionError):
    """The Candidate contains a dependency or source forbidden by policy."""


@dataclass(frozen=True)
class CandidateProgram:
    """Immutable entrypoint and interpreter for one Candidate.

    ``controlled`` runs preparation and Objective Sessions inside a namespace
    sandbox that sees only the declared inputs; see ``sandbox_available``.
    """

    entrypoint: Path
    python_executable: Path
    asset_cache: Path | None = None
    allow_external_models: bool = False
    controlled: bool = False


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
    upstream: Sequence[dict[str, Any]] = ()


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
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self._on_close = on_close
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
        if self._on_close:
            self._on_close()


class LocalSubprocessAdapter:
    """The single Candidate adapter, bounded by the Slurm resource step.

    This is an explicit cooperative-Candidate trust model. Separate Candidate
    and Evaluator environments prevent dependency contamination, ``srun``
    limits the resources one Execution Slot may consume, and the evaluator
    keeps the oracle, the seeds, and every private artifact on its own side of
    the JSONL protocol. It is not a hostile-code filesystem or network sandbox,
    except for a ``controlled`` program: its preparation and sessions run in a
    bubblewrap namespace sandbox with no network, a cleared environment and only
    the declared inputs mounted, read-only except its private outputs.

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

    def prepare(self, request: PrepareRequest) -> dict[str, Any] | None:
        """Run the Candidate's preparation; a controlled one returns its sandbox record."""
        scratch_dir = self._new_scratch("prepare")
        request.artifact_dir.mkdir(parents=True, exist_ok=True)
        request.stderr_path.parent.mkdir(parents=True, exist_ok=True)
        sandbox = None
        entrypoint = request.program.entrypoint
        if request.program.controlled:
            sandbox = _Sandbox(request.program, scratch_dir, self._scratch_root, request.device)
            entrypoint = sandbox.entrypoint
            sandbox.read_only(request.corpus, "corpus", name=request.corpus.name)
            sandbox.writable(request.artifact_dir, "artifact")
            for item in request.upstream:
                sandbox.upstream(item)
        command = [
            str(request.program.python_executable),
            str(entrypoint),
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
        started = time.time()
        try:
            with request.stderr_path.open("w", encoding="utf-8") as log:
                try:
                    process = subprocess.Popen(
                        sandbox.argv(command) if sandbox else command,
                        cwd=scratch_dir,
                        env={} if sandbox else _candidate_environment(request.device, scratch_dir, request.program),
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
            return sandbox.record(started=started, exit_code=return_code) if sandbox else None
        finally:
            shutil.rmtree(scratch_dir, ignore_errors=True)
            if sandbox:
                sandbox.discard()

    def start_objective(self, request: ObjectiveSessionRequest) -> CandidateSession:
        scratch_dir = self._new_scratch(request.objective)
        request.stderr_path.parent.mkdir(parents=True, exist_ok=True)
        sandbox = None
        entrypoint = request.program.entrypoint
        if request.program.controlled:
            # The session reads its Prepared Artifact through a read-only mount;
            # what it learns from this objective stays in its own scratch.
            sandbox = _Sandbox(request.program, scratch_dir, self._scratch_root, request.device)
            entrypoint = sandbox.entrypoint
            sandbox.read_only(request.corpus, "corpus", name=request.corpus.name)
            sandbox.read_only(request.artifact_dir, "prepared_artifact")
        stderr_file = request.stderr_path.open("w", encoding="utf-8")
        command = [
            str(request.program.python_executable),
            str(entrypoint),
            "run",
            "--artifact-dir",
            str(request.artifact_dir),
            "--device",
            _public_device(request.device),
        ]
        try:
            process = subprocess.Popen(
                sandbox.argv(command) if sandbox else command,
                cwd=scratch_dir,
                env={} if sandbox else _candidate_environment(request.device, scratch_dir, request.program),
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
            if sandbox:
                sandbox.discard()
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
            on_close=sandbox.discard if sandbox else None,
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
        preparation_inputs = candidate_bundle.read_preparation_inputs(program.entrypoint)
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
        if re.search(r"benchmark_tasks\.json|heldout_tasks\.json|evaluate\.py|evaluation_contract\.py", text):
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
        "osimetrinib_mpo",
        "amlodipine_mpo",
    }
    texts = [text for text, _ in sources]
    if program.controlled:
        # A controlled preparation may become an inheritable checkpoint, so its
        # configuration and data files are reviewed like its source.
        for path in files:
            if path.suffix == ".py":
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if re.search(r"benchmark_tasks\.json|heldout_tasks\.json|evaluate\.py|evaluation_contract\.py", text):
                raise CandidatePolicyViolation("Candidate configuration may not reference evaluator internals")
            texts.append(text)
    mentioned_tasks = sorted(slug for slug in task_slugs if any(slug in text for text in texts))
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
        "preparation_inputs": preparation_inputs,
    }


def preparation_plan(declaration: dict[str, Any] | None, cache_root: Path) -> dict[str, Any]:
    """How a Candidate prepares: controlled in the sandbox, or under the cooperative protocol.

    ``preparation_inputs.json`` asks for a controlled preparation. Upstream
    checkpoints it names must resolve, and need the sandbox, before anything
    runs; otherwise the refusal is raised here. Without a working sandbox a
    Candidate that names none still runs as before, and nothing it prepares is
    inheritable.
    """
    sandbox = sandbox_available() if declaration is not None else None
    plan = {"declared": declaration is not None, "controlled": bool(sandbox and sandbox["available"]),
            "sandbox": sandbox, "upstream": []}
    if declaration is not None and declaration["inputs"]:
        plan["upstream"] = prepared_artifact.resolve_inputs(declaration, cache_root)
        if not plan["controlled"]:
            raise prepared_artifact.PreparedArtifactError(
                "upstream checkpoints need a controlled preparation: " + sandbox["reason"])
    return plan


def sandbox_available() -> dict[str, Any]:
    """Whether a controlled preparation can run here, decided by running a sandbox.

    The tool being installed is not enough: unprivileged namespaces can be
    disabled. Without a working sandbox a Candidate still runs under the
    cooperative protocol, but nothing it prepares can be inherited.
    """
    tool = shutil.which("bwrap")
    if tool is None:
        return {"available": False, "mechanism": "bubblewrap", "reason": "bwrap is not installed"}
    try:
        version = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        probe = subprocess.run([*_system_binds(tool, "cpu"), "--", "/usr/bin/true"],
                               env={}, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "mechanism": "bubblewrap", "reason": f"sandbox probe failed: {exc}"}
    if probe.returncode != 0:
        return {"available": False, "mechanism": "bubblewrap", "version": version,
                "reason": "sandbox probe failed: " + (probe.stderr.strip() or f"exit {probe.returncode}")}
    return {"available": True, "mechanism": "bubblewrap", "version": version}


def _system_binds(tool: str, device: str) -> list[str]:
    """A fresh namespace with no network, the system read-only, and nothing of the campaign."""
    argv = [tool, "--unshare-all", "--die-with-parent", "--new-session",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for name in ("/usr", "/etc", "/sys"):
        argv += ["--ro-bind", name, name]
    for name in ("/bin", "/sbin", "/lib", "/lib64"):
        path = Path(name)
        if path.is_symlink():
            argv += ["--symlink", os.readlink(path), name]
        elif path.is_dir():
            argv += ["--ro-bind", name, name]
    if device == "cuda":
        for node in sorted(Path("/dev").glob("nvidia*")):
            argv += ["--dev-bind", str(node), str(node)]
    return argv


def _interpreter_paths(python_executable: Path) -> list[Path]:
    """The Candidate environment and the base interpreter it was created from."""
    executable = Path(python_executable).absolute()
    environment = executable.parent.parent
    paths = [environment]
    config = environment / "pyvenv.cfg"
    if config.is_file():
        for line in config.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "home" and value.strip():
                paths.append(Path(value.strip()).parent)
    target = executable
    while target.is_symlink():
        link = Path(os.readlink(target))
        target = link if link.is_absolute() else target.parent / link
        paths.append(target.parent.parent)
    unique: list[Path] = []
    for path in paths:
        if path not in unique and not any(path.is_relative_to(other) for other in unique):
            unique.append(path)
    return unique


class _Sandbox:
    """The namespace one controlled preparation or Objective Session runs in.

    It mounts, read-only, the system, the Candidate's interpreter and
    environment, a private copy of exactly its owned bundle files and its
    verified model assets; then the inputs the caller adds. Only its scratch and
    the outputs the caller names are writable. The record lists what was
    mounted by kind and content identity, never by machine path.
    """

    def __init__(self, program: CandidateProgram, scratch_dir: Path, scratch_root: Path, device: str) -> None:
        availability = sandbox_available()
        if not availability["available"]:
            raise CandidateExecutionError("controlled preparation needs a sandbox: " + availability["reason"])
        self._tool = shutil.which("bwrap")
        self._availability = availability
        self._device = device
        self._scratch = scratch_dir
        self._bundle = Path(tempfile.mkdtemp(prefix="bundle-", dir=scratch_root)).resolve()
        try:
            candidate_bundle.snapshot(program.entrypoint, self._bundle)
            assets = candidate_bundle.verify_assets(program.entrypoint, program.asset_cache,
                                                    allowed=program.allow_external_models)
            bundle = candidate_bundle.manifest(program.entrypoint)
        except (candidate_bundle.CandidateBundleError, OSError) as exc:
            self.discard()
            raise CandidatePolicyViolation(str(exc)) from exc
        self.entrypoint = self._bundle / program.entrypoint.name
        self._read_only: list[tuple[Path, dict[str, Any]]] = [
            (path, {"kind": "interpreter"}) for path in _interpreter_paths(program.python_executable)]
        self._read_only.append((self._bundle, {
            "kind": "candidate_bundle", "source_sha256": _sha256_file(program.entrypoint),
            "bundle_sha256": hashlib.sha256(candidate_bundle.canonical_bytes(bundle)).hexdigest()}))
        records = {asset["name"]: asset["sha256"] for asset in candidate_bundle.read_assets(program.entrypoint)}
        for name, path in sorted(assets.items()):
            self._read_only.append((Path(path), {"kind": "model_asset", "name": name, "sha256": records[name]}))
        self._writable: list[tuple[Path, dict[str, Any]]] = [(scratch_dir, {"kind": "scratch"})]
        self._mounts: list[tuple[Path, str]] = []
        self._inputs: dict[str, dict[str, str]] = {}
        settings = _candidate_settings(device, scratch_dir, assets)
        interpreter = Path(program.python_executable).absolute().parent
        self._environment = {"PATH": f"{interpreter}:/usr/bin:/bin", "LANG": "C.UTF-8", **settings}
        if device == "cuda" and os.environ.get("CUDA_VISIBLE_DEVICES") is not None:
            self._environment["CUDA_VISIBLE_DEVICES"] = os.environ["CUDA_VISIBLE_DEVICES"]

    def read_only(self, path: Path, kind: str, **identity: Any) -> None:
        self._read_only.append((Path(path).resolve(), {"kind": kind, **identity}))

    def upstream(self, item: dict[str, Any]) -> None:
        """Mount a verified upstream checkpoint's declared files, and nothing else, read-only.

        They appear under ``/preparation-inputs/NAME/``, and
        ``SPIRAL_PREPARATION_INPUTS`` maps each declared path to its location.
        """
        locations = {}
        for entry in item["files"]:
            destination = f"/preparation-inputs/{item['name']}/{entry['path']}"
            self._mounts.append((Path(entry["location"]).resolve(), destination))
            locations[entry["path"]] = destination
        self._inputs[item["name"]] = locations
        self._environment["SPIRAL_PREPARATION_INPUTS"] = json.dumps(self._inputs, sort_keys=True)
        self._read_only.append((None, {"kind": "upstream_checkpoint", "name": item["name"],
                                       "artifact_id": item["artifact_id"], "content_sha256": item["content_sha256"],
                                       "files": sorted(entry["path"] for entry in item["files"])}))

    def writable(self, path: Path, kind: str) -> None:
        self._writable.append((Path(path).resolve(), {"kind": kind}))

    def argv(self, command: Sequence[str]) -> list[str]:
        argv = _system_binds(self._tool, self._device)
        for path, _ in self._read_only:
            if path is not None:
                argv += ["--ro-bind", str(path), str(path)]
        for source, destination in self._mounts:
            argv += ["--ro-bind", str(source), destination]
        for path, _ in self._writable:
            argv += ["--bind", str(path), str(path)]
        for key, value in sorted(self._environment.items()):
            argv += ["--setenv", key, value]
        return [*argv, "--chdir", str(self._scratch), "--", *command]

    def record(self, *, started: float, exit_code: int) -> dict[str, Any]:
        return {"mechanism": self._availability["mechanism"], "version": self._availability.get("version"),
                "network": "none", "namespaces": "all unshared", "environment": sorted(self._environment),
                "read_only": [identity for _, identity in self._read_only],
                "writable": [identity["kind"] for _, identity in self._writable],
                "exit_code": exit_code, "started_unix": started, "finished_unix": time.time()}

    def discard(self) -> None:
        shutil.rmtree(self._bundle, ignore_errors=True)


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
    assets = candidate_bundle.verify_assets(program.entrypoint, program.asset_cache,
                                           allowed=program.allow_external_models) if program else {}
    env.update(_candidate_settings(device, scratch_dir, assets))
    return env


def _candidate_settings(device: str, scratch_dir: Path, assets: dict[str, str]) -> dict[str, str]:
    """What every Candidate process is told, inside a sandbox or not."""
    cpu_cores = os.environ.get("HACO_CPU_CORES", "1")
    if not cpu_cores.isdigit() or int(cpu_cores) < 1:
        cpu_cores = "1"
    env = {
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
