"""Bind the original SPIRAL role responses to one explore/exploit campaign."""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from src.workflow import WorkflowError, heldout_leader, pending_round, remaining, require, unique_texts, write_bytes


# Authored schema followed by the scientific record name used in the next request.
FORMATS = {
    ("idea", "idea"): ("idea_output", "method_proposal"),
    ("draft", "plan"): ("draft_output", "research_intent"),
    ("improve", "plan"): ("improve_output", "research_intent"),
    ("debug", "plan"): ("debug_output", "recovery_repair"),
    **{(role, "apply"): ("implementation_record", "implementation_record")
       for role in ("draft", "improve", "debug")},
    ("searcher", "parent_selection"): ("parent_selection", "parent_selection"),
    ("analyze", "analyze"): ("analyze_output", "analysis_report"),
    ("curate", "round"): ("curate_report", "curate_report"),
}


@lru_cache
def _validator(kind):
    from jsonschema import Draft202012Validator
    path = Path(__file__).resolve().parents[1] / "schemas/research_protocol.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    return Draft202012Validator({"$defs": schema["$defs"], "$ref": f"#/$defs/{kind}"})


def validate(kind, payload):
    """Validate the author-facing JSON, reporting the precise invalid field."""
    error = next(_validator(kind).iter_errors(payload), None)
    if error:
        raise WorkflowError(f"{kind} {error.json_path}: {error.message}")


def digest(record):
    data = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _id(state, *parts):
    return "n-" + digest([state["agent_run_tag"], *parts])[:12]


def idea_lineage(state, node):
    for i in range(1, state["settings"]["lineages"] + 1):
        lineage = f"L{i:02}"
        if _id(state, "root", lineage) == node:
            return lineage
    raise WorkflowError(f"Unknown Idea slot: {node}")


def round_nodes(state, round_number):
    return [n["id"] for n in state["nodes"].values() if n.get("round_number") == round_number]


def claim_scope(state, node_ids):
    """Map each affected claim and ancestor to the original and recovery attempts that tested it."""
    scope = {}
    for node_id in node_ids:
        node = state["nodes"][node_id]
        if not node.get("analysis_report"):
            continue
        for claim in node["hypothesis_ids"]:
            while claim:
                scope.setdefault(claim, set()).add(node_id)
                claim = state["claims"][claim]["parent"]
    return {key: sorted(ids) for key, ids in scope.items()}


def response_key(role, phase, node, round_number):
    return f"{round_number}/{node or 'round'}/{role}/{phase}"


def ablation_basis(question, parent, selection):
    """Identify the Parent evidence and selection decision behind a removal or validation."""
    return {"question": question, "evidence_gap": parent["analysis_report"]["finding_summary"]["insights"],
            "decision_effect": selection["rationale"], "evidence_node_ids": selection["source_node_ids"]}


def _job(role, phase, node, number):
    schema, kind = FORMATS.get((role, phase), (None, None))
    node_id = node["id"] if node else None
    work = {"role": role, "phase": phase, "round_number": number, "node": node_id,
            "ticket_id": node_id or f"round-{number}", "output_schema": schema, "payload_kind": kind}
    if role == "improve":
        if "intervention_direction" in node:
            work["intervention_direction"] = node["intervention_direction"]
        elif phase == "apply":
            # Older plans froze probes in the accepted intent before the node carried a direction.
            direction = node["research_intent"].get("intervention_direction")
            if direction in ("remove", "validate"):
                work["intervention_direction"] = direction
        if "ablation_basis" in node:
            work["ablation_basis"] = node["ablation_basis"]
    if phase == "apply":
        work["intent_hash"] = digest(node.get("recovery_repair") or node["research_intent"])
    return work


