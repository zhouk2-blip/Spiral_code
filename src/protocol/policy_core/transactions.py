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

import copy
import hashlib
import json
import re
from pathlib import Path

from . import ProtocolError, TERMINAL_TICKET_STATES, canonical_hash, file_sha256, read_json, run_file, utc_now, write_json
from . import agents, contexts
from .catalog import CatalogStore, maintenance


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


def transaction_hash(transaction):
    return canonical_hash({k: v for k, v in transaction.items() if k != 'result'})


def _directory(policy, transaction):
    number = transaction['snapshot']['round']
    return Path(policy) / 'catalog/round_recoveries' / f'round-{number:04d}' / transaction_hash(transaction)


def _correction(policy, original):
    """Prove the old pointer resolves to an already pinned immutable revision."""
    pins = (original.get('catalog_review') or {}).get('source_hashes', {})
    pointers = {}
    for relative, expected in pins.items():
        match = re.fullmatch(r'policy/research/([^/]+)/CURRENT\.json', relative)
        if not match:
            continue
        prefix = f'policy/research/{match[1]}/versions/'
        versions = []
        for source, digest in pins.items():
            if not re.fullmatch(re.escape(prefix) + r'[0-9a-f]{64}\.json', source):
                continue
            version = Path(source).stem
            pointer_bytes = (json.dumps({'version': version}, indent=2, sort_keys=True) + '\n').encode()
            if hashlib.sha256(pointer_bytes).hexdigest() != expected:
                continue
            path = run_file(Path(policy).parent, source)
            if path is None or file_sha256(path) != digest or canonical_hash(read_json(path)) != version:
                raise ProtocolError('pinned immutable research revision changed: ' + source)
            versions.append(source)
        if len(versions) != 1:
            raise ProtocolError('mutable pointer repair requires its exact pinned immutable research revision: ' + relative)
        pointers[relative] = {'old_sha256': expected, 'immutable_source': versions[0]}
    if not pointers:
        raise ProtocolError('saved Curate has no repairable mutable research pointer')
    corrected = copy.deepcopy(original)
    for pointer in pointers:
        del corrected['catalog_review']['source_hashes'][pointer]
    return corrected, pointers


def _unchanged_sources(policy, report):
    for relative, expected in report['catalog_review']['source_hashes'].items():
        path = run_file(Path(policy).parent, relative)
        if path is None or file_sha256(path) != expected:
            raise ProtocolError('non-pointer evidence changed; source-pin repair is forbidden: ' + relative)


def resolved_report(policy, transaction):
    """Read an accepted correction without mutating its original transaction."""
    receipt_path = _directory(policy, transaction) / 'accepted.json'
    receipt = read_json(receipt_path)
    if not receipt:
        return transaction['curate'], None
    expected, pointers = _correction(policy, transaction['curate'])
    report = receipt.get('report')
    request_path = Path(receipt.get('request_path', ''))
    response_path = Path(receipt.get('response_path', ''))
    root = _directory(policy, transaction).resolve()
    if (receipt.get('transaction_hash') != transaction_hash(transaction)
            or receipt.get('original_report_hash') != canonical_hash(transaction['curate'])
            or report != expected or receipt.get('pointer_replacements') != pointers
            or receipt.get('report_hash') != canonical_hash(report)
            or not request_path.resolve().is_relative_to(root)
            or not response_path.resolve().is_relative_to(root)
            or not request_path.is_file() or not response_path.is_file()
            or file_sha256(request_path) != receipt.get('request_sha256')
            or file_sha256(response_path) != receipt.get('response_sha256')
            or read_json(response_path) != report):
        raise ProtocolError('round-close recovery provenance mismatch')
    return report, receipt_path


