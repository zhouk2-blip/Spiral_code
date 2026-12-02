"""Present the original SPIRAL research roles with their registered inputs and actual evidence."""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import shlex
from collections import defaultdict
from pathlib import Path
from statistics import fmean

from src.evaluator.evaluation_contract import BENCHMARK_OBJECTIVES
from src.workflow import WorkflowError, checked_node, remaining, write_bytes


OBJECTIVES = {task: f"objective-{chr(65+i)}" for i, task in enumerate(BENCHMARK_OBJECTIVES)}


def _label(text):
    """Remove actual task identifiers from filenames, structured fields and diagnostic prose."""
    for task, label in OBJECTIVES.items():
        text = text.replace(task, label)
    return text


def _view_hash(files, scope):
    digest = hashlib.sha256(scope.encode())
    for name, data in sorted(files.items()):
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def _public_files(directory, files, scope=""):
    """Publish an immutable, content-addressed view of selected files inside this campaign."""
    view = directory / "agent_views" / _view_hash(files, scope)
    for name, data in files.items():
        path = view / name
        if not path.is_file():
            write_bytes(path, data)
        elif path.read_bytes() != data:
            raise WorkflowError(f"Published agent evidence changed: {path}")
    return view


def _seed_view(directory, result, seed):
    """Expose only a Search or failed smoke result, using the original summary/log/trajectory roles."""
    files = {}
    for name in ("summary.json", "run.log", "candidate_prepare.log"):
        path = result / name
        if path.is_file():
            files[name] = _label(path.read_text(encoding="utf-8", errors="replace")).encode()
    for task, label in OBJECTIVES.items():
        for kind, suffix in (("trajectories", "jsonl"), ("decisions", "jsonl"), ("logs", "log")):
            path = result / kind / f"{task}.{suffix}"
            if path.is_file():
                files[f"{kind}/{label}.{suffix}"] = _label(path.read_text(encoding="utf-8", errors="replace")).encode()
    if not files:
        return None
    view = _public_files(directory, files, scope=f"evaluation-{seed}")
    # A failed smoke can run with the same numeric seed as Search without counting as a replica.
    execution_seed = seed if seed is not None else json.loads(files.get("summary.json", b"{}")).get("seed")
    return {"seed": seed, "execution_seed": execution_seed, "view": view.name, "files": sorted(files)}


def panel_evidence(directory, node, search_seeds):
    """Freeze a portable list of public files from each available Search or failed smoke run."""
    node_id = node["id"]
    archive = directory / "nodes" / node_id
    seeds = {}
    for seed in search_seeds:
        path = archive / "search" / f"seed-{seed}"
        if path.is_dir():
            seeds[path.resolve()] = seed
    failure = node.get("failure_evidence")
    if failure:
        path = (directory / failure).resolve()
        if not (path.is_relative_to(archive) or path.is_relative_to(directory / "work" / node_id)):
            raise WorkflowError("Failure evidence must be this node's Search or smoke result")
        seeds.setdefault(path, None)
    return [entry for path, seed in seeds.items() if (entry := _seed_view(directory, path, seed)) is not None]


def _evaluation_files(directory, entry):
    view = directory / "agent_views" / entry["view"]
    files = entry["files"]
    seed = entry["seed"]
    if _view_hash({name: (view / name).read_bytes() for name in files}, f"evaluation-{seed}") != entry["view"]:
        raise WorkflowError(f"Published agent evidence changed: {view}")
    return {"kind": "search" if seed is not None else "smoke", "execution_seed": entry["execution_seed"],
            "seed": seed, "directory": str(view), **{
        key: str(view / name) for key, name in
        (("summary", "summary.json"), ("run", "run.log"), ("prepare_log", "candidate_prepare.log")) if name in files},
        **{kind: [str(view / name) for name in files if name.startswith(kind + "/")]
           for kind in ("trajectories", "decisions", "logs")}}


