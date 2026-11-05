"""A campaign's side of the research knowledge tree: settings, per-node Curate, round pins.

A campaign opts in with ``policy/knowledge/settings.json``. Then every recorded
research node (improve, ablation, draft) gets one Curate request in node mode
once its ticket is recorded, independent of any execution slot. The request is
frozen per attempt, so a slot that binds meanwhile never rewrites it. Curate
either records the node's insight in the shared tree or skips it with a reason;
trusted code appends the patch. A patch that conflicts with a concurrent writer
opens a fresh attempt on the current tree. The round closes only after every
recorded research node of it was curated, and the round pins the tree sequence
its planning read.

Nothing Curate reads here names an Objective: score summaries keep only macro
values and every text is redacted, and the tree refuses a patch that names one.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from . import ProtocolError, read_json, utc_now, write_json
from . import agents, contexts
from . import knowledge_migration as migration
from . import knowledge_tree as kt

SETTING_KEYS = {'tree', 'scenario_id', 'read_foreign', 'write'}
#: Ticket kinds whose recorded node teaches the tree something; replication,
#: baseline and recovery do not.
RESEARCH_KINDS = ('improve', 'ablation', 'draft')
FINISHED = ('completed', 'failed')
#: Card limit for the related nodes a request inlines; the rest are read on demand.
RELATED_CARDS = 8


def _directory(policy: Path) -> Path:
    return Path(policy) / 'knowledge'


def settings(policy: Path) -> dict[str, Any] | None:
    raw = read_json(_directory(policy) / 'settings.json')
    if raw is None:
        return None
    if set(raw) != SETTING_KEYS:
        raise ProtocolError(f'knowledge settings have exactly the fields {", ".join(sorted(SETTING_KEYS))}')
    if not isinstance(raw['tree'], str) or not isinstance(raw['scenario_id'], str):
        raise ProtocolError('knowledge settings name a tree path and a scenario ID')
    if not isinstance(raw['read_foreign'], bool) or not isinstance(raw['write'], bool):
        raise ProtocolError('knowledge settings read_foreign and write are booleans')
    return raw


def enabled(policy: Path) -> bool:
    return settings(policy) is not None


def tree(policy: Path) -> kt.KnowledgeTree:
    path = Path(settings(policy)['tree'])
    repo = Path(policy).resolve().parents[2]
    return kt.KnowledgeTree(path if path.is_absolute() else repo / path)


def objective_terms(policy: Path, snapshot: Mapping[str, Any] | None = None) -> list[str]:
    """The Objectives this campaign optimizes or holds out; none may appear in tree text."""
    terms = set(migration.objective_terms(Path(policy).resolve().parents[2]))
    terms.update(((snapshot or {}).get('settings') or {}).get('task_ids', []))
    return sorted(terms)


def aliases(policy: Path) -> dict[str, str]:
    """Legacy catalog identities and where they live in the tree, from the migration."""
    return (read_json(_directory(policy) / 'aliases.json') or {}).get('aliases', {})


def _record_path(policy, ticket_id):
    return _directory(policy) / 'curate' / f'{ticket_id}.json'


def record(policy: Path, ticket_id: str) -> dict[str, Any] | None:
    return read_json(_record_path(policy, ticket_id))


def due(policy: Path, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Recorded research tickets of the open round whose node Curate has not yet accepted."""
    if not enabled(policy) or not snapshot.get('active_plan'):
        return []
    round_number = snapshot['active_plan']['round']
    found = []
    for ticket_id, ticket in sorted(snapshot.get('tickets', {}).items()):
        if (ticket.get('round') == round_number and ticket.get('kind') in RESEARCH_KINDS
                and ticket.get('status') in FINISHED and ticket.get('node_id')
                and (record(policy, ticket_id) or {}).get('status') != 'accepted'):
            found.append(ticket)
    return found


def _score(score):
    """Macro score evidence only; per-Objective values never reach Curate."""
    score = score or {}
    kept = {key: score[key] for key in ('complete', 'macro_mean', 'macro_std') if key in score}
    paired = score.get('paired_delta_versus_anchor')
    if isinstance(paired, Mapping):
        kept['paired_delta_versus_parent'] = {key: paired[key] for key in ('macro_mean', 'macro_std', 'by_seed')
                                              if key in paired}
    return kept


