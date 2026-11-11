"""Objective anonymity for the roles that design the optimizer.

The optimizer never learns which Objective it is optimizing, so the agents that
design it should not either: a name invites Objective-specific chemistry into a
general algorithm. Idea, draft, improve, debug and Search Policy read their
requests with every Objective replaced by a stable label (``objective-A`` in the
campaign's task order) and every evaluation artifact under ``nodes/`` replaced by
an anonymized view under ``policy/views/``. Large files are hard-linked; small
text files are copied with the names replaced.

An Objective answers to more than its slug. The same name written with other
separators is derived here, because no such form is an ordinary word. A *part*
of a slug is not derived: ``median`` is a statistic and ``hop`` is a chemical
move, while ``sitagliptin`` and ``drd2`` name Objectives and nothing else. Only
a person can tell those apart, so the benchmark files declare the parts that
identify an Objective as that task's ``aliases``. :func:`audit` then refuses a
request in which any declared name survived, which makes a missed form a stopped
round instead of a silently task-aware optimizer - though it can only see the
names the benchmark listed.

Only the request is anonymized. Validation and the ledger keep the real names,
and the few checks that compare text an agent copied from its request with the
frozen original compare both through the same labels (:func:`same`).

A request hands over no handle on a store that still names the Objectives: the
ledger, observation and cluster templates are withheld from a design role, whose
request already carries their content labelled, and the catalog is served as an
anonymized copy (:func:`file_view`). A run log stays linked, names and all,
because hundreds of megabytes carry a name or two.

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
#: What :func:`catalog.excerpt` appends where it cut a string. A name it cut
#: through survives as a prefix no word-boundary pattern can recognize, so the
#: token immediately before this marker is checked against the names directly.
TRUNCATION_MARK = ' … [full text in source]'
_TRUNCATED = re.compile(r'([A-Za-z0-9_-]+)(?=' + re.escape(TRUNCATION_MARK) + r')')


def _variants(slug: str) -> list[str]:
    """The same slug written with its separators changed.

    A name an agent typed as ``median-2``, ``median2`` or ``median 2`` is the
    same Objective as ``median_2``, and none of those forms is an English word,
    so deriving them is safe. A *part* of a slug is not: ``median`` is a
    statistic and ``hop`` is a chemical move, and labelling either would corrupt
    ordinary text. A part that does identify an Objective, like ``sitagliptin``
    or ``drd2``, is declared as an alias instead, because only a person can tell
    the two cases apart.
    """
    forms = {slug}
    if '_' in slug or '-' in slug:
        plain = slug.replace('-', '_')
        forms.update({plain, plain.replace('_', '-'), plain.replace('_', ''), plain.replace('_', ' ')})
    return sorted(forms)


def labels(task_ids: Iterable[str], held_out: Iterable[str] = (),
           aliases: Mapping[str, Iterable[str]] | None = None) -> dict[str, str]:
    """A stable label per searched Objective, in task order; held-out names share one label.

    Each Objective contributes its slug, the same slug with its separators
    changed, and whatever aliases the benchmark declares for it.
    """
    aliases = aliases or {}
    mapping: dict[str, str] = {}
    for index, task in enumerate(task_ids):
        label = f'objective-{chr(ord("A") + index)}'
        for name in [*_variants(task), *aliases.get(task, ())]:
            mapping[name] = label
    for task in held_out:
        for name in [*_variants(task), *aliases.get(task, ())]:
            mapping.setdefault(name, HELD_OUT_LABEL)
    return mapping


def _declared(repo: Path) -> dict[str, list[str]]:
    """Aliases each benchmark file declares for its tasks."""
    declared: dict[str, list[str]] = {}
    for name in ('data/benchmark_tasks.json', 'data/heldout_tasks.json'):
        for task in (read_json(Path(repo) / name) or {}).get('tasks', []):
            if task.get('aliases'):
                declared.setdefault(str(task['slug']), []).extend(str(a) for a in task['aliases'])
    return declared


def for_campaign(policy: Path, snapshot: Mapping[str, Any]) -> dict[str, str]:
    repo = Path(policy).resolve().parents[2]
    held = [task['slug'] for task in (read_json(repo / 'data/heldout_tasks.json') or {}).get('tasks', [])]
    return labels(snapshot['settings']['task_ids'], held, _declared(repo))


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

    def cut(match):
        """A name the excerpt marker cut in half: ``deco_hop`` left as ``deco_h``."""
        token = match.group(1).lower()
        for name, label in lowered.items():
            if len(token) < len(name) and name.startswith(token):
                return label
        return match.group(1)

    value = _TRUNCATED.sub(cut, value)
    return pattern.sub(lambda match: lowered[match.group(1).lower()], value)


def audit(value: Any, mapping: Mapping[str, str]) -> list[str]:
    """Every real Objective name still readable in an anonymized value.

    A leak here is a defect, not a judgement call, so the caller refuses to
    write the request rather than hand a design role a name. It can only see
    names the benchmark declared: an Objective an agent referred to by a word
    nobody listed stays invisible to this check, which is why the aliases are
    part of the benchmark description and not a heuristic.
    """
    pattern = _pattern(mapping)
    if pattern is None:
        return []
    import json as _json
    found = {match.group(1).lower() for match in pattern.finditer(_json.dumps(value, default=str))}
    return sorted(found)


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


def file_view(run: Path, relative: str, mapping: Mapping[str, str]) -> str:
    """The view path of one structured evidence file, anonymized rather than linked.

    :data:`TEXT_LIMIT` exists for run logs: hundreds of megabytes carrying a
    name or two, where a copy costs minutes and buys almost nothing, so they
    stay linked. A catalog or a ledger record is the opposite - the names are
    what it is made of - and handing a design role a link to the original would
    undo the labelling of everything quoted from it. Those are anonymized at any
    size, and rebuilt only when the source is newer, so a published catalog
    costs its one pass per version instead of one per request.

    The caller chooses what counts as structured evidence; nothing here guesses.
    """
    run = Path(run)
    source = run / relative
    target_relative = Path('policy/views/_store') / text(str(relative), mapping)
    target = run / target_relative
    if source.is_file() and not (
        target.is_file() and target.stat().st_mtime >= source.stat().st_mtime
    ):
        _copy_text(source, target, mapping)
    return target_relative.as_posix()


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
