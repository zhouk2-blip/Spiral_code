"""Identity lifecycle, review coverage and navigation for the existing catalog.

These checks establish provenance and workflow completeness, not semantic
equivalence. Equivalence decisions remain explicit, sourced reviewer judgments.
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

from .. import ProtocolError, canonical_hash

READ_STATES = {'unread', 'needs_recheck', 'inspected_unresolved', 'interpreted'}
PROCESSED = {'inspected_unresolved', 'interpreted'}


def _composition_current(release, nid, record):
    """Whether a composition review describes the Anchor's current implementation."""
    variant = release['entries'][nid]['variant']
    return record.get('code_hash') == variant['code_hash'] and record.get('source_sha256') == variant.get(
        'source_sha256'
    )


def active(records):
    return {key: value for key, value in records.items() if value.get('lifecycle', 'active') == 'active'}


def scope(release, snapshot):
    return {
        'families': sorted(active(release['families'])),
        'mechanisms': sorted(active(release['mechanisms'])),
        'nodes': sorted(release['entries']),
        'compositions': sorted(
            {l['anchor'] for l in snapshot.get('lineages', {}).values() if l.get('anchor')}
        ),
    }


def validate_selection(release, selection, targets, *, new_family_ids=()):
    if not isinstance(selection, dict) or not selection.get('reason') or not selection.get('distinction'):
        raise ProtocolError(
            'catalog identity admission requires a search decision, reason and substantive distinction'
        )
    if selection.get('catalog_version') != release['version']:
        raise ProtocolError('identity admission searched a different catalog version')
    mids, families = active(release['mechanisms']), active(release['families'])
    nearest = selection.get('nearest_mechanism_ids', [])
    if mids and not nearest:
        raise ProtocolError('inspect the nearest existing mechanisms before creating an identity')
    if any(not resolve_reference(release, mid) for mid in nearest):
        raise ProtocolError('identity admission cites an unknown nearest mechanism')
    if set(selection.get('nearest_family_ids', [])) - set(families):
        raise ProtocolError('identity admission cites an inactive or unknown family')
    choice = selection.get('choice')
    known = all(resolve_reference(release, target) for target in targets)
    if choice in {'reuse', 'variant'} and not known:
        raise ProtocolError('reuse or variant must resolve an existing mechanism identity')
    if choice == 'variant' and not selection.get('variant_description'):
        raise ProtocolError('a variant decision needs the implementation difference')
    if choice == 'new_mechanism' and not (set(selection.get('family_ids', [])) & set(families)):
        raise ProtocolError('a new mechanism must name an existing family or explicitly propose a new family')
    if choice == 'new_family' and not (selection.get('family_ids') and selection.get('family_reason')):
        raise ProtocolError('a new family needs its boundary and why existing families cannot contain it')
    if new_family_ids and set(selection.get('family_ids', [])) - set(families) - set(new_family_ids):
        raise ProtocolError('identity admission names an undeclared new family')
    if choice not in {'reuse', 'variant', 'new_mechanism', 'new_family'}:
        raise ProtocolError('unknown catalog identity admission choice')
    if choice in {'reuse', 'variant'} and set(selection.get('family_ids', [])) - set(families):
        raise ProtocolError('existing identity selection cannot silently create a family')


def validate_review_admission(release, review):
    """Used at both semantic-agent ingestion boundaries, not only in prompts."""
    decisions = review.get('identity_decisions', {})
    new_families = {f['family_id'] for f in review.get('families', [])} - set(release['families'])
    for mechanism in review.get('mechanisms', []):
        mid = mechanism['mechanism_id']
        if mid not in release['mechanisms']:
            validate_selection(release, decisions.get(mid), [mid], new_family_ids=new_families)
    for family in new_families:
        decision = decisions.get(family)
        validate_selection(release, decision, [], new_family_ids=new_families)
        if decision['choice'] != 'new_family':
            raise ProtocolError('new family admission must explicitly compare existing family boundaries')


