"""Objective anonymity for the roles that design the optimizer.

The optimizer never learns which Objective it is optimizing, so the agents that
design it should not either: a name invites Objective-specific chemistry into a
general algorithm. Idea, draft, improve, debug and Search Policy read their
requests with every Objective replaced by a stable label (``objective-A`` in the
campaign's task order) and every evaluation artifact under ``nodes/`` replaced by
an anonymized view under ``policy/views/``. Large files are hard-linked; small
text files are copied with the names replaced.

Only the request is anonymized. Validation and the ledger keep the real names,
and the few checks that compare text an agent copied from its request with the
frozen original compare both through the same labels (:func:`same`).

This is not a sandbox: an agent with shell access can still open the raw run.
The role contracts forbid it.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import read_json

#: Roles that design or plan the optimizer and read anonymized requests.
DESIGN_ROLES = frozenset({'idea', 'draft', 'improve', 'debug', 'search_policy'})
HELD_OUT_LABEL = 'a held-out objective'
#: A text file no larger than this is copied with names replaced; a larger one is linked.
TEXT_LIMIT = 1 << 20
#: What a view never mirrors: environments and caches hold no evidence.
SKIPPED = {'.git', '.venv', '__pycache__', 'wheelhouse'}
NODE_PATH = re.compile(r'(?<![\w/])((?:/[^\s"\'<>]*?/)?nodes/(n-[0-9a-f]{12})(?:/[^\s"\'<>(),;\]]*)?)')


def labels(task_ids: Iterable[str], held_out: Iterable[str] = ()) -> dict[str, str]:
    """A stable label per searched Objective, in task order; held-out names share one label."""
    mapping = {task: f'objective-{chr(ord("A") + index)}' for index, task in enumerate(task_ids)}
    mapping.update({task: HELD_OUT_LABEL for task in held_out if task not in mapping})
    return mapping


def for_campaign(policy: Path, snapshot: Mapping[str, Any]) -> dict[str, str]:
    repo = Path(policy).resolve().parents[2]
    held = [task['slug'] for task in (read_json(repo / 'heldout_tasks.json') or {}).get('tasks', [])]
    return labels(snapshot['settings']['task_ids'], held)


def enabled(policy: Path) -> bool:
    from .catalog import settings
    return bool(settings(policy).get('anonymize_objectives'))


def _pattern(mapping):
    names = sorted(mapping, key=len, reverse=True)
    return re.compile(r'(?<![A-Za-z0-9])(' + '|'.join(re.escape(n) for n in names) + r')(?![A-Za-z0-9])',
                      re.IGNORECASE) if names else None


def text(value: str, mapping: Mapping[str, str]) -> str:
    pattern = _pattern(mapping)
    if pattern is None:
        return value
    lowered = {name.lower(): label for name, label in mapping.items()}
    return pattern.sub(lambda match: lowered[match.group(1).lower()], value)


def anonymize(value: Any, mapping: Mapping[str, str]) -> Any:
    """Every Objective name in keys and text replaced by its label."""
    if isinstance(value, str):
        return text(value, mapping)
    if isinstance(value, Mapping):
        return {anonymize(key, mapping): anonymize(item, mapping) for key, item in value.items()}
    if isinstance(value, list):
        return [anonymize(item, mapping) for item in value]
    return value


def same(left: Any, right: Any, mapping: Mapping[str, str]) -> bool:
    """Whether an agent's copy equals the frozen original once both read through the labels."""
    return anonymize(left, mapping) == anonymize(right, mapping)


def _mirror(source: Path, target: Path, mapping) -> None:
    if source.is_dir():
        for child in source.iterdir():
            if child.name not in SKIPPED:
                _mirror(child, target / text(child.name, mapping), mapping)
        return
    if not source.is_file():
        return
    if source.stat().st_size <= TEXT_LIMIT and _copy_text(source, target, mapping):
        return
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, target)
        except OSError:
            shutil.copyfile(source, target)


def _copy_text(source, target, mapping) -> bool:
    """Write a text file's anonymized copy; False for a binary file."""
    try:
        content = source.read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        return False
    content = text(content, mapping)
    if not target.is_file() or target.read_text(encoding='utf-8') != content:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')
    return True


def view(run: Path, node_id: str, rest: str, mapping: Mapping[str, str]) -> str:
    """The view path for ``nodes/<node_id><rest>``, materialized when its source exists."""
    run = Path(run)
    source = run / 'nodes' / node_id / rest.lstrip('/')
    relative = Path('policy/views') / node_id / text(rest.lstrip('/'), mapping)
    if source.exists():
        _mirror(source, run / relative, mapping)
    return relative.as_posix()


def present(value: Any, run: Path, mapping: Mapping[str, str]) -> Any:
    """A request as a design role reads it: node artifacts through views, then every name labelled."""
    run = Path(run).resolve()

    def rewrite(string):
        def replace(match):
            whole, node_id = match.group(1), match.group(2)
            prefix, _, rest = whole.partition(f'nodes/{node_id}')
            if prefix and Path(prefix.rstrip('/')).resolve() != run:
                return whole
            mapped = view(run, node_id, rest, mapping)
            return str(run / mapped) if prefix else mapped
        return text(NODE_PATH.sub(replace, string), mapping)

    if isinstance(value, str):
        return rewrite(value)
    if isinstance(value, Mapping):
        return {text(key, mapping): present(item, run, mapping) for key, item in value.items()}
    if isinstance(value, list):
        return [present(item, run, mapping) for item in value]
    return value
