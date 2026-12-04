"""Run one optimize.py with installed libraries and an anonymous JSONL session per task."""
from __future__ import annotations

import ast
import json
import os
import queue
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from src.evaluator.evaluation_contract import BENCHMARK_OBJECTIVES, HELDOUT_OBJECTIVES


class OptimizerError(RuntimeError):
    """The optimizer violated the protocol, failed or exceeded its time allowance."""


def copy_optimizer(source: Path, destination: Path) -> None:
    """Validate the optimizer's source, then write the exact bytes that will run."""
    raw = source.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
        tree = ast.parse(text)
    except (UnicodeError, SyntaxError) as exc:
        raise OptimizerError(f"invalid optimizer source: {exc}") from exc
    if any(name in text for name in (*BENCHMARK_OBJECTIVES, *HELDOUT_OBJECTIVES)) or re.search(
        r"benchmark_tasks\.json|heldout_tasks\.json|evaluate\.py|evaluation_contract\.py", text
    ):
        raise OptimizerError("optimizer source references private evaluator details")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports = [node.module]
        else:
            continue
        if any(name.split(".")[0] in {"poli", "tdc"} for name in imports):
            raise OptimizerError("optimizer may not import the benchmark oracle")
    destination.write_bytes(raw)
    destination.chmod(0o444)


def freeze_preparation(directory: Path) -> None:
    """Allow regular preparation output only, and make it read-only for all tasks."""
    if directory.is_symlink() or not directory.is_dir():
        raise OptimizerError("prepare must leave its output directory intact")
    for path in directory.rglob("*"):
        mode = path.lstat()
        if getattr(mode, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OptimizerError("prepare may not write directory junctions or symlinks")
        if stat.S_ISDIR(mode.st_mode):
            path.chmod(0o555)
        elif stat.S_ISREG(mode.st_mode) and mode.st_nlink == 1:
            path.chmod(0o444)
        else:
            raise OptimizerError("prepare may only write regular files and directories")
    directory.chmod(0o555)


def check_interpreter(python: Path) -> None:
    """Check the active environment, including venv aliases of the same base Python."""
    probe = ("import importlib.util, json, sys; "
             "print(json.dumps([sys.prefix, any(importlib.util.find_spec(name) "
             "for name in ('poli', 'tdc'))]))")
    try:
        result = subprocess.run([python, "-I", "-c", probe], capture_output=True,
                                text=True, check=True, timeout=15)
        prefix, has_oracle = json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError) as exc:
        raise OSError(f"could not inspect optimizer interpreter {python}") from exc
    if Path(prefix).resolve() == Path(sys.prefix).resolve() or has_oracle:
        raise ValueError("optimizer must use a separate environment without the benchmark oracle")