def enrich(release, previous, review, snapshot):
    """Apply sourced maintenance metadata without erasing old catalog objects."""
    previous = previous or {}
    release['schema_version'] = 2
    release['research_questions'] = copy.deepcopy(previous.get('research_questions', {}))
    release['research_questions'].update(copy.deepcopy(review.get('research_questions', {})))
    release['family_mappings'] = copy.deepcopy(previous.get('family_mappings', {}))
    for kind in ('mechanisms', 'families'):
        for ident, targets in review.get('retirements', {}).get(kind, {}).items():
            records = release[kind]
            if ident not in records or not targets or set(targets) - set(records) or ident in targets:
                raise ProtocolError(
                    'retirement requires an existing identity and distinct replacement targets'
                )
            records[ident]['lifecycle'] = 'retired'
            records[ident]['replaced_by'] = list(targets)
            records[ident]['retirement_reason'] = review['reason']
            mapping = release['mappings'] if kind == 'mechanisms' else release['family_mappings']
            mapping[ident] = list(targets)
    for kind in ('families', 'mechanisms'):
        for ident, item in release[kind].items():
            item.setdefault('lifecycle', 'active')
    for entry in release['entries'].values():
        entry['mechanism_ids'] = sorted(
            {mid for ref in entry['mechanism_ids'] for mid in resolve_reference(release, ref)}
        )
        for mid in entry['mechanism_ids']:
            aliases = release['mechanisms'][mid].setdefault('aliases', [])
            signature = entry.get('original', {}).get('signature')
            if signature and signature not in aliases:
                aliases.append(signature)
        contribution = entry['contribution']
        resolved = [resolve_reference(release, ref) for ref in contribution.get('target_mechanism_ids', [])]
        contribution['resolved_target_mechanism_ids'] = sorted({mid for group in resolved for mid in group})
        contribution['target_identity_unresolved'] = any(len(group) != 1 for group in resolved)
        # Preserve the registered historical contribution target as an alias;
        # contribution_status resolves it and detects an ambiguous split.
    # Normalize targets in this very build, not one rebuild later. Historical
    # mappings and reasons remain in earlier immutable versions and changes.
    release['mappings'] = {ref: resolve_reference(release, ref) for ref in release['mappings']}
    for mid, item in active(release['mechanisms']).items():
        item['family_ids'] = sorted(
            {fid for ref in item.get('family_ids', []) for fid in resolve_family(release, ref)}
        )
        item['source_nodes'] = sorted(
            set(item.get('source_nodes', []))
            | {nid for nid, entry in release['entries'].items() if mid in entry['mechanism_ids']}
        )
    release['composition_reviews'] = copy.deepcopy(previous.get('composition_reviews', {}))
    release['composition_reviews'].update(copy.deepcopy(review.get('composition_reviews', {})))
    ambiguous_compositions = set()
    for nid, composition in release['composition_reviews'].items():
        components = []
        for component in composition.get('components', []):
            resolved = resolve_reference(release, component['mechanism_id'])
            if len(resolved) == 1:
                component['mechanism_id'] = resolved[0]
                components.append(component)
            else:
                # A merge preserves a checked identity; a split requires the
                # reviewer to inspect which replacement is actually present.
                question = 'Resolve Anchor component ' + component['mechanism_id'] + ' after identity split.'
                unknowns = composition.setdefault('unknowns', [])
                if question not in unknowns:
                    unknowns.append(question)
                ambiguous_compositions.add(nid)
                composition['status'] = 'partial'
        composition['components'] = components
        if composition.get('status') == 'complete':
            release['retained_compositions'][nid] = sorted(
                {
                    component['mechanism_id']
                    for component in composition.get('components', [])
                    if component['state'] in {'retained', 'modified'}
                }
            )
        else:
            release['retained_compositions'].pop(nid, None)
    for nid, identities in release['retained_compositions'].items():
        release['retained_compositions'][nid] = sorted(
            {mid for ref in identities for mid in resolve_reference(release, ref)}
        )
    coverage = copy.deepcopy(previous.get('review_coverage', {}))
    for nid in ambiguous_compositions:
        records = coverage.setdefault('compositions', {})
        records[nid] = {
            **records.get(nid, {}),
            'status': 'needs_recheck',
            'reason': 'A split identity makes the Anchor composition ambiguous.',
        }
    current_scope = scope(release, snapshot)
    # Propagate new evidence outward, then allow an explicit sourced re-review.
    for kind in ('nodes', 'mechanisms', 'families', 'compositions'):
        ids = current_scope[kind]
        records = coverage.setdefault(kind, {})
        for ident in ids:
            records.setdefault(
                ident,
                {
                    'status': 'unread',
                    'reason': 'No explicit processing receipt; legacy reviewed labels alone do not establish full inspection.',
                    'sources': [],
                    'gaps': [],
                },
            )
            if kind == 'nodes' and release['entries'][ident].get('interpretation_stale'):
                records[ident] = {
                    **records[ident],
                    'status': 'needs_recheck',
                    'reason': 'Node or Parent evidence changed after interpretation.',
                }
            if kind == 'mechanisms' and any(
                release['entries'].get(nid, {}).get('interpretation_stale')
                or (previous and nid not in previous.get('entries', {}))
                for nid in release['mechanisms'][ident].get('source_nodes', [])
            ):
                records[ident] = {
                    **records[ident],
                    'status': 'needs_recheck',
                    'reason': 'Supporting node evidence changed; revisit interpretation and applicability.',
                }
            if kind == 'families' and any(
                coverage.get('mechanisms', {}).get(mid, {}).get('status') == 'needs_recheck'
                for mid, mechanism in active(release['mechanisms']).items()
                if ident in mechanism.get('family_ids', [])
            ):
                records[ident] = {
                    **records[ident],
                    'status': 'needs_recheck',
                    'reason': 'Member mechanism evidence changed; revisit the family synthesis.',
                }
            if kind == 'compositions':
                record = release['composition_reviews'].get(ident)
                if record and not _composition_current(release, ident, record):
                    records[ident] = {
                        **records[ident],
                        'status': 'needs_recheck',
                        'reason': 'Anchor implementation changed.',
                    }
                    release['retained_compositions'].pop(ident, None)
        for ident, supplied in review.get('coverage', {}).get(kind, {}).items():
            if ident not in release[{'nodes': 'entries', 'compositions': 'entries'}.get(kind, kind)]:
                raise ProtocolError('coverage cites an unknown catalog object')
            if supplied.get('status') not in READ_STATES:
                raise ProtocolError('unknown catalog processing state')
            if supplied['status'] in PROCESSED and (
                not supplied.get('sources') or not supplied.get('reason')
            ):
                raise ProtocolError(
                    'processed coverage requires actual sources and an account of the inspection'
                )
            if supplied['status'] == 'inspected_unresolved' and not supplied.get('gaps'):
                raise ProtocolError(
                    'inspected unresolved coverage must identify missing evidence and next work'
                )
            if kind == 'nodes' and supplied['status'] == 'interpreted':
                entry = release['entries'][ident]
                if entry['interpretation_stale'] or entry['interpretation_status'] != 'reviewed':
                    raise ProtocolError('interpreted node coverage requires a current sourced interpretation')
            if (
                kind == 'compositions'
                and supplied['status'] in PROCESSED
                and ident not in release['composition_reviews']
            ):
                raise ProtocolError('processed composition coverage needs an explicit composition review')
            records[ident] = copy.deepcopy(supplied)
    release['review_coverage'] = coverage
    release['coverage_summary'] = coverage_summary(release, current_scope)
    release['review_sessions'] = copy.deepcopy(previous.get('review_sessions', []))
    if review:
        identity = canonical_hash(review)
        if not any(item['review_hash'] == identity for item in release['review_sessions']):
            requested = review.get('coverage_scope', current_scope)
            processed = {
                kind: sorted(
                    set(ids)
                    & {
                        ident
                        for ident, row in review.get('coverage', {}).get(kind, {}).items()
                        if row.get('status') in PROCESSED
                    }
                )
                for kind, ids in requested.items()
            }
            release['review_sessions'].append(
                {
                    'review_hash': identity,
                    'reason': review['reason'],
                    'requested': requested,
                    'processed': processed,
                    'unprocessed': {
                        kind: sorted(set(ids) - set(processed[kind])) for kind, ids in requested.items()
                    },
                    'workflow_completed': True,
                    'full_history_processed': release['coverage_summary']['full_history_processed'],
                }
            )
    release['statistics'].update(
        {
            'active_families': len(active(release['families'])),
            'historical_families': len(release['families']) - len(active(release['families'])),
            'active_mechanisms': len(active(release['mechanisms'])),
            'historical_mechanisms': len(release['mechanisms']) - len(active(release['mechanisms'])),
            'mechanism_aliases': len(
                {alias for m in release['mechanisms'].values() for alias in m.get('aliases', [])}
            ),
            'historical_reference_mappings': len(release['mappings']),
        }
    )