def _ready(state):
    if state["confirmation"]:
        final = state["confirmation"]
        return ([_job("evaluator", "confirm", state["nodes"][final["node"]], len(state["rounds"]))]
                if final["status"] == "pending" else [])
    for i in range(1, state["settings"]["lineages"] + 1):
        node = _id(state, "root", f"L{i:02}")
        if node not in state["nodes"]:
            return [_job("idea", "idea", {"id": node}, 0)]
    current = pending_round(state)
    number = current["number"] if current else 0
    work = []
    for node_id in round_nodes(state, number):
        n = state["nodes"][node_id]
        if n.get("obstacle"):
            continue
        author = "debug" if n.get("failed_node") else ("improve" if n["parent"] else "draft")
        if "failure" in n or "mean" in n:
            if "analysis_report" not in n:
                work.append(_job("analyze", "analyze", n, number))
        elif ("recovery_repair" if author == "debug" else "research_intent") not in n:
            # The original Improve plan must compare against already bound siblings.
            # Issue the next design after its peer binds; implementations still run in parallel.
            if author != "improve" or not any(j["role"] == "improve" and j["phase"] == "plan" for j in work):
                work.append(_job(author, "plan", n, number))
        elif "implementation_record" not in n:
            work.append(_job(author, "apply", n, number))
        elif not n.get("smoke_passed"):
            work.append(_job("evaluator", "smoke", n, number))
        else:
            work.append(_job("evaluator", "evaluate", n, number))
    if work:
        return work
    if current or "root_curation" not in state:
        return [_job("curate", "round", None, number)]
    leader = heldout_leader(state)
    if leader is not None:
        return [_job("evaluator", "heldout", state["nodes"][leader], len(state["rounds"]))]
    eligible = [n for n in state["nodes"].values() if "mean" in n and "analysis_report" in n]
    if not eligible:
        return []
    next_round = len(state["rounds"]) + 1
    work = [_job("searcher", "parent_selection", None, next_round)] if any(
        remaining(state, n["id"]) for n in eligible) else []
    return [*work, _job("human", "nominate", None, next_round)]


def next_roles(campaign):
    state = campaign.read()
    return _ready(state)


def _claim(state, claim, lineage, parents):
    ident = claim["id"]
    require(ident not in state["claims"] and claim["parent_id"] in parents,
            "Claim needs a fresh id and an assigned parent hypothesis")
    require(all(r["target_id"] in state["claims"] for r in claim["relations"]), "Unknown related hypothesis")
    require(all(n in state["nodes"] for n in claim["source_node_ids"]), "Unknown claim source")
    state["claims"][ident] = {**claim, "parent": claim["parent_id"], "lineage": lineage,
                              "claim": claim["explanation"], "evidence": [], "summaries": []}


def _contrast(value, references):
    if not references and value is None:
        return
    require(value and value["against"] in references, "Compare with an already bound peer")
    a, b = value["prior_output"], value["proposed_output"]
    require(type(a) is not bool and isinstance(a, str) == isinstance(b, str) and a != b,
            "Peer comparison requires different decisions on the same input")
    if isinstance(a, str):
        require(a.strip().casefold() != b.strip().casefold() and all(s in value["shared_input"] for s in (a, b)),
                "Define both decision labels in the shared input")


def _idea(campaign, state, node_id, raw):
    lineage = idea_lineage(state, node_id)
    _contrast(raw["design"].get("contrast"), {n["lineage"] for n in state["nodes"].values()})
    method, design = raw["method"], raw["design"]
    require(any(s.get("url") and s["kind"] in ("paper", "repository", "documentation")
                for s in raw["sources"]), "Idea needs a traceable primary reference")
    proposal = {"method_name": method["name"], "method_tags": method["tags"], "method_thesis": method["principle"],
                "first_design": design["loop"], "transfer_rationale": design["budget_fit"],
                "differentiation": design["difference"], "initial_hypothesis": raw["initial_hypothesis"],
                "references": [{k: s[k] for k in ("kind", "citation", "url") if k in s} for s in raw["sources"]],
                "source_evidence": "\n".join(f"{s['citation']} — {s['rule']}\n{s['evidence']}" for s in raw["sources"]),
                "first_improvement_direction": raw["follow_up"]}
    if "contrast" in design:
        proposal["decision_contrast"] = design["contrast"]
    validate("method_proposal", proposal)
    claim = raw["initial_hypothesis"]
    _claim(state, claim, lineage, {"root"})
    state["nodes"][node_id] = {"id": node_id, "lineage": lineage, "parent": None, "comparison_parent": None,
                                "question": method["name"], "idea": {"name": method["name"], "design": design["loop"]},
                                "hypothesis": claim["explanation"], "hypothesis_ids": [claim["id"]],
                                "round_number": 0, "method_proposal": proposal, "search": {}}
    (campaign.directory / "work" / node_id).mkdir(parents=True, exist_ok=True)


