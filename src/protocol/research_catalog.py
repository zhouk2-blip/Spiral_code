#!/usr/bin/env python3
"""Catalog operations, on-demand experiment queries and read-only historical context replay.

``query`` and ``locate`` are how a research role uses the catalog: as a background
experiment index it asks, alongside the campaign hypothesis tree, for the full history, for
experiments the tree does not hold, or to judge a repeated attempt. Neither loads
the catalog into a request, and neither writes anything. No command here runs an
experiment.
"""
from __future__ import annotations
import argparse
import contextlib
import copy
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.protocol.policy_core import ProtocolError, read_json, write_json
from src.protocol.policy_core import agents, catalog, contexts, evidence, campaign, research
from src.protocol.policy_core.catalog import reviews, maintenance as catalog_maintenance
from src.protocol.policy_core.catalog import query as catalog_query


def preview_request(policy: Path, request: dict, view: dict, snapshot: dict) -> dict:
    ticket = copy.deepcopy(request.get('ticket', {}))
    role = request['role']
    current = catalog.CatalogStore(policy).current()
    if current:
        ticket.setdefault('catalog_version', current['version'])
    node_id = request.get('context', {}).get('node_id')
    if not node_id and ticket.get('ticket_id'):
        completed_analysis = read_json(policy / 'responses' / (ticket['ticket_id'] + '-analyze.json'), {})
        node_id = (completed_analysis.get('verdict') or completed_analysis).get('node_id')
    if node_id and role == 'analyze':
        ticket['node_id'] = node_id
    raw = request['context']
    compact = contexts.compact_context(role, raw, policy, snapshot, ticket, view)
    focus = contexts.compact_focus(request.get('focus', {}), compact)
    artifacts = focus.get('artifacts', {})
    if node_id and (policy.parent / 'nodes' / node_id).is_dir():
        node_dir = policy.parent / 'nodes' / node_id
        artifacts['candidate_source'] = str(node_dir / 'optimize.py')
        artifacts['candidate_directory'] = str(node_dir)
        artifacts['candidate_assets'] = str(node_dir / 'assets.json') if (node_dir / 'assets.json').exists() else None
        artifacts['candidate_dependencies'] = str(node_dir / 'requirements.in') if (node_dir / 'requirements.in').exists() else None
        artifacts['worktree'] = None
        artifacts['this_node_evaluations'] = [str(node_dir / f'seed-{s}') for s in snapshot['settings']['search_seeds'] if (node_dir / f'seed-{s}').is_dir()]
        artifacts['this_node_trajectories'] = [str(p) for s in snapshot['settings']['search_seeds'] for p in sorted((node_dir / f'seed-{s}' / 'trajectories').glob('*.jsonl'))]
        compact['citation_trajectory_paths'] = artifacts['this_node_trajectories']
    elif role == 'blueprint' and artifacts.get('parent_source'):
        artifacts['candidate_source'] = artifacts['parent_source']
        artifacts['worktree'] = None
        artifacts['this_node_evaluations'] = []
        artifacts['this_node_trajectories'] = []
    if role == 'analyze' and current and node_id in current['entries']:
        compact['comparison'] = current['entries'][node_id]['score']
        compact['evidence_layers'] = list(catalog.LAYERS)
    missing = []
    def paths(value):
        if isinstance(value, dict):
            for v in value.values(): paths(v)
        elif isinstance(value, list):
            for v in value: paths(v)
        elif isinstance(value, str) and value.startswith('/') and not Path(value).exists():
            missing.append(value)
    paths(artifacts)
    if focus:
        focus['artifact_gaps'] = missing
        focus['lineage_history_ids'] = focus.pop('siblings', [])
        parent = ticket.get('parent_node_id')
        focus['siblings'] = sorted(nid for nid, n in view['nodes'].items()
                                   if n.get('parent_id') == parent and n.get('lineage_id') == ticket.get('lineage_id')
                                   and nid != node_id) if parent else []
    ticket.pop('research_intent', None)  # original intent is inline in Analyze context, or behind its node pointer
    return {'role': role, 'preview_only': True, 'historical_requested_at': request.get('requested_at'),
            'context': compact, 'focus': focus, 'ticket': ticket,
            'stage_profile': request.get('stage_profile'),
            'source_note': 'Historical task replay with current campaign snapshot and pinned catalog; the original stage_profile remains authoritative. Does not replace the original request.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-tag', required=True)
    parser.add_argument('--repo', type=Path, default=REPO)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('preview', 'build'):
        p = sub.add_parser(name); p.add_argument('--review', type=Path)
    p = sub.add_parser('validate'); p.add_argument('version')
    p = sub.add_parser('publish'); p.add_argument('version')
    p = sub.add_parser('rollback'); p.add_argument('version')
    sub.add_parser('review')
    sub.add_parser('initialize')
    p = sub.add_parser('resolve'); p.add_argument('reference'); p.add_argument('--version')
    p = sub.add_parser('query', help='compact rows for the experiments that match every filter; reads only')
    p.add_argument('--version', help='catalog version to read (default: the published one)')
    p.add_argument('--node', action='append', default=[], help='one experiment node ID; repeatable')
    p.add_argument('--parent', help='experiments whose Parent is this node: what was already tried on it')
    p.add_argument('--lineage'); p.add_argument('--stage')
    p.add_argument('--rounds', help='one round or a range, such as 12 or 12-20')
    p.add_argument('--direction', choices=sorted(catalog.DIRECTIONS))
    p.add_argument('--result', choices=['confirmed', 'refuted', 'inconclusive'], help="Analyze's mechanism result")
    p.add_argument('--mechanism', help='a catalog mechanism ID or a registered signature')
    p.add_argument('--tree-node', help='experiments linked to this campaign hypothesis or a descendant')
    p.add_argument('--not-in-tree', action='store_true', help='experiments without a campaign hypothesis link')
    p.add_argument('--text', help='words to match against mechanisms, findings, observables and conditions')
    p.add_argument('--limit', type=int, default=catalog_query.DEFAULT_LIMIT)
    p.add_argument('--view', choices=['auto', 'labelled', 'real'], default='auto',
                   help='labelled: Objectives as labels and artifacts as views (auto: when the campaign anonymizes)')
    p = sub.add_parser('locate', help="where one experiment's intent, code, results, Analyze report and logs live")
    p.add_argument('node')
    p.add_argument('--view', choices=['auto', 'labelled', 'real'], default='auto')
    p = sub.add_parser('context-preview')
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument('--request', type=Path)
    target.add_argument('--role', choices=['search_policy'])
    args = parser.parse_args(argv)
    if not args.run_tag or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-' for c in args.run_tag) or args.run_tag in {'.', '..'}:
        parser.error('invalid run tag')
    policy = args.repo.resolve() / 'runs' / args.run_tag / 'policy'
    store = catalog.CatalogStore(policy)
    lock = (catalog.publication_lock(policy)
            if args.command not in {'preview', 'resolve', 'validate', 'query', 'locate'} else contextlib.nullcontext())
    with lock:
        return execute(args, policy, store)


