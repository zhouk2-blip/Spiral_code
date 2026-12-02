#!/usr/bin/env python3
"""Check direct research-agent edits against SPIRAL's working directory contract."""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK_FILE = re.compile(r"[A-Za-z0-9][\w.-]*/work/(?:(?:n-[a-f0-9]{12}|L\d+|R\d+-\d+)/optimize\.py|(?:[\w.-]+/)*[\w.-]+\.json(?:\.tmp)?)")
AUDIT_FILE = re.compile(r"[A-Za-z0-9][\w.-]*/policy/scratch/[\w.-]+/(?:audit-)?seed-\d+-[\w.-]+\.json")


def check(event):
    """Return the reason to block a research edit, or None for a permitted event."""
    tool = event.get("tool_name")
    inputs = event.get("tool_input", {})
    if tool in {"Edit", "Write", "MultiEdit", "NotebookEdit"}:
        path = Path(inputs.get("file_path") or inputs.get("notebook_path") or "")
        target = (ROOT / path).resolve()
        runs = (ROOT / os.environ.get("SPIRAL_RUNS_DIR", "runs")).resolve()
        relative = target.relative_to(runs).as_posix() if target.is_relative_to(runs) else ""
        if not (WORK_FILE.fullmatch(relative) or AUDIT_FILE.fullmatch(relative)):
            return "Research roles write working optimize.py files and JSON responses under runs/TAG/work/."
        if target.name == "optimize.py":
            chunks = [inputs.get("content", ""), inputs.get("new_string", "")]
            chunks.extend(edit.get("new_string", "") for edit in inputs.get("edits", []))
            if re.search(r"(?:from|import)\s+(?:poli|tdc)\b|benchmark_tasks\.json", "\n".join(chunks), re.I):
                return "Only the evaluator may access benchmark oracles."
    if tool == "Bash":
        command = inputs.get("command", "")
        if re.search(r"(?:^|[;&|\n])\s*(?:git\s+push\b|(?:uv\s+pip|pip\d*|python\S*\s+-m\s+pip)\s+install\b)", command):
            return "Research roles use the installed optimizer libraries and local research record."
        if re.search(r">>?\s*[^\s;&|]*(?:optimize\.py|campaign\.json|(?:private|src|schemas|config|data|\.codex|\.claude)/)", command):
            return "Use the role's working file and workflow commands."
        if re.search(r"(?:^|[;&|\n])\s*(?:cp|mv|rm|chmod|sed\s+-\S*i)\s+[^\n]*(?:spiral\.py|campaign\.json|requirements-[\w-]+\.txt|(?:src|data|private|schemas|config|\.codex|\.claude)/)", command):
            return "Benchmark code and archived experiments are read-only to research roles."
    return None


if __name__ == "__main__":
    try:
        reason = check(json.load(sys.stdin))
    except (ValueError, TypeError, KeyError):
        reason = None
    if reason:
        print(reason, file=sys.stderr)
        sys.exit(2)