def _select(state, number, raw, legacy=False):
    nodes = state["nodes"]
    p = nodes.get(raw["parent_node_id"])
    require(p and "mean" in p and "analysis_report" in p and remaining(state, p["id"]) > 0,
            "Select a measured and analyzed Parent with remaining rounds")
    require(all(n in nodes and "analysis_report" in nodes[n] for n in raw["source_node_ids"]),
            "Selection must cite known analyzed experiments")
    positions = raw["positions"]
    questions = [x["question"] for x in positions]
    require(len(positions) == state["settings"]["slots"] and unique_texts(questions),
            "Assign one distinct question per slot")
    children = []
    for i, pos in enumerate(positions, 1):
        claims = pos["hypothesis_ids"]
        require(unique_texts(claims) and all(h != "root" and h in state["claims"] for h in claims)
                and any(state["claims"][h]["lineage"] == p["lineage"] for h in claims),
                "Each position needs existing hypotheses including one from the Parent lineage")
        child = _id(state, "child", number, i)
        children.append(child)
        nodes[child] = {"id": child, "parent": p["id"], "comparison_parent": p["id"], "lineage": p["lineage"],
                        "round_number": number, "question": pos["question"], "hypothesis_ids": claims, "search": {}}
        direction = pos.get("intervention_direction")
        if legacy and direction is None:
            # These literal tags were documented in previously issued Search Policy tickets.
            tag, separator, _ = pos["question"].partition(":")
            if separator and tag.strip().casefold() in ("remove", "validate"):
                direction = tag.strip().casefold()
        if direction:
            nodes[child]["intervention_direction"] = direction
        if direction in ("remove", "validate"):
            nodes[child]["ablation_basis"] = ablation_basis(pos["question"], p, raw)
    last = state["rounds"][-1]["parent"] if state["rounds"] else None
    move = ("open" if not last else "switch_lineage" if nodes[last]["lineage"] != p["lineage"]
            else "deepen" if p["parent"] == last else "revisit")
    state["rounds"].append({"number": number, "selection": raw, "parent": p["id"], "strategy": raw["strategy"],
        "rationale": raw["rationale"], "evidence": raw["source_node_ids"], "positions": positions,
        "questions": questions, "children": children, "move": move})


def _check_failure_logs(campaign, node_id, refs):
    """Resolve citations only against the role-visible logs for the failed node."""
    from src.agent_inputs import locate
    allowed = set()
    for entry in locate(campaign, node_id)["evaluations"]:
        for path in [entry.get("run"), entry.get("prepare_log"), *entry.get("logs", [])]:
            if path:
                allowed.add(Path(path).resolve())
    _check_log_refs(campaign.directory, allowed, refs)


def _check_log_refs(root, allowed, refs):
    for ref in refs:
        path = Path(ref)
        matches = [p for p in allowed if p == (Path(root) / path).resolve()]
        if not matches and len(path.parts) == 1:
            matches = [p for p in allowed if p.name == path.name]
        require(len(matches) == 1 and matches[0].is_file() and matches[0].is_relative_to(Path(root).resolve()),
                f"Cite a specific supplied execution log: {ref}")