def optimizer_environment(device: str, scratch: Path) -> dict[str, str]:
    """Give the optimizer its installed libraries, assigned device and private scratch."""
    env = dict(os.environ)
    for key in list(env):
        if (key.upper().endswith(("_TOKEN", "_SECRET", "_API_KEY"))
                or key.upper().startswith(("SPIRAL_", "HACO_"))
                or key.upper() in {"PYTHONHOME", "PYTHONPATH"}):
            del env[key]
    cores = os.environ.get("HACO_CPU_CORES", os.environ.get("SLURM_CPUS_PER_TASK", "1"))
    env.update(HOME=str(scratch), TMPDIR=str(scratch), TMP=str(scratch), TEMP=str(scratch),
               XDG_CACHE_HOME=str(scratch / ".cache"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
               ALL_PROXY="http://127.0.0.1:9", NO_PROXY="",
               OMP_NUM_THREADS=cores, MKL_NUM_THREADS=cores, OPENBLAS_NUM_THREADS=cores)
    if device == "cpu":
        env["CUDA_VISIBLE_DEVICES"] = ""
    return env


@contextmanager
def launch(command, scratch, device, log, **streams):
    """Launch in private scratch and release the owned process group on every exit."""
    with log.open("w", encoding="utf-8") as stderr:
        streams.setdefault("stdout", stderr)
        process = subprocess.Popen(command, cwd=scratch, env=optimizer_environment(device, scratch),
                                   stderr=stderr, start_new_session=os.name == "posix", **streams)
        try:
            yield process
        finally:
            terminate_process(process)
            process.wait()
            if process.stdin:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass


def terminate_process(process):
    """Stop the whole Unix process group or a running Windows process tree."""
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif process.poll() is None:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if process.poll() is None:
            process.kill()


@dataclass(frozen=True)
class Optimizer:
    """A frozen source file and the interpreter containing its public libraries."""

    source: Path
    python: Path

    def prepare(self, corpus, directory, seed, device, timeout, log):
        """Run the unlabeled preparation once for this seed and freeze its outputs."""
        directory.mkdir()
        with tempfile.TemporaryDirectory() as scratch:
            command = [self.python, "-I", "-u", self.source, "prepare", "--corpus", corpus,
                       "--artifact-dir", directory, "--seed", str(seed), "--device", device]
            with launch(command, Path(scratch), device, log) as process:
                try:
                    code = process.wait(timeout)
                except subprocess.TimeoutExpired as exc:
                    raise OptimizerError("prepare timed out") from exc
                if code:
                    raise OptimizerError(f"prepare exited with code {code}; see {log.name}")
        freeze_preparation(directory)

    @contextmanager
    def objective(self, directory, device, log, deadline):
        """Start a fresh run process without passing it the objective name."""
        with tempfile.TemporaryDirectory() as scratch:
            command = [self.python, "-I", "-u", self.source, "run", "--artifact-dir", directory,
                       "--device", device]
            with launch(command, Path(scratch), device, log, stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE) as process:
                session = Session(process)
                # A stalled optimizer might stop reading stdin while we send feedback.
                timer = threading.Timer(max(0, deadline - time.monotonic()), terminate_process, [process])
                timer.daemon = True
                timer.start()
                try:
                    yield session
                finally:
                    timer.cancel()
                    timer.join()
                    session.closed.set()


class Session:
    """Exchange newline-delimited messages, with deadlines on Unix and Windows."""

    def __init__(self, process):
        self.process = process
        self.lines = queue.Queue(maxsize=2)
        self.closed = threading.Event()
        threading.Thread(target=self._read_lines, daemon=True).start()

    def _read_lines(self):
        # Windows cannot select() on a pipe. Read complete lines off-thread so a
        # partial message still obeys the task deadline.
        with self.process.stdout as stream:
            while not self.closed.is_set():
                line = stream.readline()
                while not self.closed.is_set():
                    try:
                        self.lines.put(line, timeout=0.1)
                        break
                    except queue.Full:
                        continue
                if not line:
                    break

    def _line(self, deadline):
        try:
            return self.lines.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty as exc:
            raise OptimizerError("optimizer timed out") from exc

    def send(self, payload):
        try:
            self.process.stdin.write((json.dumps(payload, allow_nan=False) + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise OptimizerError("optimizer closed its input") from exc

    def receive(self, deadline):
        raw = self._line(deadline)
        if not raw:
            raise OptimizerError("optimizer exited before returning a suggestion")
        try:
            message = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise OptimizerError("optimizer stdout must contain UTF-8 JSONL messages") from exc
        if not isinstance(message, dict):
            raise OptimizerError("optimizer must return a JSON object")
        return message

    def finish_after_stop(self, grace):
        deadline = time.monotonic() + grace
        if self._line(deadline):
            raise OptimizerError("optimizer wrote extra stdout after stop")
        try:
            code = self.process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired as exc:
            raise OptimizerError("optimizer did not exit after stop") from exc
        if code:
            raise OptimizerError(f"optimizer exited with code {code} after stop")
