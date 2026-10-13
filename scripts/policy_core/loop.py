"""What one campaign does next, read from its durable state.

``graph_policy.py advance`` performs the deterministic steps itself, through
the same commands the CLI exposes, and returns everything else as work for the
outer orchestrator: run one agent, run one slot command, or wait for a human.
This module keeps no copy of campaign state. The snapshot, the run-control
transactions, the binding journals, the slot files and the request and
response files are the state; here they are only read.
"""
from __future__ import annotations

import contextlib
import fcntl
from typing import Any, Iterator, Mapping

from . import read_json
from . import handoffs

#: What one ``advance`` call reports.
#:   work         the outer orchestrator has agent or slot work to do
#:   waiting      work is underway outside advance (a seed run, a setup)
#:   human        the campaign waits at a human gate
#:   complete     the campaign is locked; nothing remains
#:   unsupported  this boundary is not driven by advance yet; use the named commands
#:   blocked      a step failed or made no progress; the reason says why
#:   busy         another advance holds this campaign
#:   step_limit   the step bound was reached; call advance again
STATUSES = ('work', 'waiting', 'human', 'complete', 'unsupported', 'blocked', 'busy', 'step_limit')

#: Deterministic steps advance performs itself, each through an existing command.
STEPS = ('resume_plan', 'resume_round_close', 'resume_binding', 'close_round', 'plan',
         'reserve_slot', 'bind', 'write_dossiers')

#: Slot states before a smoke run has passed for the bound implementation.
SMOKE_DUE = {'building', 'implemented'}


@contextlib.contextmanager
def exclusive(paths) -> Iterator[bool]:
    """One advance per campaign at a time; a second caller is told, never kept waiting.

    The lock covers only deterministic steps. No agent, seed run or human
    decision is awaited while it is held: advance returns that work instead.
    """
    paths.root.mkdir(parents=True, exist_ok=True)
    with (paths.root / '.advance.lock').open('a+b') as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def slot_state(paths, slot) -> str | None:
    path = paths.slots / f'slot-{int(slot)}.state'
    return path.read_text(encoding='utf-8').strip() if path.is_file() else None


def evaluation(paths, ticket: Mapping[str, Any]) -> tuple[str, Any]:
    """Where a reserved ticket's evaluation stands on its slot.

    One of ``smoke``, ``smoke_running``, ``smoke_failed`` (with the log),
    ``seed`` or ``seed_running`` (with the seed), or ``evaluated`` (with
    whether any seed succeeded). Seeds run one at a time, in ticket order; a
    seed is finished when its execution receipt exists, success or failure.
    """
    staging = handoffs.staging(paths, ticket)
    state = slot_state(paths, ticket['slot'])
    receipts = {seed: read_json(staging / f'seed-{seed}' / 'execution.json') for seed in ticket['seeds']}
    if not any(receipts.values()) and not handoffs.formal_evaluation_started(paths, ticket):
        if state == 'smoke_running':
            return 'smoke_running', None
        if state == 'smoke_failed':
            return 'smoke_failed', staging / 'smoke' / 'smoke.log'
        if state in SMOKE_DUE:
            return 'smoke', None
    for seed in ticket['seeds']:
        if not receipts[seed]:
            return ('seed_running' if state == f'running seed={seed}' else 'seed'), seed
    return 'evaluated', any((receipt or {}).get('status') == 'ok' for receipt in receipts.values())


def outcome(snapshot: Mapping[str, Any], status: str, **fields: Any) -> dict[str, Any]:
    """One advance result: where the campaign stands and what happens next."""
    if status not in STATUSES:
        raise ValueError(f'unknown advance status {status}')
    lineage = (snapshot.get('research_direction') or {}).get('selected_lineage')
    window = ((snapshot['lineages'].get(lineage) or {}).get('exploration_window') or {}) if lineage else {}
    active = int((snapshot.get('active_plan') or {}).get('round', 0))
    return {'status': status, 'stage': snapshot['stage'], 'campaign_status': snapshot['campaign_status'],
            'round': snapshot['round'], 'open_round': active if active > int(snapshot['round']) else None,
            'window': window.get('window_id'), 'work': [], 'waiting': [], **fields}