def _plan(campaign, state, n, role, raw):
    if role == "debug":
        require(raw["scope"]["preserved"] and not raw["scope"]["remaining_obstacles"],
                "A technical repair must preserve the registered mechanism")
        require(all(set(r["files"]) == {"optimize.py"} for r in raw["repair"]),
                "Debug can repair only the working optimize.py")
        _check_failure_logs(campaign, n["failed_node"], raw["failure"]["log_refs"])
        n["recovery_repair"] = {"failure": raw["failure"], "repair": raw["repair"], "preserves_mechanism": True,
                               "mechanism_preserved": raw["scope"]["why"], "remaining_obstacles": []}
        validate("recovery_repair", n["recovery_repair"])
    else:
        test = raw["test"]
        design = raw["design"] if role == "draft" else raw["change"]
        binding = raw["binding"] if role == "draft" else test
        evidence = binding["evidence_node_ids"] if role == "draft" else raw["evidence"]["source_node_ids"]
        required = set(n["hypothesis_ids"])
        if "proposed_hypothesis" in raw:
            proposed = raw["proposed_hypothesis"]
            _claim(state, proposed, n["lineage"], required)
            required.add(proposed["id"])
        ids = binding["hypothesis_ids"]
        require(set(ids) == required and len(ids) == len(required), "Use all and only assigned hypothesis ids")
        require(binding["batch_size"] == state["settings"]["suggestion_batch_size"], "Use the campaign batch size")
        require(all(i in state["nodes"] and "analysis_report" in state["nodes"][i] for i in evidence),
                "Cite only analyzed evidence")
        require(not any(raw.get(k) for k in ("new_assets", "new_dependencies", "preparation_inputs")),
                "A design uses optimize.py and the installed campaign libraries")
        require(len({o["name"] for o in test["observables"]}) == len(test["observables"]),
                "Registered observable names must be distinct")
        frozen = n.get("intervention_direction")
        if role == "improve":
            directions = {raw[key] for key in ("direction", "intervention_direction") if key in raw}
            allowed = {frozen} if frozen else {"add", "modify", "unknown"}
            require(directions <= allowed and len(directions) <= 1 and not raw.get("combination")
                    and (raw.get("method_change") or {}).get("scope") != "method_replacement",
                    "An Improve ticket tests one mechanism change; return plan_obstacle if its scope must change")
        compare = {"source_computation": design["baseline"]["loop"], "candidate_computation": design["candidate"],
                   "alternative_design": design["choice"]["alternative"], "decision_rationale": design["choice"]["reason"],
                   "new_capability": design["new_capability"]}
        if role == "improve":
            require(n["parent"] in evidence, "Improve must cite its actual Parent")
            peers = {i for i in round_nodes(state, n["round_number"]) if i != n["id"]
                     and state["nodes"][i]["parent"] == n["parent"] and "research_intent" in state["nodes"][i]}
            _contrast(design.get("contrast"), peers)
            compare["numerical_basis"] = raw["evidence"]["measurements"]
        extra = {k: v for k, v in raw.items() if k not in ("design", "mechanism", "test", "binding", "evidence", "change")}
        if role == "improve" and frozen:
            extra["intervention_direction"] = frozen
        intent = {**extra, "approach": {"method_basis": design["baseline"]["summary"], "novelty": design["new_capability"]},
                  "design_comparison": compare, "hypothesis_ids": ids, "used_evidence_node_ids": evidence,
                  "activation_observables": test["observables"], "falsifier": test["falsifier"],
                  "expected_score_effect": test["score_effect"], "applicability_conditions": test["conditions"],
                  "oracle_suggestion_batch_size": binding["batch_size"]}
        if role == "draft":
            m = raw["mechanism"]
            intent.update(observed_bottleneck=design["problem"], mechanism_signature=m["id"],
                          mechanism=m["claim"], implementation_change=m["implementation"])
        else:
            intent.update(observed_bottleneck=raw["evidence"]["parent_bottleneck"], mechanism_signature=design["mechanism_id"],
                          mechanism=design["new_capability"], implementation_change=design["implementation"])
            if "contrast" in design:
                intent["decision_contrast"] = design["contrast"]
        validate("research_intent", intent)
        predictions = [f"{item['name']}: {item['expected_direction']}" for item in test["observables"]]
        n.update(research_intent=intent, hypothesis=intent["mechanism"], hypothesis_ids=ids,
                 prediction=", ".join(predictions))
    if n["parent"]:
        source = campaign._source(state["nodes"][n["parent"]])
        write_bytes(campaign.directory / "work" / n["id"] / "optimize.py", source.read_bytes())


