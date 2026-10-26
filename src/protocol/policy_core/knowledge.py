"""Curate's cross-experiment findings and explicit interpretation revisions.

The layers stay distinct: evaluation measures, Analyze interprets one node,
Curate maintains cross-experiment knowledge, and the Search Policy plans. A
finding is one record (stable ID, kind, content, sources, conditions, status)
whatever the report called it; handoffs and planning cite that ID. A revision
changes the catalog's current view of one Analyze claim and records what it
replaced, why, and from which evidence; the node's own report never changes.
"""
from __future__ import annotations

import copy

from . import ProtocolError, canonical_hash

KINDS = ('lesson', 'open_question', 'removable_mechanism')
#: Legacy report fields and the finding kind each one holds.
LEGACY_FIELDS = {'lessons': 'lesson', 'open_questions': 'open_question', 'removable_mechanisms': 'removable_mechanism'}


def legacy_id(field, item):
    """The ID a finding reported in a legacy list has always had."""
    identity = ({k: v for k, v in item.items() if k not in {'status', 'reason', 'handoff_id'}}
                if isinstance(item, dict) else item)
    return (item.get('handoff_id') if isinstance(item, dict) else None) or \
        'h-' + canonical_hash({'kind': field, 'item': identity})[:16]


def finding_id(finding):
    if finding.get('finding_id'):
        return finding['finding_id']
    return 'h-' + canonical_hash({'kind': finding['kind'], 'content': finding['content'],
                                  'source_node_ids': sorted(finding.get('source_node_ids', []))})[:16]


def findings_from_report(report):
    """Every finding in a Curate report, in the one record shape, keyed by stable ID.

    Legacy lessons, open questions and removable mechanisms are converted here,
    at the boundary, and keep the IDs they had before.
    """
    findings = {}
    for field, kind in LEGACY_FIELDS.items():
        for item in report.get(field, []):
            record = item if isinstance(item, dict) else {}
            findings[legacy_id(field, item)] = {
                'kind': kind, 'content': record.get('statement', item if isinstance(item, str) else None),
                'source_node_ids': list(record.get('source_node_ids') or record.get('node_ids') or []),
                'conditions': list(record.get('conditions', [])), 'status': record.get('status', 'open'),
                'mechanism_ids': list(record.get('mechanism_ids', [])), 'reason': record.get('reason')}
    for item in report.get('findings', []):
        findings[finding_id(item)] = {key: copy.deepcopy(item.get(key)) for key in
                                      ('kind', 'content', 'source_node_ids', 'conditions', 'status',
                                       'mechanism_ids', 'reason')} | {
            'source_node_ids': list(item.get('source_node_ids', [])),
            'conditions': list(item.get('conditions', [])), 'mechanism_ids': list(item.get('mechanism_ids', []))}
    for identifier, finding in findings.items():
        finding['finding_id'] = identifier
    return findings


def as_finding(identifier, stored):
    """Read a stored record, current or legacy, as one finding."""
    kind = stored.get('kind')
    content = stored.get('content')
    if kind in LEGACY_FIELDS:
        kind = LEGACY_FIELDS[kind]
        content = content.get('statement', content) if isinstance(content, dict) else content
    record = stored.get('content') if isinstance(stored.get('content'), dict) else {}
    return {'finding_id': identifier, 'kind': kind if kind in KINDS else 'legacy_record', 'content': content,
            'source_node_ids': list(stored.get('source_node_ids', [])),
            'conditions': list(stored.get('conditions', record.get('conditions', []))),
            'status': stored.get('status', 'open'), 'source': stored.get('source')}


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
