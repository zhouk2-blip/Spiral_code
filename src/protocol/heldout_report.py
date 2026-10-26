#!/usr/bin/env python3
"""Summarize held-out evaluations of a run's Anchors; for the human only, never an agent input."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.protocol.policy_core import heldout, read_json  # noqa: E402


def report(repo: Path, run_tag: str) -> list[dict]:
    root = heldout.root(repo, run_tag)
    snapshot = read_json(repo / 'runs' / run_tag / 'policy' / 'snapshot.json', {})
    became = {}
    for lineage in snapshot.get('lineages', {}).values():
        for entry in lineage.get('anchor_history', []):
            became.setdefault(entry.get('anchor'), entry.get('round'))
    suite = heldout.tasks(repo)
    rows = [heldout.record(path, suite) for path in sorted(root.glob('n-*')) if path.is_dir()]
    for row in rows:
        row['anchor_since_round'] = became.get(row['node_id'])
    return sorted(rows, key=lambda row: (row['anchor_since_round'] is None, row['anchor_since_round'] or 0))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-tag', required=True)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    rows = report(REPO, args.run_tag)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    def cell(stats):
        if stats['mean'] is None:
            return 'n/a'
        return f"{stats['mean']:.4f}" + ('' if stats['stdev'] is None else f" ± {stats['stdev']:.4f}") + f" (n={stats['n']})"
    for row in rows:
        print(f"{row['node_id']}  anchor since round {row['anchor_since_round']}  "
              f"{len(row['seeds'])}/{len(heldout.SEEDS)} seeds"
              + (f"  failed {row['failed_seeds']}" if row['failed_seeds'] else ''))
        for task, stats in row['tasks'].items():
            print(f"  {task:<20} {cell(stats)}")
        print(f"  {'mean of tasks':<20} {cell(row['overall'])}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