def _implement(campaign, state, n, job, raw):
    require(raw["ticket_id"] == job["ticket_id"] and raw["intent_hash"] == job["intent_hash"],
            "Implementation receipt does not match the ticket and bound intent")
    if raw["status"] != "implemented" or raw["missing"]:
        details = [raw.get("obstacle", ""), *raw["missing"]]
        raise WorkflowError("Implementation is pending; correct the same working file and response. "
                            + " ".join(filter(None, details)))
    source = campaign.directory / "work" / n["id"] / "optimize.py"
    require(source.is_file() and not source.is_symlink(), "Expected a regular working optimize.py")
    companions = sorted(p.name for p in source.parent.iterdir() if p.name not in ("optimize.py", "__pycache__"))
    require(not companions, "Submit one optimize.py using installed campaign libraries; "
            f"remove these companion files from the work directory: {', '.join(companions)}")
    data = source.read_bytes()
    code = data.decode("utf-8-sig")
    require(bool(code.strip()) and raw["changes"], "Describe the implementation in optimize.py")
    for row in [*raw["changes"], *raw["observable_sources"]]:
        require(row["path"] == "optimize.py" and row.get("locator") and row["locator"] in code,
                "Each change and observable must locate actual text in optimize.py")
    observed = {o["observable"] for o in raw["observable_sources"]}
    required = {o["name"] for o in n["research_intent"]["activation_observables"]}
    require(required <= observed, "Locate each registered observable in optimize.py")
    code_hash = hashlib.sha256(data).hexdigest()
    if n["parent"]:
        require(state["nodes"][n["parent"]].get("code_hash") != code_hash, "The updated source is identical to its Parent")
        require(not any(x.get("code_hash") == code_hash for x in state["nodes"].values()
                        if x["parent"] == n["parent"] and x["round_number"] == n["round_number"]),
                "The updated source is identical to a sibling")
    write_bytes(campaign.directory / "nodes" / n["id"] / "optimize.py", data)
    n.update(code_hash=code_hash, implementation_record=raw)


def _analysis_sources(context, layers, root):
    """Check direct citations and derived audits against this request's immutable views."""
    root = Path(root).resolve()
    known = context.get("analysis_sources", {})
    panel = set(context.get("search_seeds", []))
    citations = {s.partition("#")[0] for claim in layers.values() for s in claim["sources"]}

    def file_for(name):
        relative = Path(name)
        path = (root / relative).resolve()
        require(name and not relative.is_absolute() and ".." not in relative.parts
                and path == root / relative and path.is_relative_to(root) and path.is_file(),
                f"Invalid analysis source: {name}")
        return path

    for name in citations:
        path = file_for(name)
        if name in known:
            seed = known[name]["seed"]
            require(seed is None or seed in panel, f"Evidence is outside the Search panel: {name}")
            continue
        scratch = root / "policy" / "scratch" / context["ticket_id"]
        match = re.fullmatch(r"(?:audit-)?seed-(\d+)-(objective-[A-E])\.json", path.name)
        require(path.parent == scratch and match and int(match[1]) in panel,
                f"Source was not offered to this Analyze request: {name}")
        seed, objective = int(match[1]), match[2]
        audit = json.loads(path.read_text(encoding="utf-8"))
        require(isinstance(audit, dict) and audit.get("seed") == seed and audit.get("task") == objective,
                f"Derived audit must record its own Search seed and anonymous task: {name}")
        inputs = audit.get("inputs", audit.get("input_files", audit.get("sources")))
        require(isinstance(inputs, list) and inputs and all(isinstance(x, str) for x in inputs),
                f"Audit must name its input files: {name}")
        matched_seed = False
        for source in inputs:
            source = source.partition("#")[0]
            item = known.get(source)
            static_source = Path(source).name in {"optimize.py", "parent.diff"}
            require(item and source in citations and (item["seed"] == seed or item["seed"] is None and static_source)
                    and item["objective"] in (None, objective),
                    f"Cite the supplied input for this audit's seed and task: {source}")
            matched_seed |= item["seed"] == seed
            file_for(source)
        require(matched_seed, f"Audit needs a measured input from Search seed {seed}")
    return citations


