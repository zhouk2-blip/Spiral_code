"""Run a SPIRAL campaign from its research question to final confirmation."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.evaluator.evaluation_contract import (
    BENCHMARK_OBJECTIVES, HELDOUT_OBJECTIVES, HELDOUT_SUITE,
    STANDARD_BENCHMARK_SUITE, validate_candidate_evaluation_payload,
)
from src.evaluator.prepare import GUACAMOL_TRAIN_MD5, file_digest, outputs_are_current
from src.workflow import Campaign, WorkflowError, file_lock, write_json

ROOT = Path(__file__).resolve().parent


def parser():
    """Build the command line in the same order as the experiment."""
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", help="campaign name under runs/")
    cli.add_argument("--runs-dir", type=Path, default=Path(os.environ.get("SPIRAL_RUNS_DIR", "runs")),
                     help="campaign archive directory")
    commands = cli.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="start a campaign from its settings")
    init.add_argument("--settings", type=Path, required=True)
    commands.add_parser("status", help="show the next roles and their research context")
    commands.add_parser("advance", help="bind completed original role responses and dispatch the next work")
    lookup = commands.add_parser("task-input", help="read fields of the agent's pinned request")
    lookup.add_argument("--ref", required=True)
    lookup.add_argument("--keys", action="store_true")
    lookup.add_argument("fields", nargs="*")
    locate = commands.add_parser("locate", help="locate the anonymous evidence for one experiment")
    locate.add_argument("node")
    check = commands.add_parser("check-analysis", help="check an Analyze response before publishing it")
    check.add_argument("--ref", required=True)
    check.add_argument("input", type=Path)
    evaluate = commands.add_parser("evaluate", help="run outstanding seeds and record the results")
    evaluate.add_argument("node")
    mode = evaluate.add_mutually_exclusive_group()
    evaluate.set_defaults(mode="search")
    mode.add_argument("--smoke", dest="mode", action="store_const", const="smoke", help="check one feedback batch locally")
    mode.add_argument("--confirm", dest="mode", action="store_const", const="confirm", help="evaluate the frozen human nomination")
    mode.add_argument("--heldout", dest="mode", action="store_const", const="heldout",
                      help="run the two transfer tasks for the scheduled five-round checkpoint")
    evaluate.add_argument("--optimizer-python", "--candidate-python", dest="candidate_python",
                          type=Path, help="interpreter with optimizer libraries")
    evaluate.add_argument("--data-dir", type=Path, default=Path("data/guacamol"))
    evaluate.add_argument("--in-step", action="store_true", help=argparse.SUPPRESS)
    nominate = commands.add_parser("nominate", help="freeze a measured node for hidden confirmation")
    nominate.add_argument("node")
    return cli


def print_json(value):
    """Keep role inputs readable as JSON even in a redirected Windows legacy code page."""
    encoding = sys.stdout.encoding or "utf-8"
    print(json.dumps(value, indent=2, ensure_ascii=encoding.lower().replace("-", "") != "utf8"))


def main(argv=None):
    """Apply one role response or run an evaluation, then show the next handoff."""
    cli = parser()
    args = cli.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.run):
        cli.error("use a campaign name containing letters, digits, dots, dashes or underscores")
    directory = (args.runs_dir / args.run).absolute()
    campaign = Campaign(directory)
    try:
        if (directory / "policy" / "snapshot.json").exists() and not (directory / "campaign.json").exists():
            raise WorkflowError("Historical campaign. View it in the dashboard or resume in its original checkout.")
        if args.command in {"advance", "task-input", "locate", "check-analysis"}:
            if args.command == "advance":
                result = advance(campaign)
            elif args.command == "task-input":
                result = task_input(directory, args.ref, args.fields, args.keys)
            elif args.command == "locate":
                from src.agent_inputs import locate
                result = locate(campaign, args.node)
            else:
                from src.agent_outputs import validate_analysis
                request = task_input(directory, args.ref, ["/role", "/context"])
                result = validate_analysis(request["/role"], json.loads(args.input.read_text(encoding="utf-8-sig")),
                                           request["/context"], sources_root=directory)
            print_json(result)
            return 0
        if args.command == "init":
            settings = json.loads(args.settings.read_text(encoding="utf-8-sig"))
            campaign.init(settings)
        elif args.command == "nominate":
            campaign.nominate(args.node)
        elif args.command == "evaluate":
            return evaluate(campaign, directory, args)
        print_json(campaign.status())
        return 0
    except (WorkflowError, OSError, TypeError, ValueError) as exc:
        print(f"spiral: {exc}", file=sys.stderr)
        return 2


def request_hash(request):
    encoded = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def _pinned_request(directory, ref):
    if not re.fullmatch(r"requests/[a-z_]+-[0-9a-f]{16}-[0-9a-f]{16}\.json", ref):
        raise WorkflowError("Expected the versioned ref from task_spec")
    path = directory / ref
    if not path.resolve().is_relative_to((directory / "requests").resolve()) or path.is_symlink():
        raise WorkflowError("Invalid request path")
    request = json.loads(path.read_text(encoding="utf-8"))
    if not path.stem.endswith("-" + request_hash(request)):
        raise WorkflowError("Pinned request content changed")
    return request


def task_input(directory, ref, fields, keys=False):
    """Read JSON Pointers from the exact request dispatched, including after a restart."""
    request = _pinned_request(directory, ref)
    if not fields:
        return sorted(request)
    answer = {}
    for field in fields:
        value = request
        if not field.startswith("/"):
            raise WorkflowError(f"Expected JSON Pointer: {field}")
        for part in field[1:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, dict) and key in value:
                value = value[key]
            elif isinstance(value, list) and key.isascii() and key.isdecimal() and int(key) < len(value):
                value = value[int(key)]
            else:
                raise WorkflowError(f"Field does not exist in this request: {field}")
        if keys:
            if not isinstance(value, (dict, list)):
                raise WorkflowError(f"Cannot list keys of a scalar: {field}")
            value = sorted(value) if isinstance(value, dict) else {"length": len(value)}
        answer[field] = value
    return answer


def dispatch(campaign, task):
    """Freeze one input and hand the role paths and identifiers from its original task spec."""
    from src.agent_inputs import build_request
    directory = campaign.directory
    role = task["role"]
    identity = {k: task.get(k) for k in ("role", "phase", "node", "round_number", "ticket_id", "intent_hash", "attempt")}
    if "intervention_direction" in task:
        identity["intervention_direction"] = task["intervention_direction"]
    uid = role + "-" + request_hash(identity)
    requests = directory / "requests"
    existing = next(requests.glob(uid + "-*.json"), None)
    if existing is None:
        # Recover outstanding pre-rename tickets at their original response path.
        previous = []
        if role == "searcher":
            previous.append({**identity, "role": "search_policy"})
        elif role == "improve" and "intervention_direction" not in task:
            previous.extend({**identity, "intervention_direction": d} for d in ("remove", "validate"))
        for old in previous:
            old_uid = old["role"] + "-" + request_hash(old)
            existing = next(requests.glob(old_uid + "-*.json"), None)
            if existing:
                uid = old_uid
                break
    response = directory / "work" / "responses" / (uid + ".json")
    if existing is None:
        request = build_request(campaign, role, task["phase"], task.get("node"),
                                task["round_number"], directory.name)
        request["response_path"] = str(response)
        existing = requests / f"{uid}-{request_hash(request)}.json"
        write_json(existing, request)
    ref = existing.relative_to(directory).as_posix()
    request = _pinned_request(directory, ref)
    authors = {"draft", "improve", "debug"}
    cli = [sys.executable, str(ROOT / "spiral.py"), directory.name, "--runs-dir", str(directory.parent)]
    spec = {"role": role, "run_tag": directory.name, "ref": ref, "response_path": str(response),
            "input_command": shell_command([*cli, "task-input", "--ref", ref]),
            "locate_command": shell_command([*cli, "locate", "NODE_ID"])}
    for key in ("phase", "ticket_id", "payload_kind", "output_schema", "mode", "lineage_id", "parent_node_id"):
        if task.get(key) is not None:
            spec[key] = task[key]
    spec["round"] = task["round_number"]
    if task.get("node"):
        spec["node_id"] = task["node"]
    if request["focus"]["lineage_id"]:
        spec["lineage_id"] = request["focus"]["lineage_id"]
    if request["ticket"].get("parent_node_id"):
        spec["parent_node_id"] = request["ticket"]["parent_node_id"]
    if role == "analyze":
        spec["validate_command"] = shell_command([*cli, "check-analysis", "--ref", ref, "PATH_TO_DRAFT_JSON"])
    if role == "searcher":
        spec["mode"] = task["phase"]
    if role == "idea" or role in authors:
        # Pending requests keep the profile name they were issued with.
        profile = request.get("campaign_profile") or request["stage_profile"]
        spec["implementation_scope"] = profile["implementation_scope"]
    if role in authors:
        spec["worktree"] = request["focus"]["artifacts"]["worktree"]
    return {"kind": "agent", "role": role, "phase": task["phase"], "ticket_id": task["ticket_id"],
            "id": uid, "task_spec": spec, "request_path": str(existing), "response_path": str(response)}


def advance(campaign):
    """Apply ready responses, preserving each original JSON, until new work is required."""
    from src.agent_outputs import apply_response, next_roles
    performed = []
    directory = campaign.directory
    (directory / "work" / "responses").mkdir(parents=True, exist_ok=True)
    with file_lock(directory / ".advance.lock"):
        while True:
            work = []
            for task in next_roles(campaign):
                role, phase, node = task["role"], task["phase"], task.get("node")
                if role == "human":
                    work.append({"kind": "human", **task})
                    continue
                if role == "evaluator":
                    args = [sys.executable, str(ROOT / "spiral.py"), directory.name, "--runs-dir",
                            str(directory.parent), "evaluate", node]
                    if phase in {"smoke", "confirm", "heldout"}:
                        args.append("--" + phase)
                    work.append({"kind": "slot", "id": f"{phase}-{node}", "step": phase, "node": node,
                                 "argv": args, "commands": [shell_command(args)]})
                    continue
                item = dispatch(campaign, task)
                response = Path(item["task_spec"]["response_path"])
                if response.is_file():
                    try:
                        payload = json.loads(response.read_text(encoding="utf-8-sig"))
                        issued = _pinned_request(directory, item["task_spec"]["ref"])
                        apply_response(campaign, role, phase, node, task["round_number"], payload,
                                       issued_request=issued)
                    except (WorkflowError, ValueError) as exc:
                        item["rejection"] = str(exc)
                    else:
                        performed.append(item["id"])
                        break  # An accepted response can change another slot's eligibility.
                work.append(item)
            else:
                state = campaign.read()
                status = "work" if any(w["kind"] != "human" for w in work) else "human" if work else "complete"
                if not work and campaign.status()["phase"] == "failed":
                    status = "blocked"
                return {"status": status, "run_tag": directory.name, "round": len(state["rounds"]),
                        "performed": performed, "work": work}


def shell_command(argv):
    """Render the same argv for the campaign operator's shell."""
    import shlex
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def installed_libraries(python):
    """Read the versions actually importable in this interpreter's environment."""
    probe = (
        "import importlib.metadata as m,json,sys; "
        "print(json.dumps({'python':sys.version.split()[0], 'packages':"
        "{p.metadata['Name'].lower():p.version for p in m.distributions() if p.metadata['Name']}}))"
    )
    result = subprocess.run([python, "-I", "-c", probe], capture_output=True, text=True)
    if result.returncode:
        raise WorkflowError(f"Cannot inspect the library environment at {python}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def check_environment(directory, python, data):
    """Pin shared libraries, benchmark implementation and prepared corpus across formal scores."""
    from src.evaluator.optimizer_process import check_interpreter
    check_interpreter(python)
    dependencies = subprocess.run([sys.executable, "-I", "-c", "import poli, tdc, rdkit, numpy"],
                                  text=True, capture_output=True)
    if dependencies.returncode:
        raise WorkflowError(f"Evaluator libraries are unavailable. {dependencies.stderr.strip()}")
    if not outputs_are_current(data, GUACAMOL_TRAIN_MD5, 10):
        raise WorkflowError("Prepare the benchmark corpus with python -m src.evaluator.prepare")
    initial = json.loads((data / "initial_smiles.json").read_text(encoding="utf-8"))
    with (data / "guacamol_v1_train.smiles").open(encoding="utf-8") as corpus:
        if initial.get("smiles") != [corpus.readline().strip() for _ in range(10)]:
            raise WorkflowError("Initial observations differ from the first ten prepared molecules")
    optimizer = installed_libraries(python)
    if {"pytdc", "poli-core", "tdc", "poli"} & optimizer["packages"].keys():
        raise WorkflowError("The optimizer interpreter must be separate from the benchmark oracle")
    inputs = [ROOT / "data/benchmark_tasks.json", ROOT / "data/heldout_tasks.json", ROOT / "data/oracle/drd2_current.pkl",
              *sorted((ROOT / "src/evaluator").glob("*.py"))]
    runtime = {"optimizer": optimizer, "evaluator": installed_libraries(sys.executable),
               "corpus": json.loads((data / "manifest.json").read_text())["canonical_corpus_sha256"],
               "benchmark": {p.name: file_digest(p, "sha256") for p in inputs}}
    path = directory / "private" / "runtime.json"
    with file_lock(path.with_suffix(".lock")):
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8")) != runtime:
                raise WorkflowError("Libraries, evaluator or corpus changed since the first formal evaluation")
        else:
            write_json(path, runtime)


def run_seed(source, digest, python, data, output, seed, settings, mode):
    """Publish a complete result directory once. Interrupted and retryable runs retain their logs."""
    smoke = mode == "smoke"
    suite = HELDOUT_SUITE if mode == "heldout" else STANDARD_BENCHMARK_SUITE
    batch_size = 10 if mode == "heldout" else settings["suggestion_batch_size"]
    attempt = output
    returncode = 0
    if not output.exists():
        output.parent.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=output.parent))
        with tempfile.TemporaryDirectory() as work:
            frozen = Path(work) / "optimize.py"
            shutil.copyfile(source, frozen)
            if hashlib.sha256(frozen.read_bytes()).hexdigest() != digest:
                raise WorkflowError("Submitted optimizer changed before evaluation")
            command = [sys.executable, "-m", "src.evaluator.evaluate", "--optimizer", str(frozen),
                       "--optimizer-python", str(python), "--output-dir", str(attempt),
                       "--data-dir", str(data), "--seed", str(seed), "--device", "cpu" if smoke else "cuda",
                       "--suggestion-batch-size", str(batch_size),
                       "--task-timeout-seconds", str(settings["task_timeout_seconds"])]
            if mode == "heldout":
                command.extend(["--config", str(ROOT / "data/heldout_tasks.json")])
            if smoke:
                command.append("--smoke")
            with (attempt / "run.log").open("w", encoding="utf-8") as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
        returncode = result.returncode
        if not (attempt / "summary.json").is_file():
            raise WorkflowError(f"Evaluator exited {returncode} before writing a result. See {attempt}")
        write_json(attempt / "source.json", {"sha256": digest})
    summary = json.loads((attempt / "summary.json").read_text(encoding="utf-8"))
    validate_candidate_evaluation_payload(summary)
    if summary["status"] == "retryable" or (returncode and summary["status"] == "ok"):
        raise WorkflowError(f"Evaluation needs a retry. See {attempt}")
    expected_budget = 10 + batch_size if smoke else 300
    if (json.loads((attempt / "source.json").read_text())["sha256"] != digest
            or summary["suite"] != suite or summary["seed"] != seed
            or summary["budget_per_task"] != expected_budget or summary["initial_evaluations"] != 10
            or summary["suggestion_batch_size"] != batch_size
            or (summary["status"] == "ok" and summary["standard"] != (not smoke))):
        raise WorkflowError(f"Result does not match the frozen experiment: {attempt}")
    if attempt != output:
        attempt.rename(output)
    return summary