def _redacted(value, terms):
    if isinstance(value, str):
        return migration.redact(value, terms)
    if isinstance(value, Mapping):
        return {key: _redacted(item, terms) for key, item in value.items()}
    if isinstance(value, list):
        return [_redacted(item, terms) for item in value]
    return value


def _node(view, node_id, terms):
    node = view['nodes'][node_id]
    summary = contexts.node_summary(node)
    summary['aggregate_score'] = _score(node.get('aggregate_score'))
    return _redacted(summary, terms)


def _related(state, policy, ticket):
    """The tree nodes this ticket targeted or drew on, resolved through migration aliases."""
    legacy = aliases(policy)
    wanted = list(ticket.get('mechanism_ids') or [])
    wanted += list(((ticket.get('knowledge_basis') or {}).get('node_ids')) or [])
    found = []
    for ref in wanted:
        ident = kt.resolve(state, legacy.get(ref, ref))
        if state['nodes'].get(ident, {}).get('status') == 'active' and ident not in found:
            found.append(ident)
    return found[:RELATED_CARDS]


def context(policy: Path, snapshot: Mapping[str, Any], view: Mapping[str, Any],
            ticket: Mapping[str, Any]) -> dict[str, Any]:
    """The frozen node-mode request: one recorded node, its ticket and the tree it will join."""
    config = settings(policy)
    terms = objective_terms(policy, snapshot)
    store = tree(policy)
    state = store.view()
    node_id = ticket['node_id']
    parent_id = view['nodes'][node_id].get('parent_id')
    run = Path(policy).parent
    ticket_view = {key: copy.deepcopy(ticket.get(key)) for key in (
        'ticket_id', 'kind', 'round', 'parent_node_id', 'objective', 'question', 'mechanism_ids',
        'intervention_direction', 'continuation', 'knowledge_basis', 'ablation_basis') if ticket.get(key) is not None}
    paths = {name: f'nodes/{ident}/{file}' for name, ident, file in (
        ('analysis', node_id, 'analysis.json'), ('molecular', node_id, 'molecular.json'),
        ('source', node_id, 'optimize.py'), ('parent_source', parent_id, 'optimize.py'))
        if ident and (run / 'nodes' / str(ident) / file).is_file()}
    return agents.context_for(
        'curate', mode='node', campaign=Path(policy).parent.name, round=ticket.get('round'),
        scenario_id=config['scenario_id'], ticket=_redacted(ticket_view, terms),
        node=_node(view, node_id, terms),
        parent=_node(view, parent_id, terms) if parent_id in view['nodes'] else None,
        paths=paths,
        tree={'path': str(store.root), 'base_seq': state['seq'], 'outline': kt.outline(state),
              'cards': {ident: kt.card(state, ident) for ident in _related(state, policy, ticket)},
              'read': f'python3 scripts/knowledge_tree.py show|search --tree {store.root}'},
        known_experiment_node_ids=sorted(view['nodes']))


def _attempt_paths(policy, ticket_id, attempt):
    name = f'curate-node-{ticket_id}-{attempt}.json'
    return Path(policy) / 'requests' / name, Path(policy) / 'responses' / name


def open_attempt(policy: Path, ticket_id: str) -> dict[str, Any] | None:
    """The ticket's written, unanswered or answered-but-unaccepted attempt, if any."""
    current = record(policy, ticket_id)
    if current and current.get('status') == 'pending' and Path(current['request_path']).is_file():
        return current
    return None


def open_request(policy: Path, snapshot: Mapping[str, Any], view: Mapping[str, Any],
                 ticket: Mapping[str, Any], *, note: str | None = None, fresh: bool = False) -> dict[str, Any]:
    """The ticket's current attempt, written once and then reused until it is answered.

    ``fresh`` opens the next attempt on the current tree, after a conflict.
    """
    current = record(policy, ticket['ticket_id'])
    if not fresh and open_attempt(policy, ticket['ticket_id']):
        return current
    attempt = (current or {}).get('attempt', 0) + 1
    request_path, response_path = _attempt_paths(policy, ticket['ticket_id'], attempt)
    write_json(request_path, {'role': 'curate', 'payload_kind': 'knowledge_curation',
                              'context': context(policy, snapshot, view, ticket),
                              'response_path': str(response_path), 'requested_at': utc_now(), 'note': note})
    current = {'ticket_id': ticket['ticket_id'], 'node_id': ticket['node_id'], 'round': ticket.get('round'),
               'attempt': attempt, 'status': 'pending', 'request_path': str(request_path),
               'response_path': str(response_path), 'note': note}
    write_json(_record_path(policy, ticket['ticket_id']), current)
    return current