def validate_analysis(role, decision, context, *, sources_root):
    """Validate an original Analyze response against its pinned context, without writing."""
    require(role == "analyze", "This check is for Analyze")
    validate("analyze_output", decision)
    v, e, i = decision["verdict"], decision["evidence"], decision["interpretation"]
    require(v["node_id"] == context["node_id"], "Analyze must identify the assigned node")
    intent = context["research_intent"]
    required = {o["name"] for o in intent["activation_observables"]}
    measured = [o["name"] for o in e["observables"]]
    require(required <= set(measured) and len(measured) == len(set(measured))
            and all(s.startswith("exploratory:") for s in set(measured) - required),
            "Measure each registered observable once and label exploratory observations")
    ids = [h["hypothesis_id"] for h in i.get("hypotheses", [])]
    known = context["hypotheses"]["paths"]
    require(set(context["hypothesis_targets"]) <= set(ids) <= known.keys()
            and "root" not in ids and len(ids) == len(set(ids)), "Analyze must assess each registered hypothesis once")
    failure = e.get("execution_failure")
    if context["execution_failed"]:
        require(failure and v["mechanism_result"] == "inconclusive",
                "Technical failures need an inconclusive finding and execution_failure")
        allowed = {Path(p).resolve() for p in context["execution_logs"]}
        _check_log_refs(sources_root, allowed, failure["log_refs"])
    else:
        require(not failure, "The evaluated node succeeded")
    interpretation = e.get("evidence_interpretation", {})
    layers = interpretation.get("claims", {})
    if context.get("require_layered_evidence"):
        require(len(layers) == 5 and "falsifier_layers" in interpretation, "Include all five evidence layers")
    _analysis_sources(context, layers, sources_root)
    panel = set(context.get("search_seeds", []))
    for claim in layers.values():
        for measurement in claim.get("measurements", []):
            require(set(measurement.get("matched_seeds", [])) <= panel, "A measurement cites a non-Search seed")
    targets = interpretation.get("contribution", {}).get("target_mechanism_ids", [])
    mechanisms = {intent["mechanism_signature"], *intent.get("mechanism_ids", [])}
    mechanisms.update(m["mechanism_id"] for m in context.get("catalog", {}).get("mechanisms", []))
    require(set(targets) <= mechanisms, "Contribution names a mechanism outside this request")
    report = {"node_id": v["node_id"], "mechanism_result": v["mechanism_result"], "falsifier_status": v["falsifier_status"],
              "finding_summary": {"headline": v["headline"], "results": e["results"], "insights": i["insights"]},
              "observable_measurements": e["observables"], "implementation_receipt": e["implementation_receipt"],
              "possible_failure_causes": i["failure_causes"], "applicability_conditions": i["conditions"],
              "retained_mechanisms": i["retained_mechanisms"], "hypothesis_implications": i["hypotheses"]}
    report.update({k: v for k, v in e.items() if k in ("execution_failure", "evidence_interpretation")})
    if "mechanism_signature" in i:
        report["mechanism_signature"] = i["mechanism_signature"]
    validate("analysis_report", report)
    return report


def _analyze(campaign, state, n, raw, context):
    if context is None:
        from src.agent_inputs import build_request
        context = build_request(campaign, "analyze", "analyze", n["id"], n["round_number"], state["agent_run_tag"])["context"]
    report = validate_analysis("analyze", raw, context, sources_root=campaign.directory)
    require(report["node_id"] == n["id"], "Bound analysis names the wrong node")
    n["analysis_report"] = report
    layers = report.get("evidence_interpretation", {}).get("claims", {})
    citations = {s.partition("#")[0] for claim in layers.values() for s in claim["sources"]}
    n["analysis_source_hashes"] = {
        name: hashlib.sha256((campaign.directory / name).read_bytes()).hexdigest() for name in sorted(citations)
    }
    n["analysis"] = {"activation": report["mechanism_result"], "finding": report["finding_summary"]["headline"]}
    baseline = state["nodes"].get(n["comparison_parent"])
    if baseline and "scores" in n and "scores" in baseline:
        n["analysis"].update(mean_delta=n["mean"] - baseline["mean"], task_deltas=[a - b for a, b in zip(n["scores"], baseline["scores"])])


