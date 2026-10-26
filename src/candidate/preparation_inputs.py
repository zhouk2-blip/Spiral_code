#!/usr/bin/env python3
"""List the upstream checkpoints a slot may inherit, and declare one in its Candidate.

Sources come from the code Parent and its code ancestors, through their public
search preparations only. ``add`` takes the first inheritable artifact in the
configured search-seed order, never a choice by task, result or hidden seed,
and writes fixed identities into the worktree's ``preparation_inputs.json``.
``retained`` lists the cached artifacts archived nodes still depend on.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.evaluator import candidate_bundle
from src.evaluator import prepared_artifact
from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, handoffs, read_json, write_json


def sources(paths, slot):
    snapshot = gp.load_snapshot(paths)
    ticket = handoffs.reservation(paths, snapshot, slot)['ticket']
    view = paths.ledger().view('campaign', snapshot)
    listing = []
    for distance, node_id in enumerate(gp._code_ancestry(view, ticket.get('parent_node_id'))):
        entries = []
        for source in gp.checkpoint_sources(paths, snapshot, node_id):
            manifest = read_json(paths.repo / '.candidate-cache' / source['artifact_id'] / prepared_artifact.MANIFEST_NAME) or {}
            entries.append({**source, 'files': [item['path'] for item in manifest.get('files', [])]})
        listing.append({'node_id': node_id, 'distance': distance, 'sources': entries})
    return listing


def add(paths, slot, name, source_node, files, purpose, partial=None):
    entries = next((entry['sources'] for entry in sources(paths, slot) if entry['node_id'] == source_node), None)
    if entries is None:
        raise ProtocolError(f'{source_node} is not the code Parent or one of its code ancestors')
    chosen = next((entry for entry in entries if entry['inheritable']), None)
    if chosen is None:
        raise ProtocolError(f'{source_node} has no inheritable public search preparation')
    manifest = read_json(paths.repo / '.candidate-cache' / chosen['artifact_id'] / prepared_artifact.MANIFEST_NAME)
    digests = {item['path']: item['sha256'] for item in manifest['files']}
    missing = sorted(set(files) - set(digests))
    if missing:
        raise ProtocolError(f'{missing} are not files of {chosen["artifact_id"][:12]}')
    entry = {'name': name, 'source_node_id': source_node, 'artifact_id': chosen['artifact_id'],
             'content_sha256': chosen['content_sha256'],
             'files': [{'path': path, 'sha256': digests[path]} for path in files], 'purpose': purpose}
    if partial:
        entry['load'] = {'mode': 'partial', 'reason': partial}
    path = paths.repo / '.worktrees' / f'slot-{slot}' / candidate_bundle.PREPARATION_INPUTS
    declaration = read_json(path) or {'schema_version': 1, 'inputs': []}
    declaration['inputs'] = [item for item in declaration['inputs'] if item['name'] != name] + [entry]
    write_json(path, declaration)
    candidate_bundle.read_preparation_inputs(path.parent / 'optimize.py')
    return entry


def retained(paths):
    nodes = sorted((paths.run / 'nodes').glob('*/' + candidate_bundle.PREPARATION_INPUTS))
    declarations = [json.loads(path.read_text()) for path in nodes]
    return sorted(prepared_artifact.retained(paths.repo / '.candidate-cache', declarations))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['sources', 'add', 'retained'])
    parser.add_argument('--repo', type=Path, default=REPO)
    parser.add_argument('--run-tag', required=True)
    parser.add_argument('--slot', type=int)
    parser.add_argument('--name')
    parser.add_argument('--source')
    parser.add_argument('--file', action='append', default=[])
    parser.add_argument('--purpose')
    parser.add_argument('--partial', help='reason for loading only part of the checkpoint')
    args = parser.parse_args()
    paths = gp.Paths(args.repo.resolve(), args.run_tag)
    try:
        if args.command == 'retained':
            result = retained(paths)
        elif args.slot is None:
            parser.error(f'{args.command} requires --slot')
        elif args.command == 'sources':
            result = sources(paths, args.slot)
        else:
            if not (args.name and args.source and args.file and args.purpose):
                parser.error('add requires --name, --source, --file and --purpose')
            result = add(paths, args.slot, args.name, args.source, args.file, args.purpose, args.partial)
    except (ProtocolError, candidate_bundle.CandidateBundleError) as exc:
        raise SystemExit(f'preparation_inputs: {exc}')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
