"""Run-control transactions for plan registration and round close.

They belong to campaign control, not to the knowledge catalog, so they are
written under ``policy/transactions/`` whether or not a catalog is enabled.
Records written before this separation stay in ``catalog/plan_transactions``
and ``catalog/round_transactions``. Every reader comes through this module,
which prefers the current location and never moves or rewrites a historical
record: finishing a historical transaction writes its completed copy here.

A plan transaction is ``{base_sequence, plan, research_state}``. A round-close
transaction is ``{base_sequence, snapshot, results, curate, shortlists,
anchors, event, detail}`` plus ``result`` once its post-commit work is done.
"""
from __future__ import annotations

from pathlib import Path

from . import read_json, write_json

LOCATIONS = {
    'plan': ('transactions/plans', 'catalog/plan_transactions'),
    'close': ('transactions/rounds', 'catalog/round_transactions'),
}


def path(root, kind, round_number):
    """Where a new or completed transaction of this kind is written."""
    return Path(root) / LOCATIONS[kind][0] / f'round-{int(round_number):04d}.json'


def locate(root, kind, round_number):
    """The authoritative record of one round's transaction, if any."""
    for directory in LOCATIONS[kind]:
        candidate = Path(root) / directory / f'round-{int(round_number):04d}.json'
        if candidate.is_file():
            return candidate
    return None


def read(root, kind, round_number):
    location = locate(root, kind, round_number)
    return read_json(location) if location else None


def write(root, kind, round_number, record):
    write_json(path(root, kind, round_number), record)
    return path(root, kind, round_number)