def repair(policy, transaction_path, snapshot, view, reason):
    """Prepare/consume a frozen Curate handoff; never close or advance a round."""
    policy, transaction_path = Path(policy), Path(transaction_path)
    transaction = read_json(transaction_path)
    if not transaction:
        raise ProtocolError('no saved round-close transaction to repair')
    _, accepted = resolved_report(policy, transaction)
    if accepted:
        return {'status': 'already_repaired', 'recovery': str(accepted)}
    target = transaction['snapshot']
    if (transaction.get('result') or snapshot.get('stage') != 'research_in_depth'
            or target.get('stage') != 'research_in_depth'
            or snapshot.get('round') != target.get('round')
            or snapshot.get('active_plan') != target.get('active_plan')
            or snapshot.get('pending_anchor_selection') or transaction.get('shortlists')
            or transaction.get('anchors')
            or any(t.get('status') not in TERMINAL_TICKET_STATES
                   for t in snapshot.get('tickets', {}).values())):
        raise ProtocolError('source-pin repair requires the unfinished, committed Research-in-Depth close')
    if not reason.strip():
        raise ProtocolError('source-pin repair requires an audit reason')
    original = transaction['curate']
    expected, pointers = _correction(policy, original)
    _unchanged_sources(policy, expected)
    if any(not (policy.parent / source).is_file() for source in pointers):
        raise ProtocolError('current research pointer is missing; source-pin repair cannot restore research state')
    if not any(file_sha256(policy.parent / source) != proof['old_sha256']
               for source, proof in pointers.items()):
        raise ProtocolError('saved mutable pointer has not changed; no failed source pin to repair')
    root = _directory(policy, transaction)
    journal_path = root / 'request_context.json'
    journal = read_json(journal_path)
    if not journal:
        observations = [view['observations'][r['node_id']] for r in transaction['results']]
        context = contexts.compact_context('curate', agents.context_for('curate',
            round=snapshot['round'], new_observations=observations, evidence_view=view),
            policy, snapshot, view=view)
        context['close_review_recovery'] = {
            'original_report_path': str(transaction_path.resolve()) + '#curate',
            'original_report_hash': canonical_hash(original),
            'transaction_hash': transaction_hash(transaction), 'reason': reason,
            'pointer_replacements': pointers,
            'allowed_change': 'Remove only the listed CURRENT.json source_hashes entries; retain their '
                              'pinned immutable revisions and every other report field exactly. '
                              'Read and confirm the unchanged evidence before returning a full Curate report.'}
        journal = {'context': context, 'reason': reason,
                   'transaction_hash': transaction_hash(transaction), 'created_at': utc_now()}
        write_json(journal_path, journal)
    if journal.get('transaction_hash') != transaction_hash(transaction) or journal.get('reason') != reason:
        raise ProtocolError('recovery request identity or reason changed')
    adapter = agents.FileAdapter(root.resolve())
    report = agents.request('curate', journal['context'], adapter, sources_root=policy.parent)
    if report != expected:
        raise ProtocolError('source-pin repair may only remove the proven mutable pointer hashes')
    _unchanged_sources(policy, report)
    store = CatalogStore(policy)
    maintenance.validate_review_admission(store.current(), report['catalog_review'])
    store.build(report['catalog_review'])  # read-only semantic and citation validation
    request_path, response_path = adapter.locate('curate', journal['context'])
    receipt = {'transaction_hash': transaction_hash(transaction),
               'original_transaction_path': str(transaction_path.resolve()),
               'original_report_hash': canonical_hash(original),
               'report': report, 'report_hash': canonical_hash(report),
               'pointer_replacements': pointers, 'reason': reason, 'accepted_at': utc_now(),
               'request_path': str(request_path), 'request_sha256': file_sha256(request_path),
               'response_path': str(response_path), 'response_sha256': file_sha256(response_path)}
    accepted = root / 'accepted.json'
    write_json(accepted, receipt)
    return {'status': 'repaired', 'recovery': str(accepted),
            'next_action': 'Repeat close-round; original transaction and reports are preserved.'}
