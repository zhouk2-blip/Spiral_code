"""SPIRAL's research record. Read Campaign's methods in workflow order."""
from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path
from statistics import mean

from src.evaluator.evaluation_contract import HELDOUT_OBJECTIVES, HELDOUT_SUITE


HELDOUT_SEEDS = tuple(range(8))


class WorkflowError(ValueError):
    """The requested action conflicts with the recorded experiment."""


def require(condition, message):
    if not condition:
        raise WorkflowError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def unique_texts(values):
    return (isinstance(values, list) and bool(values) and all(map(nonempty, values))
            and len({" ".join(v.casefold().split()) for v in values}) == len(values))


@contextmanager
def file_lock(path: Path, *, blocking=True):
    """Serialize writers to a record or evaluation. The OS releases locks on exit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            import time
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if not blocking:
                        raise WorkflowError(f"Already running: {path.name}") from exc
                    time.sleep(0.1)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError as exc:
                raise WorkflowError(f"Already running: {path.name}") from exc
        yield


def write_bytes(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path, record):
    write_bytes(path, (json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def checked_node(state, node_id):
    require(isinstance(node_id, str) and node_id in state["nodes"], f"Unknown node: {node_id}")
    return state["nodes"][node_id]


def settled(node):
    return "mean" in node or "failure" in node


def pending_round(state):
    rounds = state["rounds"]
    return rounds[-1] if rounds and "curation" not in rounds[-1] else None


def closed_for_selection(state):
    nodes = state["nodes"]
    return (bool(nodes) and not pending_round(state) and all(settled(n) for n in nodes.values())
            and "root_curation" in state)


def remaining(state, node_id):
    uses = sum(r["parent"] == node_id for r in state["rounds"])
    return state["settings"]["max_parent_rounds"] - uses


def heldout_leader(state):
    """Decide whether a curated five-round checkpoint has a new leader.

    Input:
        state: Campaign record with complete search means and prior checkpoints.
    Output:
        The frozen node ID to test, or None when no evaluation is due.
    """
    number = len(state["rounds"])
    if not number or number % 5 or state["confirmation"] or not closed_for_selection(state):
        return None
    measured = (n for n in state["nodes"].values() if "mean" in n)
    best = max(measured, key=lambda n: n["mean"], default=None)
    tested = state.get("heldout_checks", {})
    if best and best["id"] not in tested and all(best["mean"] > r["search_mean"] for r in tested.values()):
        return best["id"]
    return None


class Campaign:
    """Persist one campaign. Only the Evaluator reads the private confirmation panel."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.path = self.directory / "campaign.json"
        self.hidden_seeds = self.directory / "private" / "confirmation-seeds.json"
        self.lock = self.directory / ".campaign.lock"

    def read(self):
        """Return the current research record, including completed Search evaluations."""
        require(self.path.is_file(), f"No campaign at {self.directory}")
        state = json.loads(self.path.read_text(encoding="utf-8"))
        if not state.get("agent_workflow"):
            require(not (state["nodes"] or state["rounds"] or state["confirmation"]),
                    "Historical manual campaign. View the dashboard or resume in its original checkout.")
            # A pristine archive from an earlier init can still start with Idea.
            state.update(agent_workflow=True, agent_run_tag=self.directory.name, agent_responses={})
        return state

    @contextmanager
    def _edit(self):
        with file_lock(self.lock):
            state = self.read()
            yield state
            write_json(self.path, state)

    def init(self, settings):
        """Freeze the research question, Search settings and disjoint hidden panel."""
        public = dict(settings)
        require(nonempty(public.get("research_question")), "Set a research_question")
        choose_hidden = "confirmation_seeds" not in public
        hidden = public.pop("confirmation_seeds", None)
        search = public.get("search_seeds")
        for panel in ([search] if choose_hidden else [search, hidden]):
            require(isinstance(panel, list) and panel and all(type(s) is int and s >= 0 for s in panel)
                    and len(set(panel)) == len(panel), "Each seed panel needs distinct nonnegative integers")
        if not choose_hidden:
            require(set(search).isdisjoint(hidden), "Search and confirmation panels overlap")
        defaults = {"lineages": 1, "slots": 1,
                    "max_parent_rounds": 3, "suggestion_batch_size": 10,
                    "task_timeout_seconds": 3600, "slot_cpu_cores": 6, "slot_memory_mb": 16000,
                    "slot_seed_concurrency": 3}
        unknown = public.keys() - defaults.keys() - {"research_question", "search_seeds"}
        require(not unknown, f"Unknown settings: {', '.join(sorted(unknown))}. See config/campaign_settings.example.json")
        for field, default in defaults.items():
            public.setdefault(field, default)
            require(type(public[field]) is int and public[field] > 0, f"{field} must be a positive integer")
        claim = {"parent": None, "claim": public["research_question"], "evidence": []}
        with file_lock(self.lock):
            if self.path.exists():
                stored_panel = self._panel()
                require(self.read()["settings"] == public and (choose_hidden or stored_panel == hidden),
                        "Campaign already has different settings")
                return
            require(not (self.directory / "policy").exists(), "This directory contains a historical campaign")
            (self.directory / "work").mkdir(exist_ok=True)
            if choose_hidden:
                hidden = []
                while len(hidden) < 3:
                    seed = secrets.randbelow(2**31)
                    if seed not in search and seed not in hidden:
                        hidden.append(seed)
            write_json(self.hidden_seeds, hidden)
            write_json(self.path, {"settings": public, "nodes": {}, "rounds": [],
                                   "claims": {"root": claim}, "confirmation": None, "agent_workflow": True,
                                   "agent_run_tag": self.directory.name, "agent_responses": {}})

    def _panel(self):
        return json.loads(self.hidden_seeds.read_text(encoding="utf-8"))

    def _source(self, node):
        path = self.directory / "nodes" / node["id"] / "optimize.py"
        require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == node.get("code_hash"),
                f"Frozen optimize.py is missing or changed for {node['id']}")
        return path

    def evaluation(self, node, confirmation=False, *, heldout=False):
        """Return the verified source and outstanding seed information to the trusted runner."""
        state = self.read()
        n = checked_node(state, node)
        source = self._source(n)
        final = state["confirmation"]
        if heldout:
            done = node in state.get("heldout_checks", {})
            require(done or heldout_leader(state) == node, "No held-out checkpoint is due for this node")
            seeds = HELDOUT_SEEDS
            completed = seeds if done else []
        elif confirmation:
            require(final and final["node"] == node and final["status"] != "failed",
                    "Confirmation requires the nominated optimizer")
            seeds = self._panel()
            completed = [seeds[int(index)] for index in final["results"]]
        else:
            require(not final and "failure" not in n, "Search evaluation is closed")
            seeds = state["settings"]["search_seeds"]
            completed = [int(seed) for seed in n["search"]]
        return {"source": source, "code_hash": n["code_hash"], "seeds": seeds, "completed": completed}

    def finish_heldout(self, node, code_hash, replicas):
        """Publish the held-out panel and release the next Searcher selection.

        Input:
            node, code_hash: The scheduled leader and its frozen source digest.
            replicas: Validated evaluator results for all eight held-out seeds.
        Output:
            A private score summary and a campaign marker recording the tested search mean.
        """
        with self._edit() as state:
            n = checked_node(state, node)
            self._source(n)
            require(code_hash == n["code_hash"], "Held-out evaluation used different source")
            tested = state.setdefault("heldout_checks", {})
            if node in tested:
                return
            require(heldout_leader(state) == node, "No held-out checkpoint is due for this node")
            require(sorted(r["seed"] for r in replicas) == list(HELDOUT_SEEDS)
                    and all(r["suite"] == HELDOUT_SUITE and r["status"] in ("ok", "buggy") for r in replicas),
                    "Settle every held-out replica before publishing the checkpoint")
            checkpoint = {"round": len(state["rounds"]), "search_mean": n["mean"]}
            failed = [r["seed"] for r in replicas if r["status"] != "ok"]
            tasks = {}
            for name in HELDOUT_OBJECTIVES:
                scores = [t["final_top1"] for r in replicas for t in r["tasks"]
                          if t["task"] == name and t["status"] == "ok"]
                tasks[name] = {"mean": mean(scores) if scores else None, "seeds_scored": len(scores)}
            report = {**checkpoint, "node": node, "code_hash": code_hash, "suite": HELDOUT_SUITE,
                      "tasks": tasks, "failed_seeds": failed,
                      "mean": None if failed else mean(r["val_score"] for r in replicas)}
            write_json(self.directory / "private" / "heldout" / node / "summary.json", report)
            tested[node] = checkpoint

    def pass_smoke(self, node, code_hash):
        """Qualify exactly the frozen optimizer that passed the unscored smoke run."""
        with self._edit() as state:
            n = checked_node(state, node)
            self._source(n)
            require(not state["confirmation"] and not settled(n) and code_hash == n["code_hash"],
                    "Smoke must match the current submitted source")
            n["smoke_passed"] = code_hash

    def _freeze_evidence(self, node, seeds):
        from src.agent_inputs import panel_evidence
        node["evaluation_evidence"] = panel_evidence(self.directory.resolve(), node, seeds)

    def record(self, node, seed, code_hash, scores, confirmation=False):
        """Record one validated replica; only a full panel yields a research score."""
        require(type(seed) is int and isinstance(scores, list) and len(scores) == 5 and
                all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in scores),
                "Expected five finite final Top-1 scores in [0, 1]")
        with self._edit() as state:
            n = checked_node(state, node)
            self._source(n)
            require(code_hash == n["code_hash"], "Evaluation used different source")
            final = state["confirmation"]
            if confirmation:
                require(final and final["node"] == node and final["code_hash"] == code_hash,
                        "Only the nominated version can be confirmed")
                target, seeds = final, self._panel()
                require(seed in seeds, "Seed is outside confirmation panel")
                results, key = final["results"], str(seeds.index(seed))
            else:
                target, seeds = n, state["settings"]["search_seeds"]
                require(n.get("smoke_passed") == code_hash,
                        "Complete the optimizer smoke before scoring")
                require(seed in seeds, "Seed is outside Search panel")
                results, key = n["search"], str(seed)
            if key in results:
                require(results[key] == scores, "Conflicting result for a completed seed")
                return
            require((final["status"] == "pending" if confirmation else not final) and "failure" not in target,
                    "Evaluation is closed")
            results[key] = scores
            if len(results) == len(seeds):
                target["scores"] = [mean(values) for values in zip(*results.values())]
                target["mean"] = mean(target["scores"])
                if confirmation:
                    final["status"] = "complete"
                else:
                    self._freeze_evidence(n, seeds)

    def fail(self, node, reason, confirmation=False, *, evidence_dir=None):
        """Close a deterministic execution failure. Infrastructure retries keep their place."""
        require(nonempty(reason), "Supply the failure reason")
        with self._edit() as state:
            n = checked_node(state, node)
            target = state["confirmation"] if confirmation else n
            require(target and (not confirmation or target["node"] == node), "Wrong confirmation node")
            if "failure" in target:
                require(target["failure"] == reason, "A different failure is already recorded")
                return
            require("code_hash" in n and not settled(target) and (confirmation or not state["confirmation"]),
                    "Only a submitted, pending evaluation can fail")
            target["failure"] = reason
            if evidence_dir is not None:
                directory = Path(evidence_dir)
                require(not directory.is_absolute() or directory.is_relative_to(self.directory.absolute()),
                        "Failure evidence must be inside this campaign")
                directory = (self.directory / directory).resolve()
                require(directory.is_dir() and directory.is_relative_to(self.directory.resolve()),
                        "Failure evidence must be an existing directory inside this campaign")
                target["failure_evidence"] = directory.relative_to(self.directory.resolve()).as_posix()
            if confirmation:
                target["status"] = "failed"
            else:
                from src.agent_outputs import start_recovery
                self._freeze_evidence(n, state["settings"]["search_seeds"])
                start_recovery(self, state, n)

    def nominate(self, node):
        """Freeze a human-selected measured optimizer at a closed-round boundary."""
        with self._edit() as state:
            n = checked_node(state, node)
            if state["confirmation"]:
                require(state["confirmation"]["node"] == node, "The nomination is frozen")
                return
            require(closed_for_selection(state) and "mean" in n, "Nominate a measured node after Curate")
            require(heldout_leader(state) is None, "Finish the held-out checkpoint before nomination")
            self._source(n)
            state["confirmation"] = {"node": node, "code_hash": n["code_hash"], "status": "pending", "results": {}}

    def status(self):
        """Describe actionable work and its research evidence using anonymous objective order."""
        state = self.read()
        from src.agent_outputs import _ready
        work = _ready(state)
        final = state["confirmation"]
        if final:
            phase = {"pending": "confirmation", "failed": "failed", "complete": "complete"}[final["status"]]
        elif not work:
            phase = "failed"
        elif work[0]["role"] == "idea":
            phase = "ideas"
        elif work[0]["phase"] == "heldout":
            phase = "heldout"
        elif work[0]["phase"] in ("parent_selection", "nominate"):
            phase = "search"
        else:
            phase = "round" if state["rounds"] else "roots"
        return {"phase": phase, "work": work}