def execute(args, policy, store):
    if args.command == 'initialize':
        result = reviews.initialize(policy)
    elif args.command in {'preview', 'build'}:
        response = read_json(args.review) if args.review else None
        if response and store.current():
            catalog_maintenance.validate_review_admission(store.current(), response)
        release = store.build(response)
        result = {'version': release['version'], 'statistics': release['statistics'],
                  'cutoff': release['evidence_cutoff'], 'coverage':release.get('coverage_summary'), 'raw_ledger_writes': 0}
        if args.command == 'build':
            store.stage(release)
            write_json(store.root / 'build_reports' / (release['version'] + '.json'), result)
            result['path'] = str(store.version_dir(release['version']) / 'catalog.json')
    elif args.command == 'validate':
        release = store.load(args.version); result = {'valid': True, 'statistics': release['statistics']}
    elif args.command in {'publish', 'rollback'}:
        result = store.publish(args.version, rollback=args.command == 'rollback')
    elif args.command == 'resolve':
        result = {'reference': args.reference, 'mechanism_ids': store.resolve(args.reference, args.version)}
    elif args.command in {'query', 'locate'}:
        if args.command == 'query':
            result = catalog_query.query(
                policy, version=args.version, nodes=args.node, parent=args.parent, lineage=args.lineage,
                stage=args.stage, rounds=args.rounds, direction=args.direction, result=args.result,
                mechanism=args.mechanism, tree_node=args.tree_node, not_in_tree=args.not_in_tree,
                text=args.text, limit=args.limit)
        else:
            result = catalog_query.locate(policy, args.node)
        if catalog_query.view_for(policy, args.view):
            result = catalog_query.labelled(result, policy)
    else:
        snapshot = read_json(policy / 'snapshot.json')
        view = evidence.Ledger(policy).view('campaign', snapshot)
        if args.command == 'review':
            result = reviews.request_review(policy, snapshot, view, manual=True)
        else:
            if args.request:
                request = read_json(args.request)
                preview = preview_request(policy, request, view, snapshot)
            else:
                # Shape preview only: no lineage is selected and no research state is saved.
                request = {'role': 'search_policy', 'context': {'global_objective': campaign.global_objective(snapshot),
                    'selected_lineage': None, 'current_anchor': None, 'selection_required': True}}
                preview = preview_request(policy, request, view, snapshot)
                state = research.ResearchStore(policy, 'UNSELECTED', catalog.settings(policy)).load()
                preview['context']['research_state'] = {k: state[k] for k in ('goals', 'approaches', 'experiments', 'account', 'blocker')}
                preview['context']['research_state'].update(recent_progress=[], history_path=None)
                preview['context']['research_state']['review_due'] = ['form goals after human lineage selection and profile baseline']
                preview['context']['research_state']['limits'] = {k: v for k, v in catalog.settings(policy).items() if k.startswith(('research_', 'progress_', 'stagnation_', 'max_'))}
                current = store.current() or {}
                preview['context']['initial_evidence_gaps'] = {nid: e['gaps'] + e['open_questions']
                    for nid, e in current.get('entries', {}).items() if e['interpretation_status'] == 'reviewed'}
                preview['source_note'] = 'Code-derived preview: no historical Research in Depth request exists; no lineage selected and no research state written.'
            destination = store.root / 'context_previews' / (args.request.name if args.request else 'search_policy.code-preview.json')
            write_json(destination, preview)
            result = {'role': request['role'], 'before_bytes': args.request.stat().st_size if args.request else None,
                      'after_bytes': destination.stat().st_size, 'preview': str(destination),
                      'before_composition_bytes': {k: len(json.dumps(v, ensure_ascii=False).encode()) for k, v in request.items()} if args.request else None,
                      'context_composition_bytes': {k: len(json.dumps(v, ensure_ascii=False).encode()) for k, v in preview['context'].items()},
                      'composition_bytes': {k: len(json.dumps(v, ensure_ascii=False).encode()) for k, v in preview.items()}}
            write_json(destination.with_suffix('.size.json'), result)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except agents.PendingAgentDecision as exc:
        print(json.dumps({'status': 'pending', 'role': exc.role, 'request': str(exc.request_path), 'response': str(exc.response_path)}))
        raise SystemExit(2)
    except ProtocolError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
