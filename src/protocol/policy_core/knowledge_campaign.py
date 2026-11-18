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
from . import agents, anonymity, contexts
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


#: Scenario fields a person writes; the rest come from the frozen campaign settings.
AUTHORED_SCENARIO_FIELDS = ('scenario_id', 'domain', 'summary', 'objective', 'prior_data')


def scenario_for(policy: Path, snapshot: Mapping[str, Any], authored: Mapping[str, Any]) -> dict[str, Any]:
    """A scenario description: the authored fields, and budget, resources and metric from the campaign.

    It names no Objective: the optimizer never learns which one it optimizes.
    """
    if set(authored) != set(AUTHORED_SCENARIO_FIELDS):
        raise ProtocolError(f'a scenario file has exactly the fields {", ".join(AUTHORED_SCENARIO_FIELDS)}')
    config = snapshot['settings']
    suite = read_json(Path(policy).resolve().parents[2] / 'data/benchmark_tasks.json') or {}
    return {**dict(authored),
            'budget': {'oracle_calls_per_objective': config['oracle_budget_per_task'],
                       'initial_evaluations': suite.get('initial_evaluations')},
            'resources': {'timeout_seconds_per_objective': (config.get('task_timeout_seconds_by_stage') or {}).get(
                              'research_in_depth'),
                          'gpus': config.get('slot_gpu_count')},
            'metric': 'final Top-1 per independent Objective, averaged over Objectives and Search seeds'}


def enable(policy: Path, snapshot: Mapping[str, Any], *, tree_path: str, authored: Mapping[str, Any],
           read_foreign: bool = True, write: bool = True) -> dict[str, Any]:
    """Join a campaign to a knowledge tree: register its scenario there, then write its settings.

    Several campaigns may share one tree; each reads the others' insights unless
    ``read_foreign`` is false, and writes its own unless ``write`` is false.
    """
    if 'hypothesis_tree' in snapshot:
        raise ProtocolError('campaign already maintains its research hypotheses locally')
    current = settings(policy)
    config = {'tree': str(tree_path), 'scenario_id': authored.get('scenario_id'),
              'read_foreign': bool(read_foreign), 'write': bool(write)}
    if current and current != config:
        raise ProtocolError('this campaign already uses a knowledge tree with other settings')
    repo = Path(policy).resolve().parents[2]
    path = Path(tree_path)
    store = kt.KnowledgeTree(path if path.is_absolute() else repo / path)
    scenario = store.register_scenario(scenario_for(policy, snapshot, authored),
                                       forbidden_terms=objective_terms(policy, snapshot))
    write_json(_directory(policy) / 'settings.json', config)
    return {'settings': config, 'scenario': scenario, 'tree_seq': store.latest()}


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


def check_basis(policy: Path, basis: Mapping[str, Any], *, label: str = 'knowledge_basis') -> None:
    """A knowledge_basis names live tree nodes or insights, and only a tree campaign cites one."""
    if not enabled(policy):
        raise ProtocolError(f'{label} cites the knowledge tree, but this campaign has none')
    if not basis.get('node_ids') and not basis.get('insight_ids'):
        raise ProtocolError(f'{label} names at least one knowledge node or insight it drew on')
    state = tree(policy).view()
    legacy = aliases(policy)
    for ident in basis.get('node_ids', []):
        if state['nodes'].get(kt.resolve(state, legacy.get(ident, ident)), {}).get('status') != 'active':
            raise ProtocolError(f'{label} names {ident}, which is no active knowledge node')
    for ident in basis.get('insight_ids', []):
        if state['insights'].get(ident, {}).get('status') != 'active':
            raise ProtocolError(f'{label} names {ident}, which is no active insight')
    # An experiment it drew on is one this campaign recorded, or one a live
    # insight names as support, whichever campaign ran it.
    cited = {node_id for insight in state['insights'].values() if insight.get('status') == 'active'
             for node_id in (insight.get('support') or {}).get('node_ids', [])}
    for ident in basis.get('experiment_node_ids', []):
        if ident not in cited and not (Path(policy) / 'nodes' / f'{ident}.json').is_file():
            raise ProtocolError(f'{label} names experiment {ident}, which this campaign did not record and no '
                                'live insight cites as support')


def require_basis(policy: Path, position: Mapping[str, Any], *, label: str) -> None:
    """Every planned position anchors to the tree, in a campaign that has one.

    This is where the recording standard reaches planning. Curate keeps local
    tuning, hardcoded constants and element or substructure filters out of the
    tree, so a position that must name a live tree node or insight inherits that
    standard without anyone pattern-matching its prose. A mechanism nobody has
    tried yet is still representable: it cites the axis or family it varies,
    which is where its result will be recorded.

    A campaign with no tree keeps planning as it was, and so does one whose tree
    holds nothing yet: a requirement to cite a live object cannot be met against
    an empty tree, and planning must not deadlock on it.
    """
    if not enabled(policy):
        return
    state = tree(policy).view()
    if not any(node.get('status') == 'active' for node in state['nodes'].values()):
        return
    basis = position.get('knowledge_basis')
    if not basis:
        raise ProtocolError(
            f'{label} has no knowledge_basis. A planned position names the live knowledge node or '
            'insight it builds on - the axis or family it varies, when the mechanism itself is new or '
            'comes from the catalog or the literature. '
            'A change with nothing in the tree to anchor it is either local tuning or coupled to '
            'this scenario\'s chemistry, and neither is a research position')
    check_basis(policy, basis, label=f'{label} knowledge_basis')