def _artifacts(campaign, state, node_id):
    directory = campaign.directory.resolve()
    node = checked_node(state, node_id)
    source = None
    if node.get("code_hash"):
        source = campaign._source(node)
        data = source.read_bytes()
        view = _public_files(directory, {"optimize.py": _label(data.decode("utf-8-sig")).encode()
                                         if any(task.encode() in data for task in OBJECTIVES) else data})
        source = str(view / "optimize.py")
    evidence = node.get("evaluation_evidence")
    if evidence is None:  # Open experiments and older archives have no sealed file list.
        evidence = panel_evidence(directory, node, state["settings"]["search_seeds"])
    return {"source": source, "evaluations": [_evaluation_files(directory, entry) for entry in evidence]}


def _analysis_sources(directory, *views, diff=None):
    """Map every citable file to its frozen Search seed and anonymous task."""
    sources = {}

    def register(path, seed=None, objective=None):
        if path:
            sources[Path(path).relative_to(directory).as_posix()] = {"seed": seed, "objective": objective}

    register(diff)
    for view in filter(None, views):
        register(view["source"])
        for entry in view["evaluations"]:
            for key in ("summary", "run", "prepare_log"):
                register(entry.get(key), entry["seed"])
            for key in ("trajectories", "decisions", "logs"):
                for path in entry[key]:
                    register(path, entry["seed"], Path(path).stem)
    return sources


def _node_card(node):
    analysis = node.get("analysis_report") or {}
    return {"node_id": node["id"], "lineage_id": node["lineage"], "parent_id": node.get("parent"),
            "comparison_parent_id": node.get("comparison_parent", node.get("parent")),
            "original_node": node.get("original_node"), "failed_node": node.get("failed_node"),
            "code_hash": node.get("code_hash"), "hypothesis_ids": node.get("hypothesis_ids", []),
            "mean": node.get("mean"), "task_means": dict(zip(OBJECTIVES.values(), node.get("scores", []))),
            "failure": node.get("failure"), "mechanism_result": analysis.get("mechanism_result"),
            "finding_summary": analysis.get("finding_summary"),
            "observable_measurements": analysis.get("observable_measurements", []),
            "mechanism_signature": (node.get("research_intent") or {}).get("mechanism_signature")}


def locate(campaign, node):
    """Return role-safe source, per-seed files and the original scientific records for an experiment."""
    state = campaign.read()
    n = checked_node(state, node)
    result = {**_node_card(n), **_artifacts(campaign, state, node),
              **{key: n.get(key) for key in ("research_intent", "implementation_record", "analysis_report")}}
    return json.loads(_label(json.dumps(result, ensure_ascii=False)))


def _hypotheses(state, targets, scope):
    claims = state["claims"]
    paths = {}
    for ident, claim in claims.items():
        paths[ident] = {"parent_id": claim.get("parent_id", claim.get("parent")),
                        "question": claim.get("question", claim.get("claim")), "claim": claim,
                        "summary": (claim.get("summaries") or [None])[-1]}
    return {"targets": targets, "paths": paths, "round_scope": scope,
            "frontier": {k: [p["parent_id"], p["question"]] for k, p in paths.items()},
            "source_methods": {n["lineage"]: n["method_proposal"] for n in state["nodes"].values()
                               if n.get("method_proposal")}}


