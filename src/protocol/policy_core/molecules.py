"""The molecules one Algorithm Node actually proposed.

An Evaluation Replica reduces a whole search to one scalar. The evaluator also
writes, per task, the full trajectory of proposed SMILES with the score each one
received. This module reads those trajectories and builds the **molecular
digest**: a bounded, deterministic excerpt of what the algorithm generated.

The digest is what the ``molecular`` role is shown and, exactly as with every
other role, it is what the protocol validates that role's citations against. A
molecule quoted as evidence must appear here; a molecule the agent invents is
rejected.

This module extracts and counts. It never interprets. Judging whether the
chemistry is any good is the agent's job, and keeping the two apart is what
makes the agent's prose checkable against something.

No RDKit. The orchestrator runs without third-party packages, so the structural
counters here are honest string-level readings of the SMILES text, named so that
nobody mistakes them for perceived chemistry.
"""
from __future__ import annotations

import re
import statistics
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import finite_float, read_jsonl

#: How many molecules of each kind one task contributes to the digest. The
#: digest travels inside every brief, so it stays small enough to read.
BEST = 12
WORST = 6
FINAL = 6
INITIAL = 10
#: How many of a task's best molecules the concentration readings cover. Wider
#: than the digest excerpt: concentration is a property of the set the search
#: converged on, not of the few molecules a reader is shown.
CONCENTRATION = 50

#: Two-letter elements first, so the lowercase letters inside ``Cl`` and ``Br``
#: are never mistaken for aromatic atoms.
_TWO_LETTER = re.compile(r"Cl|Br")
_BRACKET = re.compile(r"\[[^\]]*\]")
_AROMATIC = re.compile(r"[cnops]")
_RING_CLOSURE = re.compile(r"(?<![A-Za-z])%\d{2}|(?<=[A-Za-z\]])\d")
_CUMULATED = re.compile(r"=[A-Za-z](?:\[[^\]]*\])?=")
_HALOGEN = re.compile(r"Cl|Br|F|I")


def _skeleton(smiles: str) -> str:
    """The SMILES with bracket atoms and two-letter elements masked out."""
    return _BRACKET.sub("Q", _TWO_LETTER.sub("Q", smiles))


def string_level_counters(molecules: Sequence[str]) -> dict[str, Any]:
    """Deterministic SMILES-text readings of a molecule set.

    These are text heuristics, not RDKit perception, and the key names say so.
    They exist to give the ``molecular`` role a quantitative anchor and to let a
    reader check its prose: an agent claiming rich ring systems over a set whose
    ``ring_closure_rate`` is zero is visibly wrong.
    """
    total = len(molecules)
    if not total:
        return {}
    skeletons = [_skeleton(item) for item in molecules]
    lengths = [len(item) for item in molecules]
    return {
        "molecules": total,
        "ring_closure_rate": _rate(skeletons, lambda item: bool(_RING_CLOSURE.search(item))),
        "aromatic_atom_rate": _rate(skeletons, lambda item: bool(_AROMATIC.search(item))),
        "cumulated_double_bond_rate": _rate(
            skeletons, lambda item: bool(_CUMULATED.search(item))
        ),
        "halogen_rate": _rate(molecules, lambda item: bool(_HALOGEN.search(item))),
        "stereocentre_rate": _rate(molecules, lambda item: "@" in item),
        "charged_rate": _rate(molecules, lambda item: "+" in item or "-]" in item),
        "branch_rate": _rate(skeletons, lambda item: "(" in item),
        "mean_smiles_length": round(statistics.fmean(lengths), 1),
        "max_smiles_length": max(lengths),
        "_note": (
            "string-level readings of the SMILES text, not RDKit perception; "
            "ring_closure_rate counts ring-closure digits, aromatic_atom_rate counts "
            "lowercase aromatic atoms after masking Cl and Br"
        ),
    }