def live_nodes(policy: Path) -> set[str]:
    """Every reference that names an active node of this campaign's tree, legacy aliases included."""
    if not enabled(policy):
        return set()
    state = tree(policy).view()
    active = {ident for ident, node in state['nodes'].items() if node.get('status') == 'active'}
    return active | {alias for alias, target in aliases(policy).items() if kt.resolve(state, target) in active}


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
        ('analysis', node_id, 'analysis.json'),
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
              'read': f'python3 src/protocol/knowledge_tree.py show|search --tree {store.root}'},
        # The background experiment index, asked on demand: which experiments
        # already sit at a tree node, which the tree does not hold, and where an
        # experiment's evidence lives. Classification and insights stay in the tree.
        catalog=_catalog_pointer(policy),
        known_experiment_node_ids=sorted(view['nodes']))


def _catalog_pointer(policy: Path) -> dict[str, Any] | None:
    """How node-mode Curate asks the catalog, labelled like everything else it reads; None without one."""
    from . import catalog_query
    from .catalog import CatalogStore
    current = read_json(CatalogStore(policy).root / 'CURRENT.json')
    if not current:
        return None
    return catalog_query.pointer(policy, current['version'], view='labelled')


#: Roles that may read the tree, and whether they get the whole outline or the cards
#: of the nodes their ticket targets.
READERS = {'search_policy': 'outline', 'idea': 'outline', 'draft': 'cards', 'improve': 'cards', 'debug': 'cards'}


def coverage(policy: Path, state: Mapping[str, Any], entries: Mapping[str, Any]) -> dict[str, list[str]]:
    """This campaign's experiments at each tree node: their mechanism identities through the
    migration aliases, and the nodes each accepted curation wrote."""
    legacy, found = aliases(policy), {}

    def add(ident, node_id):
        live = kt.resolve(state, legacy.get(ident, ident))
        if state['nodes'].get(live, {}).get('status') == 'active':
            found.setdefault(live, set()).add(node_id)

    for node_id, entry in entries.items():
        for mechanism in entry.get('mechanism_ids', []):
            add(mechanism, node_id)
    store = tree(policy)
    for path in sorted((_directory(policy) / 'curate').glob('*.json')):
        current = read_json(path) or {}
        if current.get('status') == 'accepted' and current.get('seq'):
            for patch in store.patches(current['seq']):
                if patch['patch_id'] == current['patch_id']:
                    for ident in kt.touched(patch):
                        add(ident, current['node_id'])
    return {ident: sorted(nodes) for ident, nodes in sorted(found.items())}


def own_state(state, campaign):
    """The tree with only this campaign's insights, for a campaign that reads no foreign ones."""
    state = copy.deepcopy(dict(state))
    state['insights'] = {ident: insight for ident, insight in state['insights'].items()
                         if insight['support']['campaign'] == campaign}
    return state


def reader_context(policy: Path, snapshot: Mapping[str, Any], ticket: Mapping[str, Any], role: str,
                   entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """What a research role may read of the tree: optional, beside web search, at a pinned sequence.

    Planning reads the sequence the last close pinned for the round it plans, so
    a writer in another campaign never changes its request; a ticket reads its
    round's pin. Without a pin (the first plan) it reads the latest tree.
    """
    if not enabled(policy) or role not in READERS:
        return None
    store = tree(policy)
    planning = ticket.get('round') if ticket.get('round') is not None else int(snapshot.get('round', 0)) + 1
    state = store.view(pinned(policy, planning))
    campaign = Path(policy).parent.name
    if not settings(policy)['read_foreign']:
        state = own_state(state, campaign)
    result = {'path': str(store.root), 'seq': state['seq'], 'campaign': campaign,
              'read': (f'python3 src/protocol/knowledge_tree.py search|show|outline --tree {store.root} '
                       f"--seq {state['seq']}"),
              'order': ('1. Read the tree first: the outline or the cards here, then `read` with search or show '
                        'for the problem at hand. Its mechanisms, insights and counterexamples are what campaigns '
                        'have learned, classified and kept current by Curate. '
                        "2. An insight's support names its campaign, round and experiment node IDs: follow it with "
                        "`trace` to the experiment's summary, code, results, Analyze report, logs and "
                        'trajectories, and open only the files the question needs. '
                        '3. When the tree is not enough, query the catalog (`context.catalog.query`) for the full '
                        'history and for experiments the tree does not hold, or search the literature for a '
                        'method. 4. Record what you adopt in knowledge_basis: the tree nodes and insights, the '
                        'experiments you traced or found (`experiment_node_ids`) and outside sources '
                        '(`literature`).'),
              # A design role in a campaign that anonymizes reads labels whichever campaign it traces into.
              'trace': ('python3 src/protocol/research_catalog.py --run-tag CAMPAIGN locate NODE_ID'
                        + (' --view labelled' if anonymity.enabled(policy) else '')
                        + f'  (this campaign is {campaign}; use the campaign the support names)'),
              'note': ('An insight from another campaign or scenario is a prior to adapt, never this '
                       "campaign's evidence.")}
    if READERS[role] == 'outline':
        result['outline'] = kt.outline(state)
        result['tried_here'] = coverage(policy, state, entries)
    else:
        result['cards'] = {ident: kt.card(state, ident) for ident in _related(state, policy, ticket)}
        if not result['cards']:
            # The task names no tree node yet: start from the outline, then show or search.
            result['outline'] = kt.outline(state)
    return result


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
