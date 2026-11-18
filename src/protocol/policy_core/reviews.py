"""Resumable catalog reviews, independent of execution slots and research goals."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from . import ProtocolError, canonical_hash, read_json, utc_now, write_json
from . import agents, campaign, contexts, knowledge, knowledge_campaign, catalog_maintenance as maintenance
from .catalog import CatalogStore, LedgerChanged, settings
from .research import SCIENTIFIC_LAYERS



def _reviews(policy) -> Path:
    """Where historical review requests, responses and their journal live."""
    return Path(policy) / 'catalog' / 'reviews'

def enabled(policy: Path) -> bool:
    if not (Path(policy) / 'catalog/CURRENT.json').is_file():
        return False
    return settings(policy)['enabled'] or 'hypothesis_tree' in read_json(Path(policy) / 'snapshot.json', {})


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


SCOPE_KINDS = ('families', 'mechanisms', 'nodes', 'compositions')


def _anchors_to_check(snapshot: Mapping[str, Any], config: Mapping[str, Any]) -> list[str]:
    """Anchors whose component attribution must be known: the Depth or Finetune Anchor, and gate Anchors."""
    if snapshot['stage'] in {'research_in_depth', 'finetune'}:
        lineage = (snapshot.get('research_direction') or {}).get('selected_lineage')
        anchor = snapshot['lineages'].get(lineage, {}).get('anchor')
        return [anchor] if anchor else []
    # The two Discovery boundaries: the screen that names the finalists, before
    # any of them spent improvement budget, and the human gate that follows it.
    # A campaign recorded with a Development stage waits at that same gate.
    if snapshot['stage'] not in {'discovery', 'development'}:
        return []
    improving = [l for l in snapshot['lineages'].values() if l.get('state') == 'discovery_improving']
    screened = bool(snapshot.get('discovery_screen')) and bool(improving) and not any(
        campaign.improvement_children_used(l) for l in improving)
    boundary = snapshot['campaign_status'] == 'awaiting_human_selection' or screened
    if boundary and config['stage_boundary_review']:
        return sorted({l['anchor'] for l in snapshot['lineages'].values() if l.get('anchor')})
    return []


#: Most nodes one historical review reads; the rest of the due scope waits for later requests.
REVIEW_NODE_LIMIT = 24
REASONS = {'compositions': 'Anchor component attribution needs review',
           'ambiguous': 'contribution identity is ambiguous after a merge or split',
           'conflicts': 'evidence conflicts across experiments with an unprocessed synthesis',
           'stale': 'interpretations predate changed evidence'}


def _fingerprint(release: Mapping[str, Any], kind: str, ident: str) -> str | None:
    """The evidence a scoped object had when a review was asked to read it."""
    entries = release['entries']
    if kind in {'nodes', 'compositions'} and ident not in entries:
        return None
    if kind == 'nodes':
        return entries[ident].get('evidence_revision') or canonical_hash(entries[ident].get('variant'))
    if kind == 'compositions':
        variant = entries[ident]['variant']
        return canonical_hash([variant.get('code_hash'), variant.get('source_sha256')])
    if kind == 'mechanisms':
        return canonical_hash(sorted([entry['node_id'], entry.get('evidence_revision'),
                                      [entry['claims'][layer]['status'] for layer in SCIENTIFIC_LAYERS]]
                                     for entry in entries.values() if ident in entry['mechanism_ids']))
    return None


def _fingerprints(release: Mapping[str, Any], scope: Mapping[str, list]) -> dict[str, dict[str, str]]:
    return {kind: {ident: fingerprint for ident in scope.get(kind, [])
                   if (fingerprint := _fingerprint(release, kind, ident))} for kind in SCOPE_KINDS}


def _already_reviewed(policy: Path) -> dict[str, set[tuple[str, str]]]:
    """Objects, with their evidence, that a completed historical review already had in scope."""
    seen = {kind: set() for kind in SCOPE_KINDS}
    for path in sorted((_reviews(policy) / 'completed').glob('*.json')):
        for kind, rows in (read_json(path, {}).get('fingerprints') or {}).items():
            seen.setdefault(kind, set()).update(rows.items())
    return seen


def review_due(policy: Path, snapshot: Mapping[str, Any], *, manual: bool = False) -> tuple[list[str], dict]:
    """Evidence that calls for a scoped historical review, and the next bounded scope.

    No round count triggers a review, and ordinary new evidence is the
    incremental Curate's work. A review is due when an Anchor's component
    attribution was never read or must be rechecked, when a contribution
    identity is ambiguous, when one mechanism's evidence conflicts across
    experiments after new evidence reopened its synthesis, or when an
    interpretation predates changed sources; a human request reviews
    everything. Each object is asked about once per state of its evidence, and
    one request reads at most REVIEW_NODE_LIMIT nodes: the remainder is listed
    as deferred and becomes a later request, never one giant call.
    """
    release = CatalogStore(policy).current()
    if release is None:
        return (['manual review'] if manual else []), {kind: [] for kind in SCOPE_KINDS}
    if manual:
        return ['manual review'], maintenance.scope(release, snapshot)
    entries, coverage = release['entries'], release.get('review_coverage', {})
    reviewed = _already_reviewed(policy)

    def due(kind, ident):
        return (ident, _fingerprint(release, kind, ident)) not in reviewed[kind]

    def unprocessed(kind, ident):
        return coverage.get(kind, {}).get(ident, {}).get('status') not in maintenance.PROCESSED
    # Units in priority order: what the next decision depends on first.
    units = []
    recheck = {ident for ident, row in coverage.get('compositions', {}).items() if row.get('status') == 'needs_recheck'}
    unread = {anchor for anchor in _anchors_to_check(snapshot, settings(policy))
              if anchor in entries and unprocessed('compositions', anchor)}
    units += [('compositions', {'compositions': {anchor}}) for anchor in sorted(recheck | unread)
              if anchor in entries and due('compositions', anchor)]
    units += [('ambiguous', {'nodes': {nid}}) for nid, entry in sorted(entries.items())
              if (entry.get('contribution') or {}).get('target_identity_unresolved')
              and unprocessed('nodes', nid) and due('nodes', nid)]
    for mid in sorted(maintenance.active(release['mechanisms'])):
        members = [entry for entry in entries.values() if mid in entry['mechanism_ids']]
        # New evidence reopened a synthesis that had been processed; an unread
        # backlog of mixed legacy evidence is not by itself a conflict.
        conflict = any({'supported', 'counterexample'} <= {entry['claims'][layer]['status'] for entry in members}
                       for layer in SCIENTIFIC_LAYERS)
        if conflict and coverage.get('mechanisms', {}).get(mid, {}).get('status') == 'needs_recheck' and due('mechanisms', mid):
            units.append(('conflicts', {'mechanisms': {mid}, 'nodes': {entry['node_id'] for entry in members}}))
    units += [('stale', {'nodes': {nid}, 'mechanisms': set(entry['mechanism_ids'])})
              for nid, entry in sorted(entries.items()) if entry.get('interpretation_stale') and due('nodes', nid)]
    scope, chosen, deferred = {kind: set() for kind in SCOPE_KINDS}, set(), {}
    for reason, unit in units:
        nodes = scope['nodes'] | unit.get('nodes', set())
        if chosen and len(nodes) > REVIEW_NODE_LIMIT:
            deferred[REASONS[reason]] = deferred.get(REASONS[reason], 0) + 1
            continue
        chosen.add(reason)
        for kind, ids in unit.items():
            scope[kind] |= ids
    reasons = [REASONS[reason] for reason in REASONS if reason in chosen]
    scope = {kind: sorted(ids) for kind, ids in scope.items()}
    if deferred:
        scope['deferred'] = deferred
    return reasons, scope


def request_review(policy: Path, snapshot: Mapping[str, Any], view: Mapping[str, Any],
                   *, manual: bool = False) -> dict[str, Any] | None:
    policy = Path(policy)
    if 'hypothesis_tree' in snapshot:
        return ({'status': 'experiment_index', 'research_view': 'graph_policy.py hypotheses'}
                if manual else None)
    if not manual and knowledge_campaign.enabled(policy):
        # The knowledge tree is the curated record; the catalog is an internal
        # index Curate no longer classifies, so nothing triggers a review of it.
        return None
    pending_path = _reviews(policy) / 'PENDING.json'
    pending = read_json(pending_path)
    reasons, scope = review_due(policy, snapshot, manual=manual)
    if not pending and not reasons:
        return None
    store = CatalogStore(policy)
    current = store.current()
    if current is None:
        raise ProtocolError('build and publish an initial catalog before requesting review')
    last = read_json(_reviews(policy) / 'LAST.json', {})
    if manual and not pending and last.get('version') == current['version'] and last.get('full_history_processed'):
        return {'status': 'already_reviewed', 'version': current['version'], 'reasons': reasons}
    # Publishing CURRENT and recording review completion are separate durable
    # writes. Recover the latter without discarding an already applied response.
    publication = (pending or {}).get('publication')
    if publication and publication['version'] == current['version']:
        return _complete_review(policy, pending, publication)
    if pending and pending['context'].get('catalog_version') != current['version']:
        write_json(_reviews(policy) / 'superseded' / (canonical_hash(pending) + '.json'), pending)
        pending = None
        if not reasons:
            return None
        reasons.append('previous review sources were superseded; reinterpret against current catalog')
    if not pending:
        # Curate's historical_review mode: frozen reasons, bounded scope, open
        # gaps and version; what did not fit is named as deferred, not read.
        coverage = current.get('review_coverage', {})
        raw = {'role': 'curate', 'mode': 'historical_review', 'round': snapshot['round'],
               'review_reasons': reasons, 'catalog_version': current['version'],
               'review_scope': {**scope, 'all_node_ids': sorted(view['nodes']),
                                'purpose': 'Review only this scope: identities, counterexamples, attribution, '
                                           'conditions and findings; every claim needs a source. Deferred '
                                           'objects are a later request.',
                                'carryover': current.get('coverage_summary', {}), 'full_reclassification': manual},
               'open_questions': {kind: {ident: coverage.get(kind, {}).get(ident, {}).get('gaps', [])
                                         for ident in scope[kind]} for kind in SCOPE_KINDS},
               'review_iteration': len(list((_reviews(policy) / 'completed').glob('*.json')))}
        context = contexts.compact_context('curate', raw, policy, snapshot, view=view)
        # Save request before attempting dispatch so retries resolve the same version.
        pending = {'context': context, 'round': snapshot['round'], 'reasons': reasons,
                   'fingerprints': _fingerprints(current, scope),
                   'boundary': f"{snapshot['stage']}:{snapshot['campaign_status']}"}
        write_json(pending_path, pending)
    adapter = agents.FileAdapter(_reviews(policy))
    response = agents.request('curate', pending['context'], adapter, sources_root=policy.parent)
    try:
        if response.get('base_version') not in (None, pending['context']['catalog_version']):
            raise ProtocolError('review response cites another catalog version')
        maintenance.validate_review_admission(current, response)
        release = store.build(response)
    except LedgerChanged:
        raise
    except ProtocolError as exc:
        # A review the catalog refuses returns to Curate with the reason, like
        # any refused response; a ledger change mid-build is not its fault.
        exc.role = 'curate'
        exc.request_path, exc.response_path = adapter.locate('curate', pending['context'])
        raise
    version = store.stage(release)
    publication = {'version': version, 'response_hash': canonical_hash(response)}
    pending['publication'] = publication
    write_json(pending_path, pending)
    store.publish(version)
    return _complete_review(policy, pending, publication)


def resolve_due(policy: Path, snapshot: Mapping[str, Any], view: Mapping[str, Any]) -> None:
    """Apply each answered review and request the next due one before planning goes on.

    A completed request can leave deferred scope due; planning between two
    requests would ask Search Policy against a catalog the next one replaces.
    """
    while request_review(policy, snapshot, view) is not None:
        pass


def _complete_review(policy: Path, pending: Mapping[str, Any], publication: Mapping[str, Any]) -> dict[str, Any]:
    version = publication['version']
    coverage = CatalogStore(policy).load(version).get('coverage_summary', {})
    write_json(_reviews(policy) / 'LAST.json', {'round': pending['round'],
        'boundary': pending['boundary'], 'version': version, 'response_hash': publication['response_hash'],
        'workflow_completed': True, 'full_history_processed': coverage.get('full_history_processed', False),
        'coverage': coverage})
    # Keep the answered pending record as history; an absent/empty pointer marks completion.
    write_json(_reviews(policy) / 'completed' / (canonical_hash(pending) + '.json'), pending)
    write_json(_reviews(policy) / 'PENDING.json', None)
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
    # One finding record per lesson, open question or removable mechanism; the
    # planning handoff is a view of these records, cited by the same IDs.
    findings = {identifier: {**finding, 'source': {'round': snapshot['round'], 'curate_hash': canonical_hash(report),
                                                   'path': 'policy/catalog/curate/' + canonical_hash(report) + '.json'},
                             'when_to_read': 'Use in next planning and progress review; preserve applicability conditions.'}
                for identifier, finding in knowledge.findings_from_report(report).items()}
    review.setdefault('handoffs', {}).update(findings)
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
    path = store.round_path(round_number)
    existing = read_json(path)
    if existing:
        store.load(existing['version'])
        return existing['version']
    write_json(path, {'round': round_number, 'version': current['version'], 'pinned_at': utc_now()})
    return current['version']
