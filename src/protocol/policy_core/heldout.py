"""Held-out evaluation of each Anchor: tracked for the human, never an agent input.

When the repository carries ``data/heldout_tasks.json``, every Anchor in Research in
Depth is evaluated on that suite under fixed seeds before the next round is
planned. The results live under ``runs/RUN_TAG/heldout`` and no agent context
reads them, so they track transfer without steering the search.
"""
from __future__ import annotations

import fcntl
import statistics
from pathlib import Path
from typing import Any

from . import read_json

CONFIG = 'data/heldout_tasks.json'
#: Every Anchor is measured on these seeds of the held-out suite.
SEEDS = tuple(range(8))


def enabled(repo: Path) -> bool:
    return (Path(repo) / CONFIG).is_file()


def tasks(repo: Path) -> tuple[str, ...]:
    """The held-out Objectives, in suite order."""
    config = read_json(Path(repo) / CONFIG, {}) or {}
    return tuple(task['slug'] for task in config.get('tasks', []))


def root(repo: Path, run_tag: str) -> Path:
    return Path(repo) / 'runs' / run_tag / 'heldout'


def running(node_root: Path, seed: int) -> bool:
    """Whether a held-out run for this seed holds its lock right now."""
    lock = Path(node_root) / f'seed-{seed}.lock'
    if not lock.is_file():
        return False
    with lock.open('rb') as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return False


def _seed_result(node_root: Path, seed: int, suite: tuple[str, ...]) -> dict[str, Any] | None:
    """One seed's per-task scores, or None while it still owes a run of the current suite.

    A failed run is a result and is not retried; the tasks it finished still
    count. A successful run that lacks a task of the current suite, because the
    suite grew after it ran, is run again.
    """
    summary = read_json(Path(node_root) / f'seed-{seed}' / 'summary.json')
    if not summary:
        return None
    scores = {task['task']: float(task['final_top1']) for task in summary.get('tasks', [])
              if task.get('status') == 'ok' and task.get('final_top1') is not None}
    if summary.get('status') != 'ok':
        return {'failed': True, 'scores': scores}
    if not set(suite) <= {task.get('task') for task in summary.get('tasks', [])}:
        return None
    return {'failed': False, 'scores': scores}


def _spread(values: list[float]) -> dict[str, Any]:
    return {'n': len(values), 'mean': statistics.fmean(values) if values else None,
            'stdev': statistics.stdev(values) if len(values) > 1 else None}


def record(node_root: Path, suite: tuple[str, ...], node_id: str | None = None) -> dict[str, Any]:
    """Per-task and per-seed scores of one node, failed seeds, and mean and spread of each task."""
    node_root = Path(node_root)
    seeds, failed = {}, []
    for seed in SEEDS:
        result = _seed_result(node_root, seed, suite)
        if result is None:
            continue
        seeds[seed] = result['scores']
        if result['failed']:
            failed.append(seed)
    per_task = {task: _spread([scores[task] for scores in seeds.values() if task in scores]) for task in suite}
    overall = [statistics.fmean(scores[task] for task in suite) for scores in seeds.values()
               if all(task in scores for task in suite)]
    return {'node_id': node_id or node_root.name, 'seeds': seeds, 'failed_seeds': failed,
            'complete': len(seeds) == len(SEEDS), 'tasks': per_task, 'overall': _spread(overall)}


def pending(node_root: Path, suite: tuple[str, ...]) -> list[int]:
    """Seeds without a result for the current suite; a failed seed is a result and is not retried."""
    return [seed for seed in SEEDS if _seed_result(Path(node_root), seed, suite) is None]


def seed_complete(node_root: Path, seed: int, suite: tuple[str, ...]) -> bool:
    """Whether this seed already holds a successful run of the whole suite."""
    result = _seed_result(Path(node_root), seed, suite)
    return result is not None and not result['failed']