def _objective_readings(evals):
    """Measure the objective's resolving power from billed molecules, with the prompt's SMILES-text convention."""
    by_task = defaultdict(list)
    seeds = defaultdict(set)
    for entry in evals:
        for name in entry["trajectories"]:
            task = Path(name).stem
            for line in Path(name).read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                smiles = row.get("canonical_smiles") or row.get("smiles")
                if smiles and type(row.get("score")) in (int, float):
                    by_task[task].append((row["score"], row.get("evaluation", 0), smiles))
                    if entry["seed"] is not None:
                        seeds[task].add(entry["seed"])
    readings = []
    for task, rows in by_task.items():
        by_score = defaultdict(set)
        for score, _, smiles in rows:
            by_score[score].add(smiles)
        tied = {s: names for s, names in by_score.items() if len(names) > 1}
        halogens = re.compile("Cl|Br|F|I")
        identified = {s: names for s, names in tied.items() if len({halogens.sub("X", m) for m in names}) == 1}
        best = sorted(rows, key=lambda r: (-r[0], r[1]))[:50]
        top = [m for _, _, m in best]
        shared = max(by_score, key=lambda score: (len(by_score[score]), -score))
        readings.append({"task": task, "seeds": sorted(seeds[task]), "scored_molecules": len(rows),
            "distinct_molecules": len({m for _, _, m in rows}), "distinct_scores": len(by_score),
            "tied_scores": len(tied), "molecules_in_tied_scores": sum(map(len, tied.values())),
            "halogen_identified_tied_scores": len(identified),
            "halogen_identified_examples": [{"score": s, "smiles": sorted(identified[s])[:4]}
                                           for s in sorted(identified, reverse=True)[:3]],
            "most_shared_score": {"score": shared, "distinct_molecules": len(by_score[shared])},
            "best_set": {"molecules": len(top), "distinct_molecules": len(set(top)),
                         "distinct_skeletons": len({re.sub(r"\[[^\]]*\]|Cl|Br", "Q", m) for m in top}),
                         "distinct_halogen_identified": len({halogens.sub("X", m) for m in top}),
                         "score_span": round(best[0][0] - best[-1][0], 6)}})
    return {"tasks": readings, "tasks_without_trajectories": sorted(set(OBJECTIVES.values()) - by_task.keys())}


def _frontier(state):
    last = state["rounds"][-1]["parent"] if state["rounds"] else None
    cards = {}
    for key, n in state["nodes"].items():
        if n.get("mean") is None or not n.get("analysis_report"):
            continue
        move = "open" if last is None else "revisit"
        if last and n["lineage"] != state["nodes"][last]["lineage"]:
            move = "switch_lineage"
        elif last and n.get("parent") == last:
            move = "deepen"
        left = remaining(state, key)
        cards[key] = {**_node_card(n), "rounds_remaining": left,
                      "rounds_used": state["settings"]["max_parent_rounds"] - left, "move": move}
    return cards


def _comparison(node, parent, seeds):
    child_results = node.get("search", {})
    parent_results = parent.get("search", {})
    matched = sorted(set(child_results) & set(parent_results), key=int)
    deltas = {seed: fmean(child_results[seed]) - fmean(parent_results[seed]) for seed in matched}
    baseline_type = "no_parent"
    if parent:
        baseline_type = "code_parent" if node.get("parent") == parent["id"] else "comparison_parent"
    return {"baseline_type": baseline_type, "parent_id": parent.get("id"),
            "child_seeds": sorted(map(int, child_results)), "parent_seeds": sorted(map(int, parent_results)),
            "matched_seeds": list(map(int, matched)), "paired_complete": set(seeds) == set(map(int, matched)),
            "child_complete": set(seeds) == set(map(int, child_results)),
            "by_seed": deltas, "paired_mean_delta": fmean(deltas.values()) if deltas else None,
            "child_mean": node.get("mean"), "parent_mean": parent.get("mean"),
            "per_task_deltas": {s: {label: new-old for label,new,old in
                                    zip(OBJECTIVES.values(), child_results[s], parent_results[s])} for s in matched}}


