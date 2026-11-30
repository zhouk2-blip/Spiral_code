"""Task identity and evidence locations shared by the live research handoffs.

Locations are selected from trusted task/ledger state. Agent responses never
authorize their own paths. Historical archives are read without rewriting them.

The binding primitives at the end of this module are shared by every handoff
that turns one agent response into campaign state: request identity, the frozen
response, and the per-ticket journal that separates an accepted response from a
committed snapshot and from follow-up work still owed.
"""
from __future__ import annotations

import copy
from pathlib import Path

from . import ProtocolError, TERMINAL_TICKET_STATES, canonical_hash, read_json, utc_now, write_json


TICKET_FIELDS = ('ticket_id', 'kind', 'lineage_id', 'stage', 'parent_node_id',
                 'node_id', 'layer_id', 'blueprint_version', 'seeds', 'slot',
                 'catalog_version', 'research_intent')
#: Which research role supplies the Research Intent for each ticket kind.
#: A replication or baseline re-runs an existing algorithm and needs none.
INTENT_ROLE = {'draft': 'draft', 'improve': 'improve', 'ablation': 'improve', 'recovery': 'debug'}


def reservation(paths, snapshot, slot):
    """Validate the current reservation, including legacy reservations' run hash."""
    payload = read_json(paths.slot_file(int(slot), 'ticket.json'))
    if not isinstance(payload, dict):
        raise ProtocolError(f'slot {slot} holds no reserved ticket')
    offered = payload.get('ticket') or {}
    ticket = snapshot['tickets'].get(offered.get('ticket_id'))
    if payload.get('run_tag', paths.run_tag) != paths.run_tag:
        raise ProtocolError('slot reservation belongs to another run')
    if not ticket or ticket.get('status') in TERMINAL_TICKET_STATES:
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
    if not ticket or ticket.get('status') in TERMINAL_TICKET_STATES or ticket.get('slot') is None:
        raise ProtocolError(f'ticket {ticket_id} is not an active reserved task')
    current = reservation(paths, snapshot, int(ticket['slot']))
    if current['ticket']['ticket_id'] != ticket_id:
        raise ProtocolError('binding belongs to a different reserved ticket')
    return current


def staging(paths, ticket):
    slot = ticket.get('slot')
    return paths.worktree(slot) / 'runs/staging' if slot is not None else None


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
    """One Analyze report contract for brief, Analyze and assemble, with legacy import.

    A staging-only report remains readable. If both copies exist they must be
    identical; choosing a different copy in different consumers is forbidden.
    """
    canonical = response_path(paths.root, ticket['ticket_id'], role)
    root = staging(paths, ticket)
    legacy = root / 'analysis.json' if root else None
    first = read_json(canonical)
    second = read_json(legacy) if legacy else None
    if first is not None and second is not None and canonical_hash(first) != canonical_hash(second):
        raise ProtocolError(f'conflicting {role} response and staging copies for {ticket["ticket_id"]}')
    value = first if first is not None else second
    if value is not None and not isinstance(value, dict):
        raise ProtocolError(f'{role} response is not an object')
    return value, canonical if first is not None or second is None else legacy


def validate_result(paths, ticket, payload, intent, frozen):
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


# --------------------------------------------------------------------------
# Request identity
# --------------------------------------------------------------------------


def ticket_role(ticket):
    """The research role a ticket's own work is requested from, if any."""
    return 'blueprint' if ticket['kind'] == 'blueprint' else INTENT_ROLE.get(str(ticket['kind']))


def design_wait(snapshot, ticket, role):
    """Identify the earlier ticket whose design must bind before this role can start."""
    if not (snapshot.get('active_plan') or {}).get('serial_designs') or role not in {'idea', 'improve'}:
        return None
    if role == 'improve' and (ticket['kind'] not in {'improve', 'ablation'} or ticket.get('research_intent')):
        return None
    if role == 'idea' and ticket['kind'] != 'draft':
        return None
    for tid, peer in sorted(snapshot['tickets'].items()):
        if tid >= ticket['ticket_id']:
            break
        if peer['status'] in TERMINAL_TICKET_STATES:
            continue
        if role == 'idea' and peer['kind'] == 'draft':
            if not snapshot['lineages'][peer['lineage_id']].get('method_proposal'):
                return tid
        if role == 'improve' and peer['kind'] in {'improve', 'ablation'} and not peer.get('research_intent'):
            return tid
    return None


def require_design_turn(snapshot, ticket, role):
    predecessor = design_wait(snapshot, ticket, role)
    if predecessor:
        raise ProtocolError(f"{role} for {ticket['ticket_id']} waits for the design on {predecessor} to bind")


