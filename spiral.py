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
    BENCHMARK_OBJECTIVES, STANDARD_BENCHMARK_SUITE, validate_candidate_evaluation_payload,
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
    for name, help_text in (
        ("ideas", "register the root designs for all lineages"),
        ("select", "select the Parent and register sibling questions for a round"),
        ("intent", "register one Child's hypothesis and predicted decision"),
        ("analyze", "interpret the measured mechanism against its Parent"),
        ("curate", "close a round with evidence and the next test"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("input", type=Path, help="role response as a JSON object")
    submit = commands.add_parser("submit", help="freeze one optimizer for evaluation")
    submit.add_argument("node")
    submit.add_argument("--source", type=Path, help="defaults to work/NODE/optimize.py in the campaign")
    evaluate = commands.add_parser("evaluate", help="run outstanding seeds and record the results")
    evaluate.add_argument("node")
    mode = evaluate.add_mutually_exclusive_group()
    mode.add_argument("--smoke", action="store_true", help="check one feedback batch locally")
    mode.add_argument("--confirm", action="store_true", help="evaluate the frozen human nomination")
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
        elif args.command == "submit":
            if campaign.read().get("agent_workflow"):
                raise WorkflowError("Use the apply phase and its implementation receipt to submit this source.")
            campaign.submit(args.node, args.source or directory / "work" / args.node / "optimize.py")
        elif args.command == "nominate":
            campaign.nominate(args.node)
        elif args.command == "evaluate":
            return evaluate(campaign, directory, args)
        elif args.command != "status":
            if campaign.read().get("agent_workflow"):
                raise WorkflowError("Use advance to bind the response from the original role.")
            actions = {"ideas": campaign.ideas, "select": campaign.select, "intent": campaign.intent,
                       "analyze": campaign.analyze, "curate": campaign.curate}
            response = json.loads(args.input.read_text(encoding="utf-8-sig"))
            if not isinstance(response, dict):
                raise WorkflowError("a role response must be a JSON object")
            actions[args.command](**response)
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
    response = directory / "work" / "responses" / (uid + ".json")
    requests = directory / "requests"
    existing = next(requests.glob(uid + "-*.json"), None)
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
    if role == "search_policy":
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
    from src.agent_outputs import apply_response, enable_agents, next_roles
    enable_agents(campaign)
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
                    if phase in {"smoke", "confirm"}:
                        args.append("--" + phase)
                    work.append({"kind": "slot", "id": f"{phase}-{node}", "step": phase, "node": node,
                                 "argv": args, "commands": [shell_command(args)]})
                    continue
                item = dispatch(campaign, task)
                response = Path(item["task_spec"]["response_path"])
                if response.is_file():
                    try:
                        payload = json.loads(response.read_text(encoding="utf-8-sig"))
                        context = (task_input(directory, item["task_spec"]["ref"], ["/context"])["/context"]
                                   if role == "analyze" else None)
                        apply_response(campaign, role, phase, node, task["round_number"], payload, context=context)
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
    inputs = [ROOT / "data/benchmark_tasks.json", ROOT / "data/oracle/drd2_current.pkl",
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


def publish_evidence(result_dir, evidence_dir):
    """Give Analyze each search task's decisions, feedback and diagnostic log under its anonymous label."""
    for offset, task in enumerate(BENCHMARK_OBJECTIVES):
        destination = evidence_dir / f"objective-{chr(65 + offset)}"
        destination.mkdir(parents=True, exist_ok=True)
        for name in ("decisions", "trajectories"):
            shutil.copyfile(result_dir / name / f"{task}.jsonl", destination / f"{name}.jsonl")
        log = result_dir / "logs" / f"{task}.log"
        if log.is_file():
            content = log.read_text(encoding="utf-8", errors="replace")
            for index, slug in enumerate(BENCHMARK_OBJECTIVES):
                content = content.replace(slug, f"objective-{chr(65 + index)}")
            (destination / "optimizer.log").write_text(content, encoding="utf-8")


def run_seed(source, digest, python, data, output, seed, settings, smoke):
    """Publish a complete result directory once. Interrupted and retryable runs retain their logs."""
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
                       "--suggestion-batch-size", str(settings["suggestion_batch_size"]),
                       "--task-timeout-seconds", str(settings["task_timeout_seconds"])]
            if smoke:
                command.append("--smoke")
            with (attempt / "run.log").open("w", encoding="utf-8") as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
        summary_file = attempt / "summary.json"
        if not summary_file.exists():
            raise WorkflowError(f"Evaluator exited {result.returncode} before writing a result. See {attempt}")
        summary = json.loads(summary_file.read_text(encoding="utf-8"))
        validate_candidate_evaluation_payload(summary)
        if summary["status"] == "retryable" or (result.returncode and summary["status"] == "ok"):
            raise WorkflowError(f"Evaluation needs a retry. See {attempt}")
        write_json(attempt / "source.json", {"sha256": digest})
        attempt.rename(output)
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    validate_candidate_evaluation_payload(summary)
    expected_budget = 10 + settings["suggestion_batch_size"] if smoke else 300
    if (json.loads((output / "source.json").read_text())["sha256"] != digest
            or summary["suite"] != STANDARD_BENCHMARK_SUITE or summary["seed"] != seed
            or summary["budget_per_task"] != expected_budget
            or summary["suggestion_batch_size"] != settings["suggestion_batch_size"]
            or (summary["status"] == "ok" and summary["standard"] != (not smoke))):
        raise WorkflowError(f"Result does not match the frozen experiment: {output}")
    return summary


def evaluate(campaign, directory, args):
    """Run one node's pending replicas inside one Slurm GPU step, or a local CPU smoke test."""
    state = campaign.read()
    settings = state["settings"]
    if args.node not in state["nodes"]:
        raise WorkflowError(f"Unknown node: {args.node}")
    if state.get("agent_workflow"):
        node = state["nodes"][args.node]
        if not node.get("code_hash"):
            raise WorkflowError("Bind the implementation receipt before evaluating the optimizer")
        if not args.smoke and not node.get("smoke_passed"):
            raise WorkflowError("Complete smoke with this frozen optimizer before the seed panel")
    data = args.data_dir.absolute()
    default_python = ROOT / ".optimizer-venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if args.smoke and not default_python.is_file():
        default_python = Path(sys.executable)
    python = (args.candidate_python or default_python).absolute()
    if not python.is_file():
        raise WorkflowError(f"Missing optimizer interpreter {python}. Use --optimizer-python.")
    if not args.smoke and not args.in_step:
        panel = campaign.evaluation(args.node, confirmation=args.confirm)
        if not os.environ.get("SLURM_JOB_ID"):
            raise WorkflowError("Formal evaluation needs a Slurm GPU allocation")
        pending = len(panel["seeds"]) - len(panel["completed"])
        if pending == 0:
            print("This panel is complete.")
            return 0
        waves = math.ceil(pending / settings["slot_seed_concurrency"])
        # One preparation and five objective timeouts per seed, plus launch/cleanup time.
        minutes = math.ceil(waves * (3600 + 5 * settings["task_timeout_seconds"] + 900) / 60)
        command = ["srun", "--exclusive", "--exact", "--nodes=1", "--ntasks=1", "--gres=gpu:1",
                   f"--time={minutes}",
                   f"--cpus-per-task={settings['slot_cpu_cores']}", f"--mem={settings['slot_memory_mb']}M",
                   sys.executable, str(ROOT / "spiral.py"), directory.name, "--runs-dir", str(directory.parent),
                   "evaluate", args.node, "--in-step", "--optimizer-python", str(python), "--data-dir", str(data)]
        if args.confirm:
            command.append("--confirm")
        return subprocess.run(command, cwd=ROOT).returncode
    with file_lock(directory / "private" / f"{args.node}.lock", blocking=False):
        if args.smoke:
            node = state["nodes"].get(args.node, {})
            if "hypothesis" not in node or state["confirmation"]:
                raise WorkflowError("Smoke needs an open research node with a registered design or intent")
            if "code_hash" in node:
                panel = campaign.evaluation(args.node)
            else:
                source = directory / "work" / args.node / "optimize.py"
                panel = {"source": source, "code_hash": file_digest(source, "sha256"),
                         "seeds": settings["search_seeds"], "completed": []}
        else:
            panel = campaign.evaluation(args.node, confirmation=args.confirm)
        seeds = [s for s in panel["seeds"] if s not in panel["completed"]]
        if args.smoke:
            seeds = panel["seeds"][:1]
        if not seeds:
            print("This panel is complete.")
            return 0
        if not args.smoke:
            if not os.environ.get("SLURM_STEP_ID", "").isdigit():
                raise WorkflowError("Formal evaluation needs a numbered srun step")
            check_environment(directory, python, data)
        node_dir = panel["source"].parent

        def one_seed(seed):
            if args.smoke:
                parent = node_dir / "smoke"
                parent.mkdir(exist_ok=True)
                output = Path(tempfile.mkdtemp(dir=parent)) / "result"
            elif args.confirm:
                output = directory / "private" / "confirmation" / f"replica-{panel['seeds'].index(seed)}"
            else:
                output = node_dir / "search" / f"seed-{seed}"
            summary = run_seed(panel["source"], panel["code_hash"], python, data, output,
                               seed, settings, args.smoke)
            if summary["status"] == "ok" and not (args.smoke or args.confirm or state.get("agent_workflow")):
                publish_evidence(output, node_dir / "evidence" / f"seed-{seed}")
            return seed, summary, output

        # Each child has one GPU. Its seeds can share that allocation.
        with ThreadPoolExecutor(max_workers=min(len(seeds), settings["slot_seed_concurrency"])) as workers:
            for seed, summary, output in workers.map(one_seed, seeds):
                print(f"{args.node} {summary['status']} ({summary['total_oracle_evaluations']} calls) {output}")
                if summary["status"] != "ok":
                    if state.get("agent_workflow") or not args.smoke:
                        campaign.fail(args.node, "Optimizer failed the evaluation protocol",
                                      confirmation=args.confirm, evidence_dir=output)
                    return 2
                if args.smoke and state.get("agent_workflow"):
                    campaign.pass_smoke(args.node, panel["code_hash"])
                if not args.smoke:
                    scores = [task["final_top1"] for task in summary["tasks"]]
                    campaign.record(args.node, seed, panel["code_hash"], scores, confirmation=args.confirm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