def _halogen_identified(smiles: str) -> str:
    """The SMILES with every halogen written as one symbol.

    Two molecules differing only in which halogen sits where collapse to the
    same string. That is what makes an objective indifferent to halogen
    identity - and a search spending its budget permuting halogens - visible
    without any chemistry perception.
    """
    return _HALOGEN.sub("X", smiles)


def objective_response(molecules: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Deterministic readings of how far the objective separated these molecules.

    Every other reading here describes the molecules. These describe the
    objective's answer to them, which is what decides whether a score difference
    can be evidence about a method at all: an objective returning one value for
    structurally distinct molecules did not measure the distinction the search
    paid to make, and a score delta across such a set is not about the mechanism
    that produced it.

    Like the counters, these are SMILES-text readings and the key names say so.
    """
    scored = [item for item in molecules if item["score"] is not None]
    if not scored:
        return {}
    by_score: dict[float, set[str]] = {}
    for item in scored:
        by_score.setdefault(item["score"], set()).add(item["smiles"])
    tied = {score: names for score, names in by_score.items() if len(names) > 1}
    # A tie whose members differ only in halogen identity is the strict case:
    # the objective was handed two different molecules and returned one number.
    identified = {
        score: sorted(names)
        for score, names in tied.items()
        if len({_halogen_identified(name) for name in names}) == 1
    }
    ranked = _rank(scored)[:CONCENTRATION]
    best = [item["smiles"] for item in ranked]
    best_scores = [item["score"] for item in ranked]
    shared = max(by_score.items(), key=lambda pair: (len(pair[1]), -pair[0]))
    return {
        "scored_molecules": len(scored),
        "distinct_molecules": len({item["smiles"] for item in scored}),
        "distinct_scores": len(by_score),
        "tied_scores": len(tied),
        "molecules_in_tied_scores": sum(len(names) for names in tied.values()),
        "halogen_identified_tied_scores": len(identified),
        "halogen_identified_examples": [
            {"score": score, "smiles": identified[score][:4]}
            for score in sorted(identified, reverse=True)[:3]
        ],
        "most_shared_score": {"score": shared[0], "distinct_molecules": len(shared[1])},
        "best_set": {
            "molecules": len(best),
            "distinct_molecules": len(set(best)),
            "distinct_skeletons": len({_skeleton(item) for item in best}),
            "distinct_halogen_identified": len({_halogen_identified(item) for item in best}),
            "score_span": round(max(best_scores) - min(best_scores), 6),
        },
        "_note": (
            "string-level readings of the SMILES text, not RDKit perception; a tied "
            "score is one value carried by two or more distinct SMILES, and "
            "halogen_identified collapses F, Cl, Br and I to one symbol, so a "
            "halogen_identified tie is an objective that did not separate two "
            "molecules differing only in which halogen sits where"
        ),
    }


def _rate(items: Sequence[str], predicate: Any) -> float:
    return round(sum(1 for item in items if predicate(item)) / len(items), 4)


def _molecule(record: Mapping[str, Any], seed: Any) -> dict[str, Any]:
    smiles = str(record.get("canonical_smiles") or record.get("smiles") or "")
    return {
        "smiles": smiles,
        "score": finite_float(record.get("score")),
        "evaluation": record.get("evaluation"),
        "source": str(record.get("source") or "optimizer"),
        "seed": seed,
    }


def read_trajectory(path: Path, seed: Any) -> list[dict[str, Any]]:
    """One task's proposed molecules, in evaluation order."""
    molecules = []
    for record in read_jsonl(Path(path)):
        entry = _molecule(record, seed)
        if entry["smiles"]:
            molecules.append(entry)
    return molecules


def _rank(molecules: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Score-descending, with unscored molecules last and ties broken by order."""
    return sorted(
        molecules,
        key=lambda item: (
            item["score"] is None,
            -(item["score"] or 0.0),
            item["evaluation"] or 0,
        ),
    )


def task_digest(task: str, molecules: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The bounded excerpt of one task's search, across every seed read."""
    proposed = [item for item in molecules if item["source"] != "initial"]
    initial = [item for item in molecules if item["source"] == "initial"]
    scores = [item["score"] for item in molecules if item["score"] is not None]
    ranked = _rank(proposed)
    unique = {item["smiles"] for item in molecules}
    digest: dict[str, Any] = {
        "task": task,
        "seeds": sorted({item["seed"] for item in molecules}, key=str),
        "molecules_read": len(molecules),
        "unique_molecules": len(unique),
        "proposed_by_optimizer": len(proposed),
        "best_molecules": ranked[:BEST],
        "worst_molecules": list(reversed(ranked[-WORST:])) if ranked else [],
        "final_molecules": proposed[-FINAL:],
        "initial_molecules": _dedupe(initial)[:INITIAL],
        "string_level_counters": string_level_counters(
            [item["smiles"] for item in proposed]
        ),
        # Over every molecule the objective scored, proposed or initial: the
        # reading is about the objective's answer, not about who asked.
        "objective_response": objective_response(molecules),
    }
    if scores:
        digest["score_span"] = {
            "best": max(scores),
            "median": round(statistics.median(scores), 6),
            "worst": min(scores),
        }
    return digest


def _dedupe(molecules: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    seen: set[str] = set()
    unique = []
    for item in molecules:
        if item["smiles"] in seen:
            continue
        seen.add(item["smiles"])
        unique.append(item)
    return unique


def node_digest(seed_directories: Iterable[Path], *, tasks: Sequence[str] = ()) -> dict[str, Any]:
    """Build one node's molecular digest from its per-seed evaluator output.

    ``seed_directories`` are the ``seed-N`` directories the evaluator wrote,
    each holding ``trajectories/TASK.jsonl``. A task with no readable trajectory
    is reported as absent rather than silently dropped, so an agent is never
    asked to explain molecules it was not shown.
    """
    by_task: dict[str, list[dict[str, Any]]] = {}
    for directory in sorted(Path(item) for item in seed_directories):
        seed = directory.name.split("-", 1)[-1]
        trajectories = directory / "trajectories"
        if not trajectories.is_dir():
            continue
        for path in sorted(trajectories.glob("*.jsonl")):
            by_task.setdefault(path.stem, []).extend(read_trajectory(path, seed))
    order = [task for task in tasks if task in by_task] or sorted(by_task)
    order += [task for task in sorted(by_task) if task not in order]
    return {
        "tasks": [task_digest(task, by_task[task]) for task in order],
        "tasks_without_trajectories": sorted(set(tasks) - set(by_task)),
    }


def objective_readings(digest: Mapping[str, Any]) -> dict[str, Any]:
    """Just the objective's answer per task, without carrying the molecules.

    The digest exists to be read by something that reasons about chemistry. A
    role reasoning about the algorithm needs only how far the objective
    separated what the search produced, which is a few numbers per task and the
    handful of molecules that demonstrate a tie.
    """
    return {
        "tasks": [
            {"task": task["task"], "seeds": list(task.get("seeds") or []),
             **(task.get("objective_response") or {})}
            for task in digest.get("tasks") or []
        ],
        "tasks_without_trajectories": list(digest.get("tasks_without_trajectories") or []),
    }


def citable_smiles(digest: Mapping[str, Any]) -> set[str]:
    """Every molecule the digest actually showed, which is what may be quoted."""
    quoted: set[str] = set()
    for task in digest.get("tasks") or []:
        for key in ("best_molecules", "worst_molecules", "final_molecules", "initial_molecules"):
            for item in task.get(key) or []:
                smiles = str(item.get("smiles") or "")
                if smiles:
                    quoted.add(smiles)
    return quoted


def digest_tasks(digest: Mapping[str, Any]) -> set[str]:
    """The task names the digest covers."""
    return {str(task.get("task") or "") for task in digest.get("tasks") or []}
