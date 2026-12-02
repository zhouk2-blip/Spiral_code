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
            and (not state.get("agent_workflow") or "root_curation" in state))


def remaining(state, node_id):
    uses = sum(r["parent"] == node_id for r in state["rounds"])
    return state["settings"]["max_parent_rounds"] - uses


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
        return json.loads(self.path.read_text(encoding="utf-8"))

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
                                   "claims": {"root": claim}, "confirmation": None})

    def _panel(self):
        return json.loads(self.hidden_seeds.read_text(encoding="utf-8"))

    def _source(self, node):
        path = self.directory / "nodes" / node["id"] / "optimize.py"
        require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == node.get("code_hash"),
                f"Frozen optimize.py is missing or changed for {node['id']}")
        return path

    def ideas(self, designs):
        """Register all distinct lineage designs before Draft writes the roots."""
        with self._edit() as state:
            require(isinstance(designs, list) and len(designs) == state["settings"]["lineages"]
                    and all(isinstance(d, dict) and nonempty(d.get("hypothesis")) for d in designs)
                    and unique_texts([d.get("name") for d in designs]), "Provide one named design and hypothesis per lineage")
            for i, design in enumerate(designs, 1):
                node_id = f"L{i:02}"
                idea = {key: design[key] for key in ("name", "hypothesis", "design", "sources") if key in design}
                if node_id in state["nodes"]:
                    require(state["nodes"][node_id]["idea"] == idea, "A registered idea cannot change")
                    continue
                state["nodes"][node_id] = {"id": node_id, "lineage": node_id, "parent": None,
                                           "question": idea["name"], "idea": idea,
                                           "hypothesis": idea["hypothesis"], "search": {}}
                state["claims"][node_id] = {"parent": "root", "claim": idea["hypothesis"], "evidence": []}
                (self.directory / "work" / node_id).mkdir(parents=True, exist_ok=True)

    def select(self, round_number, parent, strategy, rationale, evidence, questions):
        """Open one numbered round. Exact replay spends no additional Parent allowance."""
        with self._edit() as state:
            require(type(round_number) is int and round_number > 0, "Use a positive round number")
            proposed = {"number": round_number, "parent": parent, "strategy": strategy,
                        "rationale": rationale, "evidence": evidence, "questions": questions}
            if round_number <= len(state["rounds"]):
                existing = state["rounds"][round_number - 1]
                require(all(existing[k] == v for k, v in proposed.items()), "Round already has a different selection")
                return
            p = checked_node(state, parent)
            require(not state["confirmation"] and closed_for_selection(state), "Selection needs a closed round and settled roots")
            require(round_number == len(state["rounds"]) + 1, "Use the next round number")
            require("mean" in p and remaining(state, parent) > 0, "Select a measured Parent with rounds remaining")
            require(strategy in ("explore", "exploit") and nonempty(rationale), "Provide explore/exploit and a rationale")
            require(unique_texts(evidence) and all(n in state["nodes"] and "mean" in state["nodes"][n] for n in evidence),
                    "Cite measured node evidence")
            require(unique_texts(questions) and len(questions) == state["settings"]["slots"],
                    "Provide a distinct sibling question for each slot")
            last_parent = state["rounds"][-1]["parent"] if state["rounds"] else None
            if last_parent is None:
                move = "open"
            elif p["lineage"] != state["nodes"][last_parent]["lineage"]:
                move = "switch_lineage"
            elif p["parent"] == last_parent:
                move = "deepen"
            else:
                move = "revisit"
            children = []
            for slot, question in enumerate(questions, 1):
                child = f"R{round_number:03}-{slot:02}"
                children.append(child)
                state["nodes"][child] = {"id": child, "lineage": p["lineage"], "parent": parent,
                                         "question": question, "search": {}}
            state["rounds"].append({**proposed, "move": move, "children": children})

    def intent(self, node, hypothesis, prediction, parent_claim=None):
        """Pre-register a Child's mechanism and prediction, then copy its Parent's source."""
        with self._edit() as state:
            n = checked_node(state, node)
            require(n["parent"] and nonempty(hypothesis) and nonempty(prediction), "A Child needs a hypothesis and prediction")
            parent_claim = parent_claim or n["parent"]
            if "prediction" in n:
                require((n["hypothesis"], n["prediction"], state["claims"][node]["parent"]) ==
                        (hypothesis, prediction, parent_claim), "Registered hypothesis cannot change")
                return
            require(not state["confirmation"] and pending_round(state) and node in pending_round(state)["children"],
                    "This Child has no open round")
            require(parent_claim in state["claims"], "Unknown parent claim")
            source = self._source(state["nodes"][n["parent"]])
            work = self.directory / "work" / node / "optimize.py"
            write_bytes(work, source.read_bytes())
            n.update(hypothesis=hypothesis, prediction=prediction)
            state["claims"][node] = {"parent": parent_claim, "claim": hypothesis, "evidence": []}

    def submit(self, node, source=None):
        """Archive the submitted optimize.py before any seed is scored."""
        with self._edit() as state:
            n = checked_node(state, node)
            require("hypothesis" in n, "Register the hypothesis and prediction before submitting source")
            path = Path(source) if source else self.directory / "work" / node / "optimize.py"
            require(path.is_file(), f"Missing optimizer source: {path}")
            content = path.read_bytes()
            require(bool(content.strip()), "optimize.py is empty")
            digest = hashlib.sha256(content).hexdigest()
            if "code_hash" in n:
                require(n["code_hash"] == digest, "Submitted source is already frozen")
                self._source(n)
                return
            require(not state["confirmation"] and not settled(n), "Node is closed")
            if n["parent"]:
                siblings = pending_round(state)["children"]
                require(all(state["nodes"][i].get("code_hash") != digest for i in [n["parent"], *siblings]),
                        "A Child must differ from its Parent and siblings")
            write_bytes(self.directory / "nodes" / node / "optimize.py", content)
            n["code_hash"] = digest

    def evaluation(self, node, confirmation=False):
        """Return the verified source and outstanding seed information to the trusted runner."""
        state = self.read()
        n = checked_node(state, node)
        source = self._source(n)
        final = state["confirmation"]
        if confirmation:
            require(final and final["node"] == node and final["status"] != "failed",
                    "Confirmation requires the nominated optimizer")
            seeds = self._panel()
            completed = [seeds[int(index)] for index in final["results"]]
        else:
            require(not final and "failure" not in n, "Search evaluation is closed")
            seeds = state["settings"]["search_seeds"]
            completed = [int(seed) for seed in n["search"]]
        return {"source": source, "code_hash": n["code_hash"], "seeds": seeds, "completed": completed}

    def pass_smoke(self, node, code_hash):
        """Qualify exactly the frozen optimizer that passed the unscored smoke run."""
        with self._edit() as state:
            n = checked_node(state, node)
            self._source(n)
            require(not state["confirmation"] and not settled(n) and code_hash == n["code_hash"],
                    "Smoke must match the current submitted source")
            n["smoke_passed"] = code_hash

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
                require(not state.get("agent_workflow") or n.get("smoke_passed") == code_hash,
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
            elif state.get("agent_workflow"):
                from src.agent_outputs import start_recovery
                start_recovery(self, state, n)

    def analyze(self, node, activation, finding):
        """Attach the mechanism finding and paired task differences to the measured Child."""
        with self._edit() as state:
            n = checked_node(state, node)
            require(n["parent"] and "scores" in n, "Analyze a measured Child")
            require(nonempty(activation) and nonempty(finding), "Describe activation and the observed finding")
            p = state["nodes"][n["parent"]]
            analysis = {"activation": activation, "finding": finding, "mean_delta": n["mean"] - p["mean"],
                        "task_deltas": [c - a for c, a in zip(n["scores"], p["scores"])]}
            require(n.get("analysis", analysis) == analysis, "Analysis is already recorded")
            n["analysis"] = analysis

    def curate(self, round_number, claims, next_test):
        """Close a sibling round with evidence for individual claims and a proposed next test."""
        with self._edit() as state:
            require(type(round_number) is int and 1 <= round_number <= len(state["rounds"]), "Unknown round")
            r = state["rounds"][round_number - 1]
            curation = {"claims": claims, "next_test": next_test}
            if "curation" in r:
                require(r["curation"] == curation, "Round already has a different synthesis")
                return
            require(all("analysis" in state["nodes"][i] or "failure" in state["nodes"][i] for i in r["children"]),
                    "Analyze all measured siblings before Curate")
            require(nonempty(next_test) and isinstance(claims, list) and all(isinstance(c, dict) for c in claims),
                    "Supply evidence for each sibling and a next test")
            require(all(nonempty(c.get("node")) for c in claims)
                    and {c["node"] for c in claims} == set(r["children"]), "Cover each Child of this round")
            for entry in claims:
                child = entry["node"]
                claim = entry.get("claim", child)
                require(nonempty(claim) and claim in state["claims"] and nonempty(entry.get("finding"))
                        and entry.get("verdict") in ("support", "counterexample", "inconclusive"),
                        "Each finding needs a known claim and a verdict")
                require("failure" not in state["nodes"][child] or entry["verdict"] == "inconclusive",
                        "A failed evaluation has inconclusive evidence")
                state["claims"][claim]["evidence"].append(dict(entry))
            r["curation"] = curation

    def nominate(self, node):
        """Freeze a human-selected measured optimizer at a closed-round boundary."""
        with self._edit() as state:
            n = checked_node(state, node)
            if state["confirmation"]:
                require(state["confirmation"]["node"] == node, "The nomination is frozen")
                return
            require(closed_for_selection(state) and "mean" in n, "Nominate a measured node after Curate or root evaluation")
            self._source(n)
            state["confirmation"] = {"node": node, "code_hash": n["code_hash"], "status": "pending", "results": {}}

    def status(self):
        """Describe actionable work and its research evidence using anonymous objective order."""
        state = self.read()
        if state.get("agent_workflow"):
            from src.agent_outputs import _ready
            work = _ready(state)
            final = state["confirmation"]
            if final:
                phase = {"pending":"confirmation", "failed":"failed", "complete":"complete"}[final["status"]]
            elif not work:
                phase = "failed"
            elif work[0]["role"] == "idea":
                phase = "ideas"
            elif work[0]["phase"] in ("parent_selection", "nominate"):
                phase = "search"
            else:
                phase = "round" if state["rounds"] else "roots"
            return {"phase":phase, "work":work}
        nodes, final, settings = state["nodes"], state["confirmation"], state["settings"]
        if final:
            phase = {"pending": "confirmation", "complete": "complete", "failed": "failed"}[final["status"]]
            work = [{"role": "evaluator", "action": "confirm", "node": final["node"],
                     "command": f"evaluate {final['node']} --confirm"}] if phase == "confirmation" else []
            return {"phase": phase, "work": work, "node": final["node"], "mean": final.get("mean")}
        if not nodes:
            return {"phase": "ideas", "work": [{"role": "idea", "action": "ideas", "lineages": settings["lineages"],
                                                "research_question": settings["research_question"]}]}
        current = pending_round(state)
        active = current["children"] if current else [i for i, n in nodes.items() if not n["parent"]]
        work = []
        for i in active:
            n = nodes[i]
            p = n["parent"]
            item = {"node": i, "question": n["question"], "work_file": f"work/{i}/optimize.py"}
            if p:
                claim_parent = state["claims"].get(i, {}).get("parent", p)
                item.update(parent=p, parent_source=f"nodes/{p}/optimize.py", parent_claim=state["claims"][claim_parent],
                            rationale=current["rationale"], parent_scores=nodes[p]["scores"],
                            parent_evidence_dir=f"nodes/{p}/evidence")
            if "failure" in n:
                continue
            if "hypothesis" not in n:
                item.update(role="improve", action="intent")
            elif "code_hash" not in n:
                item.update(role="improve" if p else "draft", action="submit", hypothesis=n["hypothesis"])
                item.update({"prediction": n["prediction"]} if p else {"idea": n["idea"]})
            elif "mean" not in n:
                item.update(role="evaluator", action="evaluate")
            elif p and "analysis" not in n:
                item.update(role="analyze", action="analyze", hypothesis=n["hypothesis"], prediction=n["prediction"],
                            scores=n["scores"], source=f"nodes/{i}/optimize.py", evidence_dir=f"nodes/{i}/evidence")
            else:
                continue
            work.append(item)
        if work:
            return {"phase": "round" if current else "roots", "work": work}
        if current:
            evidence = {i: nodes[i].get("analysis") or {"failure": nodes[i]["failure"]} for i in active}
            return {"phase": "round", "work": [{"role": "curate", "action": "curate", "round": current["number"],
                                                "evidence": evidence, "claims": state["claims"]}]}
        parents = {i: {"parent": n["parent"], "lineage": n["lineage"], "question": n["question"],
                       "hypothesis": n["hypothesis"], "source": f"nodes/{i}/optimize.py",
                       "mean": n["mean"], "scores": n["scores"],
                       "finding": n.get("analysis"), "evidence_dir": f"nodes/{i}/evidence",
                       "rounds_remaining": remaining(state, i)} for i, n in nodes.items() if "mean" in n}
        if not parents:
            return {"phase": "failed", "work": [], "reason": "All roots failed evaluation"}
        if any(p["rounds_remaining"] for p in parents.values()):
            work.append({"role": "search_policy", "action": "select", "round": len(state["rounds"]) + 1,
                         "slots": settings["slots"], "parents": parents, "rounds": state["rounds"],
                         "claims": state["claims"]})
        work.append({"role": "human", "action": "nominate", "eligible": list(parents)})
        return {"phase": "search", "work": work}
