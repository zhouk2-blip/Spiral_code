"""Resumable catalog reviews, independent of execution slots and research goals."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from . import ProtocolError, canonical_hash, read_json, utc_now, write_json
from . import agents, contexts, catalog_maintenance as maintenance
from .catalog import CatalogStore, settings


def enabled(policy: Path) -> bool:
    return settings(policy)['enabled'] and (Path(policy) / 'catalog/CURRENT.json').is_file()


def initialize(policy: Path) -> dict[str, Any]:
    """Idempotent catalog initialization used by bootstrap and maintenance CLI."""
    store = CatalogStore(policy)
    current = store.current()
    if current:
        return {'status': 'already_initialized', 'version': current['version']}
    release = store.build({'reason': 'Initial source index; semantic processing is explicitly unread.'})
    version = store.stage(release)
    result = store.publish(version)
    return {**result, 'status': 'initialized', 'version': version}


def review_reasons(policy: Path, snapshot: Mapping[str, Any], *, manual: bool = False) -> list[str]:
    config = settings(policy)
    last = read_json(Path(policy) / 'catalog/reviews/LAST.json', {})
    reasons = ['manual review'] if manual else []
    if int(snapshot['round']) - int(last.get('round', 0)) >= config['catalog_review_interval_rounds']:
        reasons.append('periodic catalog review')
    boundary = (snapshot['stage'] == 'development' and snapshot['campaign_status'] == 'awaiting_human_selection')
    boundary |= snapshot['stage'] == 'development' and not any(l.get('children_used', 0) for l in snapshot['lineages'].values())
    marker = f"{snapshot['stage']}:{snapshot['campaign_status']}"
    if boundary and config['stage_boundary_review'] and last.get('boundary') != marker:
        reasons.append('stage boundary catalog review')
    return reasons


def request_review(policy: Path, snapshot: Mapping[str, Any], view: Mapping[str, Any],
                   *, manual: bool = False) -> dict[str, Any] | None:
    policy = Path(policy)
    pending_path = policy / 'catalog/reviews/PENDING.json'
    pending = read_json(pending_path)
    reasons = review_reasons(policy, snapshot, manual=manual)
    if not pending and not reasons:
        return None
    store = CatalogStore(policy)
    current = store.current()
    if current is None:
        raise ProtocolError('build and publish an initial catalog before requesting review')
    last = read_json(policy / 'catalog/reviews/LAST.json', {})
    if manual and not pending and last.get('version') == current['version'] and last.get('full_history_processed'):
        return {'status': 'already_reviewed', 'version': current['version'], 'reasons': reasons}
    # Publishing CURRENT and recording review completion are separate durable
    # writes. Recover the latter without discarding an already applied response.
    publication = (pending or {}).get('publication')
    if publication and publication['version'] == current['version']:
        return _complete_review(policy, pending, publication)
    if pending and pending['context'].get('catalog_version') != current['version']:
        write_json(policy / 'catalog/reviews/superseded' / (canonical_hash(pending) + '.json'), pending)
        pending = None
        reasons.append('previous review sources were superseded; reinterpret against current catalog')
    if not pending:
        raw = {'role': 'catalog_review', 'round': snapshot['round'], 'review_reasons': reasons,
               'catalog_version': current['version'],
               'review_scope': {'all_node_ids': sorted(view['nodes']),
                                'purpose': 'Review identities, counterexamples, missing coverage, conditions and handoffs; every claim needs a source.'}}
        raw['review_scope'].update(maintenance.scope(current, snapshot))
        raw['review_scope']['carryover'] = current.get('coverage_summary', {})
        raw['review_scope']['full_reclassification'] = manual or any('stage boundary' in reason for reason in reasons)
        raw['review_iteration'] = len(list((policy / 'catalog/reviews/completed').glob('*.json')))
        context = contexts.compact_context('catalog_review', raw, policy, snapshot, view=view)
        # Save request before attempting dispatch so retries resolve the same version.
        pending = {'context': context, 'round': snapshot['round'], 'reasons': reasons,
                   'boundary': f"{snapshot['stage']}:{snapshot['campaign_status']}"}
        write_json(pending_path, pending)
    adapter = agents.FileAdapter(policy / 'catalog/reviews')
    response = agents.request('catalog_review', pending['context'], adapter)
    if response.get('base_version') not in (None, pending['context']['catalog_version']):
        raise ProtocolError('review response cites another catalog version')
    maintenance.validate_review_admission(current, response)
    release = store.build(response)
    version = store.stage(release)
    publication = {'version': version, 'response_hash': canonical_hash(response)}
    pending['publication'] = publication
    write_json(pending_path, pending)
    store.publish(version)
    return _complete_review(policy, pending, publication)


def _complete_review(policy: Path, pending: Mapping[str, Any], publication: Mapping[str, Any]) -> dict[str, Any]:
    version = publication['version']
    coverage = CatalogStore(policy).load(version).get('coverage_summary', {})
    write_json(policy / 'catalog/reviews/LAST.json', {'round': pending['round'],
        'boundary': pending['boundary'], 'version': version, 'response_hash': publication['response_hash'],
        'workflow_completed': True, 'full_history_processed': coverage.get('full_history_processed', False),
        'coverage': coverage})
    # Keep the answered pending record as history; an absent/empty pointer marks completion.
    write_json(policy / 'catalog/reviews/completed' / (canonical_hash(pending) + '.json'), pending)
    write_json(policy / 'catalog/reviews/PENDING.json', None)
    return {'version': version, 'reasons': pending['reasons'], 'workflow_completed': True,
            'full_history_processed': coverage.get('full_history_processed', False), 'coverage': coverage}


def finish_round(policy: Path, snapshot: Mapping[str, Any], view: Mapping[str, Any],
                 curate: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not enabled(policy):
        return None
    store = CatalogStore(policy)
    report = dict(curate or {})
    # Generated handoffs must not mutate the source report after its hash is
    # used in their provenance paths, including an explicit empty handoff map.
    review = copy.deepcopy(report.get('catalog_review') or {})
    review.setdefault('reason', f"Incremental Curate ingestion at round {snapshot['round']}")
    handoffs = {}
    for kind in ('open_questions', 'removable_mechanisms', 'lessons'):
        for item in report.get(kind, []):
            identity = {k: v for k, v in item.items() if k not in {'status', 'reason', 'handoff_id'}} if isinstance(item, dict) else item
            key = (item.get('handoff_id') if isinstance(item, dict) else None) or 'h-' + canonical_hash({'kind': kind, 'item': identity})[:16]
            handoffs[key] = {'kind': kind, 'content': item,
                'status': item.get('status', 'open') if isinstance(item, dict) else 'open',
                'source_node_ids': (item.get('source_node_ids') or item.get('node_ids') or []) if isinstance(item, dict) else [],
                'source': {'round': snapshot['round'], 'curate_hash': canonical_hash(report),
                           'path': 'policy/catalog/curate/' + canonical_hash(report) + '.json'},
                'when_to_read': 'Use in next planning and progress review; preserve applicability conditions.'}
    review.setdefault('handoffs', {}).update(handoffs)
    # A retry after semantic review must not reapply the older incremental
    # interpretation over the reviewer's newer conclusion.
    receipt_path = store.root / 'ingestions' / (canonical_hash({'round': snapshot['round'], 'report': report}) + '.json')
    if not read_json(receipt_path):
        write_json(store.root / 'curate' / (canonical_hash(report) + '.json'), report)
        current = store.current()
        maintenance.validate_review_admission(current, review)
        already_published = (current['evidence_cutoff'].get('sequence') == snapshot.get('sequence') and
            any(change['review_hash'] == canonical_hash(review) for change in current['changes']))
        version = current['version'] if already_published else store.stage(store.build(review))
        if not already_published:
            store.publish(version)
        write_json(receipt_path, {'round': snapshot['round'], 'version': version,
                                  'review_hash': canonical_hash(review)})
    try:
        return request_review(policy, snapshot, view)
    except agents.PendingAgentDecision as exc:
        return {'status': 'review_pending', 'request': str(exc.request_path), 'response': str(exc.response_path)}


def pin_round(policy: Path, round_number: int) -> str | None:
    store = CatalogStore(policy)
    current = store.current()
    if current is None:
        return None
    path = store.root / 'rounds' / f'round-{round_number:04d}.json'
    existing = read_json(path)
    if existing:
        store.load(existing['version'])
        return existing['version']
    write_json(path, {'round': round_number, 'version': current['version'], 'pinned_at': utc_now()})
    return current['version']