def build_request(campaign, role, phase, node, round_number, run_tag):
    """Build exactly the active role request from the frozen design, previous bindings and Search evidence."""
    from src.agent_outputs import ablation_basis, claim_scope, idea_lineage, next_roles, round_nodes

    directory = campaign.directory.resolve()
    state = campaign.read()
    jobs = next_roles(campaign)
    job = next((j for j in jobs if (j["role"], j["phase"], j.get("node"), j["round_number"])
                == (role, phase, node, round_number)), None)
    if not job:
        raise WorkflowError(f"No current request for {role} {phase} {node} in round {round_number}")
    nodes, settings = state["nodes"], state["settings"]
    n = nodes.get(node, {})
    lineage = n.get("lineage") or (idea_lineage(state, node) if role == "idea" else None)
    current = next((r for r in state["rounds"] if r["number"] == round_number), {})
    parent = n.get("parent")
    p = nodes.get(parent, {})
    targets = n.get("hypothesis_ids", [])
    scope_nodes = round_nodes(state, round_number) if role == "curate" else []
    scope = claim_scope(state, scope_nodes) if scope_nodes else {}
    if role == "curate":
        targets = sorted(scope)
    elif role == "searcher":
        targets = [key for key in state["claims"] if key != "root"]
    methods = [{**r["method_proposal"], "lineage_id": r["lineage"]} for r in nodes.values()
               if r.get("method_proposal") and not r.get("parent")]
    proposal = next((m for m in methods if m["lineage_id"] == lineage), None)
    implementation_scope = {"files": ["optimize.py"], "libraries": "public libraries installed in the optimizer environment",
                            "external_models": False, "external_baseline_code": False}
    campaign_profile = {key: settings[key] for key in
                        ("lineages", "slots", "max_parent_rounds", "suggestion_batch_size", "task_timeout_seconds")}
    campaign_profile.update(oracle_budget_per_task=300, implementation_scope=implementation_scope)
    ticket = {"ticket_id": job.get("ticket_id"), "kind": role, "lineage_id": lineage,
              "round": round_number, "node_id": node, "parent_node_id": parent,
              "hypothesis_ids": targets, "question": n.get("question", settings["research_question"])}
    if role == "improve":
        selection = current["selection"]
        ticket.update({key: selection[key] for key in ("strategy", "rationale", "source_node_ids")})
        if "intervention_direction" in job:
            ticket["intervention_direction"] = job["intervention_direction"]
            if job["intervention_direction"] in ("remove", "validate"):
                ticket["ablation_basis"] = n.get("ablation_basis") or ablation_basis(n["question"], p, selection)
    cmd = f"python spiral.py {shlex.quote(run_tag)}"
    if directory.parent != Path("runs").resolve():
        cmd += f" --runs-dir {shlex.quote(directory.parent.as_posix())}"
    ctx = {"role": role, "round": round_number, "node_id": node,
           "hypotheses": _hypotheses(state, targets, scope),
           "catalog": {"locate": cmd + " locate NODE_ID"},
           "evidence_index": {"known_node_ids": [key for key, row in nodes.items() if row.get("code_hash")]},
           "suggestion_batch_size": settings["suggestion_batch_size"], "minimum_mean_effect": 0.0}
    focus = {"lineage_id": lineage, "global_objective": {"research_question": settings["research_question"]},
             "method_proposal": proposal, "parent": _node_card(p) if p else None}
    req = {**job, "ticket": ticket, "campaign_profile": campaign_profile, "context": ctx, "focus": focus,
           "output_schema_ref": f"schemas/research_protocol.schema.json#/$defs/{job['output_schema']}"}
    if role == "idea":
        ctx["bound_methods"] = methods
    elif role == "searcher":
        parents = _frontier(state)
        recent = [{**r["selection"], "round": r["number"], "move": r["move"],
                   "lineage_id": nodes[r["parent"]]["lineage"], "ticket_ids": r["children"]}
                  for r in state["rounds"][-4:]]
        ctx.update(mode="parent_selection", parents=parents, recent_selections=recent,
                   execution_slot_count=settings["slots"], max_parent_rounds=settings["max_parent_rounds"],
                   global_objective=focus["global_objective"])
        sample = next((k for k, c in parents.items() if c["rounds_remaining"] > 0), None)
        if sample:
            req["output_example"] = {"parent_node_id": sample, "strategy": "explore", "rationale": "Explain the choice here.",
                "source_node_ids": [sample], "positions": [{"question": f"State distinct question {i+1} here.",
                "intervention_direction": "modify", "hypothesis_ids": parents[sample]["hypothesis_ids"]} for i in range(settings["slots"])]}
    elif role == "curate":
        ctx.update(mode="round", new_observations=[{**_node_card(nodes[k]),
                   "analysis_report": nodes[k].get("analysis_report"), "research_intent": nodes[k].get("research_intent")}
                   for k in scope_nodes])
    else:
        work = directory / "work" / node
        before = _artifacts(campaign, state, parent) if p else {"source": None, "evaluations": []}
        artifacts = {"parent_source": before["source"], "parent_evaluations": before["evaluations"],
                     "parent_trajectories": [f for e in before["evaluations"] for f in e["trajectories"]]}
        if role != "analyze":
            artifacts.update(worktree=str(work), candidate_directory=str(work), candidate_source=str(work / "optimize.py"))
            ctx["implementation_scope"] = implementation_scope
        focus["artifacts"] = artifacts
        if role == "improve":
            peers = [nodes[k] for k in current.get("children", []) if k != node]
            focus["siblings"] = [_node_card(r) for r in nodes.values() if r.get("parent") == parent and r["id"] != node]
            ctx.update(sibling_questions={r["id"]: r["question"] for r in peers}, parent_intent=p.get("research_intent"),
                       round_designs=[{"ticket_id": r["id"], "design_ref": r["id"], "node_id": r["id"],
                                       "question": r["question"], "research_intent": r["research_intent"]}
                                      for r in peers if r.get("research_intent")])
        if phase == "apply":
            ctx["bound_intent"] = n.get("research_intent")
        if role == "debug":
            ctx.update(recovery_intent=n.get("research_intent") or p.get("research_intent"),
                       recovery_repair=n.get("recovery_repair"), failure=p.get("failure"))
            diagnostics = []
            for entry in before["evaluations"]:
                for path in [entry.get("run"), entry.get("prepare_log"), *entry["logs"]]:
                    if path:
                        with Path(path).open("rb") as stream:
                            stream.seek(max(0, Path(path).stat().st_size - 1200))
                            diagnostics.append({"path": path, "tail": stream.read().decode("utf-8", errors="replace")})
            ctx["failure_diagnostics"] = diagnostics
        if role == "analyze":
            own = _artifacts(campaign, state, node)
            evaluations = own["evaluations"]
            trajectories = [f for e in evaluations for f in e["trajectories"]]
            artifacts.update(candidate_source=own["source"], this_node_evaluations=[e["directory"] for e in evaluations],
                             this_node_trajectories=trajectories, evaluations=evaluations)
            if own["source"] and before["source"]:
                old, new = [Path(s).read_text(encoding="utf-8-sig").splitlines(keepends=True)
                            for s in (before["source"], own["source"])]
                diff = "".join(difflib.unified_diff(old, new, f"{parent}/optimize.py", f"{node}/optimize.py"))
                artifacts["parent_diff"] = str(_public_files(directory, {"parent.diff": diff.encode()}) / "parent.diff")
            baseline_id = n.get("comparison_parent", parent)
            baseline = nodes.get(baseline_id, {})
            if baseline_id != parent:
                ctx["code_parent_comparison"] = _comparison(n, p, settings["search_seeds"])
                ctx["recovery_repair"] = n.get("recovery_repair")
                if baseline:
                    artifacts["comparison_baseline"] = _artifacts(campaign, state, baseline_id)
            ctx.update(ticket=ticket, ticket_id=job["ticket_id"], search_seeds=settings["search_seeds"],
                       comparison_parent_id=baseline_id,
                       execution_failed="failure" in n, require_layered_evidence=False,
                       evidence_layers=["execution", "direct_behavior", "downstream_behavior", "score", "contribution"],
                       sources_root=str(directory), audit_dir=f"policy/scratch/{job['ticket_id']}",
                       analysis_sources=_analysis_sources(directory, own, before, artifacts.get("comparison_baseline"),
                                                          diff=artifacts.get("parent_diff")),
                       research_intent=n.get("research_intent"), implementation_record=n.get("implementation_record"),
                       hypothesis_targets=targets, comparison=_comparison(n, baseline, settings["search_seeds"]),
                       objective_response=_objective_readings(evaluations),
                       execution_logs=[f for e in evaluations for f in (e.get("run"), e.get("prepare_log"), *e["logs"]) if f],
                       citation_trajectory_paths=[Path(f).relative_to(directory).as_posix() for f in trajectories])
    return json.loads(_label(json.dumps(req, ensure_ascii=False)))