def due_role(snapshot, ticket):
    """The role a reserved ticket awaits before evaluation, or None."""
    if ticket['kind'] == 'blueprint':
        return None if ticket.get('status') == 'completed' else 'blueprint'
    if ticket['kind'] == 'draft' and not snapshot['lineages'][str(ticket['lineage_id'])].get('method_proposal'):
        return 'idea'
    record = ticket.get('implementation_record') or {}
    if record.get('status') == 'implemented':
        if 'intent_hash' not in record or record['intent_hash'] == canonical_hash(ticket.get('research_intent')):
            return None
    return INTENT_ROLE.get(str(ticket['kind']))


def request_phase(ticket, role):
    """Intent roles plan, then apply the bound intent; a single-phase ticket implements both
    at once; other roles assess."""
    if role in set(INTENT_ROLE.values()):
        if ticket.get('single_phase'):
            return 'implement'
        return 'apply' if ticket.get('research_intent') else 'plan'
    return 'assess'


def response_path(root, ticket_id, role, phase=None):
    """The canonical response location of a per-ticket role; apply and implement answer separately."""
    suffix = {'apply': '-implementation', 'implement': '-implement'}.get(phase, '')
    return Path(root) / 'responses' / f'{ticket_id}-{role}{suffix}.json'


def request_path(root, ticket_id, role, phase, request):
    """An immutable request path, named by the content it freezes."""
    revision = canonical_hash({k: v for k, v in request.items()
                               if k not in {'requested_at', 'request_path'}})[:16]
    return Path(root) / 'requests' / f'{ticket_id}-{role}-{phase}-{revision}.json'


def formal_evaluation_started(paths, ticket):
    """Whether the registered experiment is frozen against revision.

    The Candidate is sealed before its first formal replica, and every replica
    leaves a summary or an execution receipt. A smoke run does neither.
    """
    root = staging(paths, ticket)
    if not root:
        return False
    return (root / 'candidate-seal.json').is_file() or any(
        any(root.glob(pattern)) for pattern in ('seed-*/summary.json', 'seed-*/execution.json'))


# --------------------------------------------------------------------------
# Binding transactions
# --------------------------------------------------------------------------
#
# One agent response becomes campaign state in three durable steps:
#
#   accepted   the response passed its handoff's validation and is journaled;
#              the snapshot does not carry it yet
#   committed  the snapshot carries it; follow-up work such as the next
#              request or slot cleanup may still be owed
#   complete   the follow-up work is done and its outcome is journaled
#
# The snapshot stays the only authority on what is committed. A journal keeps
# the frozen response and what its binding still owes, never campaign state.

ACCEPTED, COMMITTED, COMPLETE = 'accepted', 'committed', 'complete'


def read_response(path):
    """Read one agent response and fingerprint exactly what was submitted."""
    payload = read_json(Path(path))
    if payload is None:
        raise ProtocolError(f'no agent response at {path}')
    if not isinstance(payload, dict):
        raise ProtocolError(f'agent response {path} is not a JSON object')
    return payload, canonical_hash(payload)


class BindingJournal:
    """The accepted responses of one ticket for one handoff.

    ``record`` is the current binding. When a different response is accepted,
    the earlier binding moves into ``history`` with its response, revision and
    supersession time, so a revision never erases what was bound before it. The layout extends the original Blueprint
    receipt (``input_hash``, ``ticket_hash``, ``outcome``), which stays readable.
    """

    def __init__(self, directory, ticket_id, payload_key):
        self.path = Path(directory) / f'{ticket_id}.json'
        self.payload_key = payload_key
        self.record = read_json(self.path)
        if self.record is not None and not isinstance(self.record, dict):
            raise ProtocolError(f'binding journal {self.path} is not an object')

    def replay(self, fingerprint):
        """The current binding this response already produced, else None.

        A response that a later revision superseded is never bound again; one
        that normalized to the current binding replays it.
        """
        if not self.record:
            return None
        if self.record['input_hash'] == fingerprint:
            return self.record
        for earlier in self.record.get('history', []):
            if earlier['input_hash'] == fingerprint:
                if canonical_hash(earlier.get(self.payload_key)) == canonical_hash(self.record.get(self.payload_key)):
                    return self.record
                raise ProtocolError(
                    f'this response was bound as revision {earlier["revision"]} and later superseded; '
                    'submit a new response instead of re-binding a superseded one')
        return None

    def accept(self, fingerprint, response, accepted):
        """Journal one validated response before the snapshot changes."""
        current = self.record or {}
        history = list(current.get('history', []))
        if current and current['input_hash'] != fingerprint:
            history.append({k: v for k, v in current.items() if k != 'history'} | {
                'revision': current.get('revision', len(history) + 1), 'superseded_at': utc_now()})
        revision = len(history) + 1
        self.record = {**accepted, 'input_hash': fingerprint, 'response': response,
                       'revision': revision, 'accepted_at': utc_now(), 'history': history}
        write_json(self.path, self.record)
        return self.record

    def complete(self, outcome):
        """Journal the outcome once every follow-up effect has been done."""
        self.record = {**self.record, 'outcome': outcome, 'completed_at': utc_now()}
        write_json(self.path, self.record)
        return self.record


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
