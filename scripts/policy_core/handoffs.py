"""Task identity and evidence locations shared by the live research handoffs.

Locations are selected from trusted task/ledger state. Agent responses never
authorize their own paths. Historical archives are read without rewriting them.
"""
from __future__ import annotations

import copy
from pathlib import Path

from . import ProtocolError, canonical_hash, read_json


TERMINAL = {'completed', 'failed', 'cancelled'}
TICKET_FIELDS = ('ticket_id', 'kind', 'lineage_id', 'stage', 'parent_node_id',
                 'node_id', 'layer_id', 'blueprint_version', 'seeds', 'slot',
                 'catalog_version', 'research_intent')


def reservation(paths, snapshot, slot):
    """Validate the current reservation, including legacy reservations' run hash."""
    payload = read_json(paths.slots / f'slot-{int(slot)}.ticket.json')
    if not isinstance(payload, dict):
        raise ProtocolError(f'slot {slot} holds no reserved ticket')
    offered = payload.get('ticket') or {}
    ticket = snapshot['tickets'].get(offered.get('ticket_id'))
    if payload.get('run_tag', paths.run_tag) != paths.run_tag:
        raise ProtocolError('slot reservation belongs to another run')
    if not ticket or ticket.get('status') in TERMINAL:
        raise ProtocolError('slot reservation does not name an active ticket in this run')
    if ticket.get('slot') != slot or snapshot['slot_reservations'].get(str(slot)) != ticket['ticket_id']:
        raise ProtocolError('slot reservation disagrees with the current campaign ticket')
    if any(offered.get(key) != ticket.get(key) for key in TICKET_FIELDS):
        raise ProtocolError('slot reservation contains stale or conflicting ticket fields')
    if (payload.get('stage_profile') or {}).get('settings_hash') != snapshot['settings_hash']:
        raise ProtocolError('slot reservation uses a different run/settings profile')
    return payload


def active_ticket(paths, snapshot, ticket_id):
    ticket = snapshot['tickets'].get(ticket_id)
    if not ticket or ticket.get('status') in TERMINAL or ticket.get('slot') is None:
        raise ProtocolError(f'ticket {ticket_id} is not an active reserved task')
    current = reservation(paths, snapshot, int(ticket['slot']))
    if current['ticket']['ticket_id'] != ticket_id:
        raise ProtocolError('binding belongs to a different reserved ticket')
    return current


def staging(paths, ticket):
    slot = ticket.get('slot')
    return paths.repo / '.worktrees' / f'slot-{slot}' / 'runs/staging' if slot is not None else None


def active_seed_dirs(paths, ticket, search_seeds):
    root = staging(paths, ticket)
    return [root / f'seed-{seed}' for seed in ticket.get('seeds', [])
            if seed in search_seeds and root and (root / f'seed-{seed}').is_dir()]


def accepted_seed_dirs(paths, node_id, hidden=()):
    """Prefer a replica's accepted immutable attempt; preserve legacy lookup."""
    if not node_id:
        return []
    archive = paths.run / 'nodes' / str(node_id)
    seeds = {p.name for p in archive.glob('seed-*') if p.is_dir()}
    replicas = paths.root / 'replicas' / str(node_id)
    seeds.update(p.stem for p in replicas.glob('seed-*.json'))
    result = []
    for name in sorted(seeds):
        seed = name.split('-', 1)[1]
        if seed in {str(value) for value in hidden}:
            continue
        replica = read_json(replicas / f'{name}.json', {})
        reference = replica.get('artifact_ref')
        directory = paths.run / reference if reference else archive / name
        if not directory.resolve().is_relative_to(archive.resolve()):
            raise ProtocolError('accepted replica artifact reference leaves its node archive')
        if reference and not directory.is_dir():
            raise ProtocolError(f'accepted replica artifacts are missing: {directory}')
        if directory.is_dir():
            result.append(directory)
    return result


