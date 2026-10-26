#!/usr/bin/env python3
"""Deny-only integrity guard for the unattended molecular HACO loop.

``.claude/hooks/guard.py`` is the single source; ``src/tool/sync_codex_agents.py``
projects it into ``.codex/hooks/``. Edit this file, never the projection.
"""
from __future__ import annotations

import json
import re
import sys

PROTECTED_NAMES = {
    "benchmark_tasks.json",
    "heldout_tasks.json",
    "campaign_settings.example.json",
    "candidate_execution.py",
    "candidate_bundle.py",
    "contract.md",
    "evaluate.py",
    "evaluation_contract.py",
    "prepare.py",
    "prepared_artifact.py",
    "program.md",
    "requirements.txt",
    "requirements-candidate.txt",
    "requirements-evaluator.txt",
    "smiles_method.md",
}
PROTECTED_DIRS = {".claude", ".codex", "agent_contracts", "config", "data", "gitpush", "schemas", "server", "src", "tests"}
FORBIDDEN_CANDIDATE_TEXT = (
    r"(?:^|\n)\s*(?:from|import)\s+(?:poli|tdc)\b",
    r"zaleplon_mpo|deco_hop|drd2_docking|median_2|sitagliptin_mpo|osimetrinib_mpo|amlodipine_mpo",
    r"benchmark_tasks\.json|heldout_tasks\.json|evaluate\.py",
)


_REDIRECT_PROTECTED = r"(?:^|[\s;&|(])[0-9&]?>>?\s*\S*(?:" + "|".join(
    re.escape(name) for name in sorted(PROTECTED_NAMES)
) + r")\b"


def deny(reason: str) -> None:
    sys.stderr.write(f"BLOCKED by molecular HACO guard: {reason}\n")
    raise SystemExit(2)


def normalize(path: str) -> list[str]:
    parts: list[str] = []
    for part in path.replace("\\", "/").split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            if parts:
                parts.pop()
        else:
            parts.append(part)
    return parts


def protected(path: str) -> bool:
    parts = normalize(path)
    if candidate_owned(parts):
        return False
    return bool(parts) and (
        parts[-1] in PROTECTED_NAMES or any(part in PROTECTED_DIRS for part in parts[:-1])
    )


#: Paths the orchestrator legitimately writes. They mirror the ``allow`` list in
#: ``.claude/settings.json`` so the guard never contradicts the permission file.
WRITABLE_DIRS = {".slots", "runs"}


def candidate_owned(parts: list[str]) -> bool:
    if '.worktrees' not in parts:
        return False
    index = parts.index('.worktrees')
    relative = parts[index + 1:]
    if len(relative) < 2 or not re.fullmatch(r'slot-\d+', relative[0]):
        return False
    if relative[1:] in [['optimize.py'], ['assets.json'], ['requirements.in']]:
        return True
    return (relative[1] == 'external' and len(relative) > 2
            and not any(part in {'.git', '.venv', '__pycache__'} for part in relative[2:]))


def writable(path: str) -> bool:
    """A worktree Candidate bundle, or orchestrator slot and campaign state."""
    parts = normalize(path)
    if not parts:
        return False
    if candidate_owned(parts):
        return True
    return bool(WRITABLE_DIRS & set(parts[:-1]))


def validate_candidate_text(value: str) -> None:
    for pattern in FORBIDDEN_CANDIDATE_TEXT:
        if re.search(pattern, value, flags=re.IGNORECASE):
            deny("Candidate Python may not contain oracle or task-specific access")


def main() -> None:
    event = json.loads(sys.stdin.read())
    tool = event.get("tool_name", "")
    inputs = event.get("tool_input") or {}

    if tool in {"Edit", "Write", "NotebookEdit", "MultiEdit"}:
        path = inputs.get("file_path") or inputs.get("notebook_path") or ""
        if protected(path):
            deny(f"protected path is read-only: {path}")
        if not writable(path):
            deny(f"operators may edit only the worktree Candidate bundle and slot state: {path}")
        # MultiEdit carries its replacements in `edits`, so scan those too.
        texts = [str(inputs.get("content") or inputs.get("new_string") or "")]
        texts.extend(str(edit.get("new_string") or "") for edit in inputs.get("edits") or [])
        if path.endswith('.py'):
            validate_candidate_text("\n".join(texts))

    if tool == "Bash":
        command = inputs.get("command", "") or ""
        if re.search(r"(?:^|[\n;&|])\s*git\s+push\b", command):
            deny("git push is forbidden")
        if re.search(r"(?:python\S*\s+-m\s+pip|pip\S*|uv\s+pip)\s+install\b", command):
            node_venv = re.search(
                r"(?:VIRTUAL_ENV=\S*runs/staging/\.venv|"
                r"runs/staging/\.venv/bin/(?:python|pip))",
                command,
            )
            if not node_venv:
                deny("packages may be installed only into the current node venv")
        if re.search(_REDIRECT_PROTECTED, command):
            deny("redirect into protected file")
        if re.search(r"(?:^|[\s;&|(])[0-9&]?>>?\s*(?:\S*/)?(?:\.claude|\.codex|agent_contracts|config|data|gitpush|schemas|server|src|tests)/", command):
            deny("redirect into protected directory")
        if re.search(r"(?:^|[\s;&|(])[0-9&]?>>?\s*\S*optimize\.py\b", command):
            deny("write optimize.py through Write/Edit so candidate checks can run")
        for name in PROTECTED_NAMES:
            if re.search(
                r"(?:^|[\n;&|`(])\s*(?:cp|mv|rm|chmod|sed\s+-\S*i)\s+[^\n]*"
                + re.escape(name)
                + r"\b",
                command,
            ):
                deny(f"write-capable command targets protected file: {name}")


try:
    main()
except (json.JSONDecodeError, KeyError, TypeError):
    # Fail open on hook plumbing errors so a malformed hook event cannot deadlock
    # an unattended campaign. The evaluator independently scans candidate code.
    raise SystemExit(0)