def resolve_reference(release: Mapping[str, Any], reference: str, seen=()) -> list[str]:
    if reference in seen:
        raise ProtocolError('catalog identity mapping cycle')
    targets = release.get('mappings', {}).get(reference)
    if targets is None or targets == [reference]:
        return [reference] if reference in release['mechanisms'] else []
    return sorted(
        {
            mid
            for target in targets
            for mid in (
                [target] if target == reference else resolve_reference(release, target, (*seen, reference))
            )
        }
    )


def resolve_mechanisms(release: Mapping[str, Any], references, *, ambiguous: str, unknown: str) -> list[str]:
    """Resolve each reference to a catalog identity or accept a new stable ``m-`` identity."""
    mids = []
    for reference in references:
        resolved = resolve_reference(release, reference)
        if len(resolved) > 1:
            raise ProtocolError(ambiguous)
        if not resolved and not reference.startswith('m-'):
            raise ProtocolError(unknown)
        mids.extend(resolved or [reference])
    return sorted(set(mids))


def resolve_family(release, reference, seen=()):
    if reference in seen:
        raise ProtocolError('family mapping cycle')
    targets = release.get('family_mappings', {}).get(reference)
    if targets is None:
        return [reference] if reference in release['families'] else []
    return sorted({fid for target in targets for fid in resolve_family(release, target, (*seen, reference))})