def evaluate(campaign, directory, args):
    """Run one node's pending replicas inside one Slurm GPU step, or a local CPU smoke test."""
    smoke = args.mode == "smoke"
    confirm = args.mode == "confirm"
    heldout = args.mode == "heldout"
    state = campaign.read()
    settings = state["settings"]
    if args.node not in state["nodes"]:
        raise WorkflowError(f"Unknown node: {args.node}")
    node = state["nodes"][args.node]
    if not node.get("code_hash"):
        raise WorkflowError("Bind the implementation receipt before evaluating the optimizer")
    if not smoke and not node.get("smoke_passed"):
        raise WorkflowError("Complete smoke with this frozen optimizer before the seed panel")
    data = args.data_dir.absolute()
    default_python = ROOT / ".optimizer-venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if smoke and not default_python.is_file():
        default_python = Path(sys.executable)
    python = (args.candidate_python or default_python).absolute()
    if not smoke:
        panel = campaign.evaluation(args.node, confirmation=confirm, heldout=heldout)
        pending = len(panel["seeds"]) - len(panel["completed"])
        if pending == 0:
            print("This panel is complete.")
            return 0
    if not python.is_file():
        raise WorkflowError(f"Missing optimizer interpreter {python}. Use --optimizer-python.")
    if not smoke and not args.in_step:
        if not os.environ.get("SLURM_JOB_ID"):
            raise WorkflowError("Formal evaluation needs a Slurm GPU allocation")
        waves = math.ceil(pending / settings["slot_seed_concurrency"])
        tasks_per_seed = len(HELDOUT_OBJECTIVES if heldout else BENCHMARK_OBJECTIVES)
        minutes = math.ceil(waves * (3600 + tasks_per_seed * settings["task_timeout_seconds"] + 900) / 60)
        command = ["srun", "--exclusive", "--exact", "--nodes=1", "--ntasks=1", "--gres=gpu:1",
                   f"--time={minutes}",
                   f"--cpus-per-task={settings['slot_cpu_cores']}", f"--mem={settings['slot_memory_mb']}M",
                   sys.executable, str(ROOT / "spiral.py"), directory.name, "--runs-dir", str(directory.parent),
                   "evaluate", args.node, "--in-step", "--optimizer-python", str(python), "--data-dir", str(data)]
        if heldout or confirm:
            command.append("--" + args.mode)
        return subprocess.run(command, cwd=ROOT).returncode
    with file_lock(directory / "private" / f"{args.node}.lock", blocking=False):
        panel = campaign.evaluation(args.node, confirmation=confirm, heldout=heldout)
        seeds = panel["seeds"][:1] if smoke else [s for s in panel["seeds"] if s not in panel["completed"]]
        if not seeds:
            print("This panel is complete.")
            return 0
        if not smoke:
            if not os.environ.get("SLURM_STEP_ID", "").isdigit():
                raise WorkflowError("Formal evaluation needs a numbered srun step")
            check_environment(directory, python, data)
        node_dir = panel["source"].parent

        def one_seed(seed):
            if smoke:
                parent = node_dir / "smoke"
                parent.mkdir(exist_ok=True)
                output = Path(tempfile.mkdtemp(dir=parent)) / "result"
            elif heldout:
                output = directory / "private" / "heldout" / args.node / f"seed-{seed}"
            elif confirm:
                output = directory / "private" / "confirmation" / f"replica-{panel['seeds'].index(seed)}"
            else:
                output = node_dir / "search" / f"seed-{seed}"
            summary = run_seed(panel["source"], panel["code_hash"], python, data, output,
                               seed, settings, args.mode)
            return summary, output

        # Join the whole panel before Analyze or Debug can freeze its evidence.
        with ThreadPoolExecutor(max_workers=min(len(seeds), settings["slot_seed_concurrency"])) as workers:
            jobs = {seed: workers.submit(one_seed, seed) for seed in seeds}
        failed = []
        retry = []
        heldout_replicas = []
        for seed, job in jobs.items():
            try:
                summary, output = job.result()
            except (OSError, ValueError) as exc:
                retry.append(str(exc))
                continue
            print(f"{args.node} {summary['status']} ({summary['total_oracle_evaluations']} calls) {output}")
            if heldout:
                heldout_replicas.append(summary)
            elif summary["status"] != "ok":
                failed.append(output)
            elif smoke:
                campaign.pass_smoke(args.node, panel["code_hash"])
            else:
                scores = [task["final_top1"] for task in summary["tasks"]]
                campaign.record(args.node, seed, panel["code_hash"], scores, confirmation=confirm)
        # Retry unfinished infrastructure work first. Settled results are reused on retry.
        if retry:
            raise WorkflowError("\n".join(retry))
        if heldout:
            campaign.finish_heldout(args.node, panel["code_hash"], heldout_replicas)
        elif failed:
            campaign.fail(args.node, "Optimizer failed the evaluation protocol",
                          confirmation=confirm, evidence_dir=failed[0])
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