def trajectories(directories):
    return sorted(str(p) for directory in directories
                  for p in (directory / 'trajectories').glob('*.jsonl'))


def report(paths, ticket, role):
    """One report contract for brief, Analyze and assemble, with legacy import.

    A staging-only report remains readable. If both copies exist they must be
    identical; choosing a different copy in different consumers is forbidden.
    """
    canonical = paths.root / 'responses' / f"{ticket['ticket_id']}-{role}.json"
    root = staging(paths, ticket)
    filename = 'analysis.json' if role == 'analyze' else 'molecular.json'
    legacy = root / filename if root else None
    first = read_json(canonical)
    second = read_json(legacy) if legacy else None
    if first is not None and second is not None and canonical_hash(first) != canonical_hash(second):
        raise ProtocolError(f'conflicting {role} response and staging copies for {ticket["ticket_id"]}')
    value = first if first is not None else second
    if value is not None and not isinstance(value, dict):
        raise ProtocolError(f'{role} response is not an object')
    return value, canonical if first is not None or second is None else legacy


def validate_result(paths, snapshot, ticket, payload, intent, frozen):
    """Validate all frozen identities before any ledger write or slot release."""
    result = copy.deepcopy(payload)
    expected = {key: ticket.get(key) for key in
                ('ticket_id', 'lineage_id', 'stage', 'parent_node_id', 'layer_id', 'blueprint_version')}
    expected['target_node_id'] = ticket.get('node_id')
    expected['profile_epoch'] = frozen.get('profile_epoch')
    for key, value in expected.items():
        if key not in result or result[key] != value:
            raise ProtocolError(f'result {key} does not match the frozen ticket')
    if result.get('run_tag', paths.run_tag) != paths.run_tag:
        raise ProtocolError('result belongs to another run')
    if not intent or canonical_hash(result.get('research_intent')) != canonical_hash(intent):
        raise ProtocolError('result does not carry the bound research intent')
    replicas = result.get('replicas') or []
    seeds = [r.get('seed') for r in replicas]
    if len(seeds) != len(set(seeds)) or set(seeds) != set(ticket['seeds']):
        raise ProtocolError('result replicas do not match the exact frozen ticket seed panel')
    if result.get('seeds') != sorted(seeds):
        raise ProtocolError('result seed index differs from its replicas')
    profile = frozen['stage_profile']
    for replica in replicas:
        resource = replica.get('resource_receipt') or {}
        for key in ('stage', 'settings_hash', 'task_timeout_seconds', 'prepare_timeout_seconds',
                    'node_timeout_seconds', 'cpu_cores', 'memory_mb', 'gpu_count', 'resource_enforcement'):
            if resource.get(key) != profile.get(key):
                raise ProtocolError(f'replica {key} differs from the frozen evaluation profile')
        if resource.get('slot') != ticket['slot'] or resource.get('gpu_id') != frozen['gpu_id']:
            raise ProtocolError('replica resource identity differs from the reserved slot')
        oracle = replica.get('oracle_receipt') or {}
        if (oracle.get('budget_per_task') != profile['oracle_budget_per_task'] or
                oracle.get('suggestion_batch_size') != profile['suggestion_batch_size']):
            raise ProtocolError('replica oracle profile differs from the frozen ticket')
    return result


def archive_replica_refs(paths, result, ticket_id, node_id, archive_result=None):
    """Attach stable archive references before persistence, never alter old files."""
    node = paths.run / 'nodes' / node_id
    if archive_result and archive_result.resolve().is_relative_to(node.resolve()):
        destination = archive_result.parent
    else:
        first = read_json(node / 'result.json', {})
        destination = node / 'attempts' / ticket_id if first and first.get('ticket_id') != ticket_id else node
    for replica in result['replicas']:
        directory = destination / f"seed-{replica['seed']}"
        replica['artifact_ref'] = str(directory.relative_to(paths.run))
        replica['logs_and_artifacts'] = str(directory)
        replica['accepted_ticket_id'] = ticket_id
    return result