class CurationRefused(ProtocolError):
    """A node-mode Curate response the role must correct, at the named response path."""

    def __init__(self, message: str, request_path: str, response_path: str):
        super().__init__(message)
        self.role = 'curate'
        self.request_path, self.response_path = Path(request_path), Path(response_path)


def accept(policy: Path, snapshot: Mapping[str, Any], view: Mapping[str, Any],
           ticket: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the answered attempt, append its patch and mark the node curated."""
    current = record(policy, ticket['ticket_id'])
    if not current or current.get('status') == 'accepted':
        return current or {}
    request = read_json(Path(current['request_path']))
    response = read_json(Path(current['response_path']))
    if not isinstance(response, dict):
        raise agents.PendingAgentDecision('curate', Path(current['request_path']), Path(current['response_path']))
    try:
        payload = agents.validate('curate', response, request['context'])
    except ProtocolError as exc:
        raise CurationRefused(str(exc), current['request_path'], current['response_path']) from exc
    seq = patch_id = None
    if payload['tree_decision'] == 'recorded':
        config = settings(policy)
        if not config['write']:
            raise CurationRefused('this campaign reads the knowledge tree but does not write it; skip the node',
                                  current['request_path'], current['response_path'])
        patch = {'base_seq': request['context']['tree']['base_seq'], 'reason': payload['patch']['reason'],
                 'ops': payload['patch']['ops'],
                 'author': {'role': 'curate', 'campaign': request['context']['campaign'],
                            'ticket_id': ticket['ticket_id'], 'node_id': ticket['node_id']}}
        try:
            applied = tree(policy).append(patch, forbidden_terms=objective_terms(policy, snapshot),
                                          known_experiment_nodes=request['context']['known_experiment_node_ids'])
        except kt.KnowledgeConflict as exc:
            fresh = open_request(policy, snapshot, view, ticket, fresh=True, note=(
                f'Another writer changed the same knowledge objects ({exc}). This attempt carries the current '
                'tree; write the patch again against it.'))
            raise CurationRefused(str(exc), fresh['request_path'], fresh['response_path']) from exc
        except ProtocolError as exc:
            raise CurationRefused(str(exc), current['request_path'], current['response_path']) from exc
        seq, patch_id = applied['seq'], applied['patch_id']
    accepted = {**current, 'status': 'accepted', 'decision': payload['tree_decision'], 'reason': payload['reason'],
                'seq': seq, 'patch_id': patch_id, 'findings': payload.get('findings', []), 'accepted_at': utc_now()}
    write_json(_record_path(policy, ticket['ticket_id']), accepted)
    return accepted


def round_findings(policy: Path, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Campaign-local findings the round's node curations returned, in ticket order."""
    round_number = (snapshot.get('active_plan') or {}).get('round')
    found = []
    for ticket_id, ticket in sorted(snapshot.get('tickets', {}).items()):
        current = record(policy, ticket_id) if ticket.get('round') == round_number else None
        if current and current.get('status') == 'accepted':
            found.extend(copy.deepcopy(current.get('findings', [])))
    return found


def round_report(policy: Path, snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """The round's Curate report, assembled from its node curations; no round-level Curate runs."""
    return {'saturation': {'status': 'open', 'reason': (
                'Knowledge-tree campaigns curate each node; stagnation is measured from research progress.')},
            'findings': round_findings(policy, snapshot)}


def pin_round(policy: Path, round_number: int) -> int:
    """The tree sequence a round's planning reads, written once."""
    path = _directory(policy) / 'pins' / f'round-{int(round_number):04d}.json'
    existing = read_json(path)
    if existing:
        return existing['seq']
    seq = tree(policy).latest()
    write_json(path, {'round': int(round_number), 'seq': seq, 'pinned_at': utc_now()})
    return seq


def pinned(policy: Path, round_number: int) -> int | None:
    return (read_json(_directory(policy) / 'pins' / f'round-{int(round_number):04d}.json') or {}).get('seq')