def coverage_summary(release, requested):
    result = {'scope': requested, 'counts': {}, 'unprocessed': {}, 'evidence_gaps': {}}
    for kind, ids in requested.items():
        records = release.get('review_coverage', {}).get(kind, {})
        result['counts'][kind] = {
            status: sum(records.get(ident, {}).get('status', 'unread') == status for ident in ids)
            for status in sorted(READ_STATES)
        }
        result['unprocessed'][kind] = [
            ident for ident in ids if records.get(ident, {}).get('status') not in PROCESSED
        ]
        result['evidence_gaps'][kind] = [ident for ident in ids if records.get(ident, {}).get('gaps')]
    result['full_history_processed'] = not any(result['unprocessed'].values())
    return result


def sources(release):
    result = []
    for records in release.get('review_coverage', {}).values():
        for row in records.values():
            result.extend(row.get('sources', []))
    for record in release.get('composition_reviews', {}).values():
        result.extend(record.get('sources', []))
        for component in record.get('components', []):
            result.extend(component.get('sources', []))
    for kind in ('mechanisms', 'families', 'research_questions'):
        for row in release.get(kind, {}).values():
            result.extend(row.get('sources', []))
            for variant in row.get('variants', []):
                result.extend(variant.get('sources', []))
    return result


def validate(release):
    if release.get('schema_version', 1) < 2:
        return
    for kind, resolver in (('mechanisms', resolve_reference), ('families', resolve_family)):
        live = active(release[kind])
        for ident, item in release[kind].items():
            if item.get('lifecycle') == 'retired':
                resolved = resolver(release, ident)
                if not resolved or set(resolved) - set(live):
                    raise ProtocolError('retired identity must resolve to active replacements')
    for entry in release['entries'].values():
        if not entry['mechanism_ids'] or set(entry['mechanism_ids']) - set(active(release['mechanisms'])):
            raise ProtocolError('node must resolve to active mechanism identities')
    for mid, item in active(release['mechanisms']).items():
        if set(item.get('family_ids', [])) - set(active(release['families'])):
            raise ProtocolError('active mechanism points to a retired or unknown family')
    for fid, item in active(release['families']).items():
        if set(item.get('question_ids', [])) - set(release.get('research_questions', {})):
            raise ProtocolError('family points to an unknown research question')
        if set(item.get('parent_ids', [])) - set(active(release['families'])):
            raise ProtocolError('family hierarchy points to an inactive parent')
    for ref in release.get('family_mappings', {}):
        resolve_family(release, ref)
    for source in sources(release):
        if source.split('#', 1)[0] not in release['source_manifest']:
            raise ProtocolError('maintenance interpretation has an untracked source: ' + source)
    for nid, record in release.get('composition_reviews', {}).items():
        if nid not in release['entries'] or not record.get('sources') or not record.get('reason'):
            raise ProtocolError('Anchor composition requires identity, sources and reasoning')
        for component in record.get('components', []):
            if component['mechanism_id'] not in active(release['mechanisms']) or not component.get('sources'):
                raise ProtocolError('Anchor component must name an active mechanism and code evidence')
        if record['status'] == 'complete' and (
            record.get('unknowns')
            or not record.get('components')
            or any(component['state'] == 'uncertain' for component in record['components'])
        ):
            raise ProtocolError('complete Anchor composition cannot contain unknown components')
        if release['review_coverage'].get('compositions', {}).get(nid, {}).get('status') in PROCESSED:
            if not _composition_current(release, nid, record):
                raise ProtocolError('processed Anchor composition requires the current source identity')
    expected = coverage_summary(release, release['coverage_summary']['scope'])
    if expected != release['coverage_summary']:
        raise ProtocolError('review coverage counts disagree')


def apply_revisions(entries, review, review_hash):
    """Apply explicit claim revisions to the catalog view, keeping what each replaced.

    A revision must name the claim it revises as it currently stands. Applying
    the same review again changes nothing.
    """
    for revision in review.get('revisions', []):
        entry = entries.get(revision['node_id'])
        if entry is None:
            raise ProtocolError('a revision cites an unknown node')
        history = entry.setdefault('revisions', [])
        if any(item['review_hash'] == review_hash and item['layer'] == revision['layer'] for item in history):
            continue
        current = entry['claims'][revision['layer']]
        if revision['previous_status'] != current['status']:
            raise ProtocolError(f"revision of {revision['node_id']} {revision['layer']} names status "
                                f"{revision['previous_status']}, but the current claim is {current['status']}")
        revised = copy.deepcopy(revision['revised'])
        revised['sources'] = sorted(set(revised.get('sources', [])) | set(revision['evidence']))
        history.append({'layer': revision['layer'], 'previous': copy.deepcopy(current), 'revised': revised,
                        'evidence': list(revision['evidence']), 'reason': revision['reason'],
                        'conditions': list(revision['conditions']), 'review_hash': review_hash})
        entry['claims'][revision['layer']] = revised
