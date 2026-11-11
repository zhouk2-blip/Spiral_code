#!/usr/bin/env python3
"""Read the research knowledge tree, register a scenario, or migrate a catalog into it.

Reading (outline, show, search) is optional for every research role; it is one
source beside web search. Only Curate writes the tree, through its validated
response. The migrate commands move a published catalog in, one family at a time,
and stop for a human review of the screening before anything is applied.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.protocol.policy_core import ProtocolError, read_json
from src.protocol.policy_core import knowledge_campaign
from src.protocol.policy_core import knowledge_migration as migration
from src.protocol.policy_core import knowledge_tree as kt
from src.protocol.policy_core.catalog import CatalogStore


def _read(args) -> int:
    state = kt.KnowledgeTree(args.tree).view(args.seq)
    if args.command == 'outline':
        print(kt.outline(state), end='')
    elif args.command == 'show':
        if kt.resolve(state, args.node) not in state['nodes']:
            raise ProtocolError(f'unknown knowledge node {args.node}')
        print(kt.card(state, args.node), end='')
    else:
        print(json.dumps(kt.search(state, args.situation, args.limit), indent=2, ensure_ascii=False))
    return 0


def _policy(run_tag):
    return REPO / 'runs' / run_tag / 'policy'


def _release(run_tag):
    release = CatalogStore(_policy(run_tag)).current()
    if not release:
        raise ProtocolError(f'{run_tag} has no published catalog to migrate')
    return release


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    readers = []
    readers.append(commands.add_parser('outline', help='every active node, one line each'))
    show = commands.add_parser('show', help="one node's card")
    show.add_argument('node')
    readers.append(show)
    find = commands.add_parser('search', help='nodes that address a described research situation')
    find.add_argument('situation')
    find.add_argument('--limit', type=int, default=10)
    readers.append(find)
    for reader in readers:
        reader.add_argument('--tree', type=Path, required=True, help='knowledge tree directory')
        reader.add_argument('--seq', type=int, help='read the tree as it stood after this patch (default: latest)')
    join = commands.add_parser('enable', help='join a campaign to a knowledge tree and register its scenario')
    join.add_argument('--run-tag', required=True)
    join.add_argument('--tree', required=True, help='tree directory, relative to the repository or absolute')
    join.add_argument('--scenario', type=Path, required=True,
                      help='JSON with scenario_id, domain, summary, objective and prior_data')
    join.add_argument('--no-read-foreign', action='store_true', help="read only this campaign's insights")
    join.add_argument('--read-only', action='store_true', help='read the tree but never write it')
    scenario = commands.add_parser('register-scenario', help='record a scenario description once')
    scenario.add_argument('--tree', type=Path, required=True)
    scenario.add_argument('--file', type=Path, required=True)
    prepare = commands.add_parser('migrate-prepare', help='write one Curate migration request per catalog family')
    prepare.add_argument('--run-tag', required=True)
    prepare.add_argument('--scenario-id', required=True)
    prepare.add_argument('--out', type=Path, required=True, help='migration working directory')
    review = commands.add_parser('migrate-report', help='write the screening report a human reviews')
    review.add_argument('--out', type=Path, required=True)
    commit = commands.add_parser('migrate-apply', help='append the reviewed migration and write the run alias table')
    commit.add_argument('--run-tag', required=True)
    commit.add_argument('--out', type=Path, required=True)
    commit.add_argument('--tree', type=Path, required=True)
    args = parser.parse_args()
    terms = migration.objective_terms(REPO)
    try:
        if args.command in {'outline', 'show', 'search'}:
            return _read(args)
        if args.command == 'enable':
            policy = _policy(args.run_tag)
            snapshot = read_json(policy / 'snapshot.json')
            if not snapshot:
                raise ProtocolError(f'{args.run_tag} has no campaign snapshot')
            print(json.dumps(knowledge_campaign.enable(policy, snapshot, tree_path=args.tree,
                                                       authored=read_json(args.scenario),
                                                       read_foreign=not args.no_read_foreign,
                                                       write=not args.read_only), indent=2))
        elif args.command == 'register-scenario':
            print(json.dumps(kt.KnowledgeTree(args.tree).register_scenario(read_json(args.file), forbidden_terms=terms)))
        elif args.command == 'migrate-prepare':
            written = migration.prepare(_release(args.run_tag), args.out, campaign=args.run_tag,
                                        scenario_id=args.scenario_id, terms=terms)
            print(json.dumps({'requests': [str(path) for path in written],
                              'responses': str(args.out / 'responses')}, indent=2))
        elif args.command == 'migrate-report':
            path = args.out / 'screening.md'
            path.write_text(migration.report(migration.load_pairs(args.out)), encoding='utf-8')
            print(path)
        else:
            result = migration.apply(kt.KnowledgeTree(args.tree), migration.load_pairs(args.out),
                                     alias_path=_policy(args.run_tag) / 'knowledge/aliases.json',
                                     release=_release(args.run_tag), terms=terms)
            print(json.dumps(result, indent=2))
    except ProtocolError as exc:
        print(f'knowledge_tree: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