def _curate(state, number, raw):
    scope = claim_scope(state, round_nodes(state, number))
    rows = raw.get("hypothesis_summaries", [])
    require(len(rows) == len(scope) and {r["hypothesis_id"] for r in rows} == set(scope),
            "Curate must cover each affected hypothesis and ancestor exactly once")
    known = {n["id"] for n in state["nodes"].values() if "analysis_report" in n}
    for row in rows:
        h = row["hypothesis_id"]
        require(set(scope[h]) <= set(row["source_node_ids"]) <= known, "Cite the actual experiments in scope")
        if all("failure" in state["nodes"][i] for i in row["source_node_ids"]):
            require(row["assessment"] == "unknown", "Technical failures alone leave the claim unknown")
        state["claims"][h].setdefault("summaries", []).append(row)
        for node_id in scope[h]:
            n = state["nodes"][node_id]
            verdict = "unknown" if "failure" in n else row["assessment"]
            state["claims"][h]["evidence"].append({"node": node_id, "verdict": verdict, "finding": row["conclusion"]})
    for field in ("findings", "lessons", "removable_mechanisms", "open_questions", "cluster_updates"):
        for finding in raw.get(field, []):
            if isinstance(finding, dict):
                require(set(finding.get("source_node_ids", finding.get("node_ids", []))) <= known,
                        "Finding cites an unknown experiment")
    if number == 0:
        state["root_curation"] = raw
    else:
        state["rounds"][number - 1]["curation"] = raw


def apply_response(campaign, role, phase, node, round_number, response, *, issued_request=None):
    """Check, archive and apply one original response under the campaign write lock."""
    issued = issued_request or {}
    legacy_selection = role == "searcher" and issued.get("role") == "search_policy"
    key = response_key("search_policy" if legacy_selection else role, phase, node, round_number)
    with campaign._edit() as state:
        responses = state["agent_responses"]
        if role == "searcher":
            old_key = response_key("search_policy", phase, node, round_number)
            if old_key in responses:
                key = old_key
        if key in responses:
            require(responses[key] == response, "This request already has a different accepted response")
            return
        job = next((j for j in _ready(state) if (j["role"], j["phase"], j["node"], j["round_number"]) ==
                    (role, phase, node, round_number)), None)
        require(job and (role, phase) in FORMATS, "This handoff is not pending")
        obstacle = phase == "plan" and isinstance(response, dict) and "obstacle" in response
        schema = "parent_selection_fields" if legacy_selection else job["output_schema"]
        validate("plan_obstacle" if obstacle else schema, response)
        n = state["nodes"].get(node)
        if obstacle:
            require(set(response["evidence_node_ids"]) <= state["nodes"].keys(), "Unknown obstacle evidence")
            n["obstacle"] = response
            n["failure"] = response["explanation"]
        elif role == "idea":
            _idea(campaign, state, node, response)
        elif role == "searcher":
            _select(state, round_number, response, legacy=legacy_selection)
        elif phase == "plan":
            if role == "improve" and "intervention_direction" not in n:
                # Carry a previously pinned Improve scope through plan and apply.
                ticket = issued.get("ticket", {})
                n.update({k: ticket[k] for k in ("intervention_direction", "ablation_basis") if k in ticket})
            _plan(campaign, state, n, role, response)
        elif phase == "apply":
            _implement(campaign, state, n, job, response)
        elif role == "analyze":
            _analyze(campaign, state, n, response, issued.get("context"))
        else:
            _curate(state, round_number, response)
        responses[key] = response


def start_recovery(campaign, state, failed):
    """Reserve at most two technical repairs for the original failed experiment."""
    original = failed.get("original_node", failed["id"])
    attempts = sum(n.get("original_node") == original for n in state["nodes"].values())
    if attempts >= 2:
        return
    node = _id(state, "repair", original, attempts + 1)
    repaired = {k: failed[k] for k in ("lineage", "round_number", "question", "research_intent", "hypothesis_ids",
                                        "hypothesis", "prediction", "comparison_parent")}
    state["nodes"][node] = {**repaired, "id": node, "original_node": original, "failed_node": failed["id"],
                            "parent": failed["id"], "search": {}}
    (campaign.directory / "work" / node).mkdir(parents=True, exist_ok=True)
