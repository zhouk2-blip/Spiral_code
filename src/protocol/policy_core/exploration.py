"""Pure exploration-window accounting and paired formal-Anchor comparisons."""
from __future__ import annotations

import copy
import math
import statistics

from . import ProtocolError, TERMINAL_TICKET_STATES, finite_float

WINDOW_LIMIT = 20
RECOVERY_LIMIT = 2
#: Plan obstacles one direction (Parent and approach, or objective) may return per window.
OBSTACLE_LIMIT = 2
COUNTED_KINDS = {'improve', 'ablation'}


def selected_lineage(snapshot):
    identity = (snapshot.get('research_direction') or {}).get('selected_lineage')
    return snapshot['lineages'].get(identity)


def open_window(snapshot):
    lineage = selected_lineage(snapshot)
    if not lineage or snapshot['campaign_status'] != 'research_in_depth':
        raise ProtocolError('exploration windows require Research in Depth')
    previous = lineage.get('exploration_window')
    if previous and previous['status'] != 'closed':
        return previous
    number = int((previous or {}).get('window_id', 0)) + 1
    lineage['exploration_window'] = {
        'window_id': number, 'opened_round': snapshot['round'], 'anchor': lineage['anchor'],
        'profile_epoch': (snapshot.get('profile_epoch') or {}).get('epoch'), 'limit': WINDOW_LIMIT,
        'registered_ticket_ids': [], 'tickets': {}, 'status': 'open', 'end_decision': None,
        'ablation_required': False, 'ablation_mechanism_ids': [],
    }
    return lineage['exploration_window']


def sync_tickets(snapshot):
    lineage = selected_lineage(snapshot)
    window = (lineage or {}).get('exploration_window')
    if not window or window['status'] == 'closed':
        return
    for identity, ticket in snapshot.get('tickets', {}).items():
        if identity not in window['tickets']:
            continue
        entry = window['tickets'][identity]
        for key in ('status', 'node_id', 'execution_started', 'execution_status', 'completed_seeds', 'plan_obstacle'):
            if key in ticket:
                entry[key] = copy.deepcopy(ticket[key])
        entry['execution_started'] = bool(entry.get('execution_started') or
            ticket.get('status') in {'completed', 'failed'} or ticket.get('completed_seeds'))


def _spends(entry):
    """A registered improve/ablation spends a position unless cancelled before execution."""
    return entry['kind'] in COUNTED_KINDS and not (
        entry['status'] == 'cancelled' and not entry.get('execution_started'))


def used(window):
    return sum(_spends(entry) for entry in window['tickets'].values())


# -- break-in reservations ----------------------------------------------------
#
# The first introduction of an external method or pretrained model may hold
# 2-3 follow-up positions for its route. They come out of the same twenty: the
# window commits its spent positions plus every unredeemed reservation. A
# follow-up redeems one reservation and is charged once; cancelling it before
# execution returns the reservation while the route is active. Ending the route,
# completing its goal or closing the window releases what is left. The method's
# stable identity is remembered across windows, so renaming or re-introducing
# it never earns another reservation.

def identity(introduction):
    """Stable anchors of an external method: its source URLs and model hashes."""
    anchors = sorted({url.rstrip('/').lower() for url in introduction.get('source_urls', [])}
                     | set(introduction.get('asset_sha256', [])))
    if not anchors:
        raise ProtocolError('an external introduction needs source URLs or model hashes as its identity')
    return anchors


def redeemed(window, reservation):
    return [tid for tid in reservation['redeemed_ticket_ids'] if _spends(window['tickets'][tid])]


def unredeemed(window, reservation):
    """Positions a reservation still holds back for follow-ups not yet run."""
    return max(0, reservation['reserved'] - len(redeemed(window, reservation)))


def outstanding(window):
    return sum(unredeemed(window, reservation)
               for reservation in (window.get('reservations') or {}).values()
               if reservation['status'] == 'active')


def committed(window):
    """Spent positions plus positions held for unredeemed break-in follow-ups."""
    return used(window) + outstanding(window)


def fresh(lineage):
    """No position of the current window is committed yet, so its profile may still change."""
    window = (lineage or {}).get('exploration_window')
    return not window or window['status'] == 'closed' or (window['status'] == 'open' and not committed(window))


def _all_windows(lineage):
    """Closed windows first, then the current one (an empty dict before any opens)."""
    return [*lineage.get('exploration_history', []), lineage.get('exploration_window') or {}]


def introduced_identities(lineage):
    """Every identity that already received a reservation, in any window of the lineage."""
    windows = _all_windows(lineage)
    return {anchor: {'approach_id': approach_id, 'window_id': window.get('window_id')}
            for window in windows for approach_id, reservation in (window.get('reservations') or {}).items()
            for anchor in reservation['identity']}


def reserved_approaches(lineage):
    return {approach_id for window in _all_windows(lineage) for approach_id in (window.get('reservations') or {})}


def release(window, approach_id, reason, status='released'):
    reservation = (window.get('reservations') or {}).get(approach_id)
    if reservation and reservation['status'] == 'active':
        reservation.update(status=status, release_reason=reason,
                           released_unused=unredeemed(window, reservation))


def context(snapshot, view, lineage_id):
    state = copy.deepcopy(snapshot)
    lineage = state['lineages'][lineage_id]
    if not lineage.get('exploration_window'):
        open_window(state)
    sync_tickets(state)
    window = copy.deepcopy(lineage['exploration_window'])
    # Only an active reservation holds positions. ``remaining`` is twenty minus
    # ``used`` and ``outstanding`` both, so it is already net of what is held, and
    # a released route's positions are back in it rather than shown as still held.
    window['used'] = used(window)
    window['outstanding'] = outstanding(window)
    window['reserved_followups'] = {approach_id: {'reserved': r['reserved'], 'redeemed': len(redeemed(window, r)),
                                                  'outstanding': unredeemed(window, r) if r['status'] == 'active' else 0,
                                                  'status': r['status']}
                                    for approach_id, r in (window.get('reservations') or {}).items()}
    window['remaining'] = max(0, WINDOW_LIMIT - committed(window))
    window['node_ids'] = sorted({entry['node_id'] for entry in window['tickets'].values()
                                if entry.get('node_id') and entry['kind'] in COUNTED_KINDS | {'recovery'}})
    window['pending_ticket_ids'] = sorted(identity for identity, entry in window['tickets'].items()
                                          if entry['status'] not in TERMINAL_TICKET_STATES)
    window['ablation_satisfied'] = ablation_satisfied(window, view)
    return window


def register(snapshot, tickets, reservations=None, releases=()):
    """Charge new tickets and break-in reservations against the window's twenty positions."""
    window = open_window(snapshot)
    sync_tickets(snapshot)
    if window['status'] != 'open':
        raise ProtocolError('exploration window awaits reselect-anchor; no new tickets may be registered')
    if len({ticket['ticket_id'] for ticket in tickets}) != len(tickets):
        raise ProtocolError('duplicate ticket identities in window registration')
    before = committed(window)
    held = window.setdefault('reservations', {})
    for approach_id in releases:
        release(window, approach_id, 'its route ended or its goal was completed')
    new = [ticket for ticket in tickets if ticket['ticket_id'] not in window['tickets']]
    for ticket in new:
        window['tickets'][ticket['ticket_id']] = copy.deepcopy(ticket)
        if ticket['kind'] in COUNTED_KINDS:
            window['registered_ticket_ids'].append(ticket['ticket_id'])
    known = introduced_identities(selected_lineage(snapshot))
    for approach_id, request in sorted((reservations or {}).items()):
        if approach_id in held:
            continue
        clash = sorted(set(request['identity']) & set(known))
        if clash:
            earlier = known[clash[0]]
            raise ProtocolError(f"external method {clash[0]} already received its break-in reservation under "
                                f"approach {earlier['approach_id']} in window {earlier['window_id']}; renaming or "
                                "re-introducing it does not grant another")
        if request['reserved'] not in (2, 3) or request['initial_ticket_id'] not in {t['ticket_id'] for t in new}:
            raise ProtocolError('a break-in reservation holds 2-3 follow-ups and registers with its initial experiment')
        held[approach_id] = {**copy.deepcopy(request), 'approach_id': approach_id,
                             'redeemed_ticket_ids': [], 'status': 'active'}
    for ticket in new:
        reservation = held.get(ticket.get('approach_id'))
        if (ticket['kind'] in COUNTED_KINDS and reservation and reservation['status'] == 'active'
                and ticket['ticket_id'] != reservation['initial_ticket_id']
                and len(redeemed(window, reservation)) < reservation['reserved']):
            reservation['redeemed_ticket_ids'].append(ticket['ticket_id'])
    if committed(window) > WINDOW_LIMIT:
        raise ProtocolError(f'exploration window has {WINDOW_LIMIT - before} remaining positions after '
                            f'reserved break-in follow-ups; requested {committed(window) - before}')
    return window


def check_continuation(position, anchor, view, epoch):
    """A Parent must be evaluated and analyzed; a non-Anchor one needs a continuation.

    Score below the Anchor, Anchor ineligibility and a performance task
    regression do not bar a Parent. A refuted intervention ends its prediction,
    not its route and not its code: the next Child may test a different
    mechanism or a substantive intervention on the obstacle that result showed,
    but not the same mechanism extended, retuned or renamed.
    """
    parent = view['nodes'][position['parent_node_id']]
    if position['kind'] == 'replication':
        return
    if parent.get('profile_epoch') != epoch:
        raise ProtocolError('research Parent must belong to the current profile epoch')
    if position['kind'] == 'recovery':
        if parent.get('mechanism_result') == 'refuted':
            raise ProtocolError('a scientifically refuted mechanism is not repaired by recovery; '
                                'plan any new mechanism as a counted improve')
        if not technical_failure(parent):
            raise ProtocolError('recovery requires a technical failure that left the mechanism untested')
        if not parent.get('research_intent') or not parent['research_intent'].get('mechanism_signature'):
            raise ProtocolError('recovery requires the original bound Research Intent and mechanism_signature')
    elif (not (parent.get('aggregate_score') or {}).get('complete') or not parent.get('mechanism_result')):
        raise ProtocolError('a descendant requires its Parent evaluation and analysis to be complete')
    if parent['node_id'] == anchor:
        return
    continuation = position.get('continuation')
    if not continuation:
        raise ProtocolError('a non-Anchor Parent requires a structured continuation')
    if not str(continuation.get('constraint_basis') or '').strip():
        raise ProtocolError('continuation must give its constraint_basis; a boolean claim is not evidence')
    references = continuation['result_node_ids']
    if parent['node_id'] not in references or set(references) - set(view['nodes']):
        raise ProtocolError('continuation must cite its Parent result and known evidence nodes')
    if continuation['hard_constraints_satisfied'] is not True or not continuation['testable_adjustment']:
        raise ProtocolError('this continuation has no testable adjustment or satisfiable hard constraints; plan a '
                            'different position, or end the approach with a stop_basis of its own scope')
    _check_mechanism_change(position, parent, view, continuation.get('mechanism_change'))


#: A numeric retune, and the relations that keep testing the Parent's own mechanism.
RETUNE = 'parameter_adjustment'
SAME_MECHANISM = {'extends_parent_mechanism', RETUNE}


def _relation(node):
    """The mechanism_change relation a node's own continuation registered, if any."""
    continuation = (node.get('research_intent') or {}).get('continuation') or {}
    return (continuation.get('mechanism_change') or {}).get('relation')


def _check_mechanism_change(position, parent, view, change):
    if not change:
        raise ProtocolError('continuation must give its mechanism_change: how this Child relates to what its '
                            'Parent tested, and what it inherits from the Parent code')
    identity = parent['node_id']
    ancestry, current = [], identity
    while current in view['nodes'] and current not in ancestry:
        ancestry.append(current)
        current = view['nodes'][current].get('parent_id')
    for capability in change.get('inherited_capabilities', []):
        for cited in capability['evidence_node_ids']:
            if cited not in ancestry:
                raise ProtocolError(f'an inherited capability cites {cited}, which is neither Parent {identity} nor on '
                                    'its code ancestry; a Child inherits only what its Parent code contains')
            node = view['nodes'][cited]
            if technical_failure(node) or not node.get('mechanism_result'):
                raise ProtocolError(f'an inherited capability cites {cited}, whose mechanism never executed or was not '
                                    'analyzed; a capability not yet implemented and measured is not inherited')
    relation = change['relation']
    if parent.get('mechanism_result') == 'refuted':
        if relation in SAME_MECHANISM:
            raise ProtocolError(f'Parent {identity} refuted its mechanism; extending or retuning that mechanism is not '
                                'a new hypothesis. Register a different mechanism, or a substantive intervention on '
                                'the obstacle its result showed')
        tested = set((parent.get('research_intent') or {}).get('mechanism_ids') or [])
        targets = set(position.get('mechanism_ids') or [])
        if relation == 'different_mechanism' and tested and targets and targets <= tested:
            raise ProtocolError(f'this position targets only mechanism identities {sorted(targets)} that refuted '
                                f'Parent {identity} already tested; a new name does not make a different mechanism')
    if relation == RETUNE and _relation(parent) == RETUNE:
        raise ProtocolError(f'Parent {identity} was itself a numeric retune; a retune may not follow a retune. '
                            'Change the mechanism or intervene on an observed obstacle')


def parent_record(node):
    """The Parent's result as it stood when a Child was planned on it, kept with the Child."""
    score = node.get('aggregate_score') or {}
    return {'node_id': node['node_id'], 'mechanism_result': node.get('mechanism_result'),
            'technical_failure': technical_failure(node), 'anchor_eligibility': node.get('anchor_eligibility'),
            'macro_mean': score.get('macro_mean'),
            'paired_delta_versus_parent': (score.get('paired_delta_versus_anchor') or {}).get('macro_mean'),
            'mechanism_ids': list((node.get('research_intent') or {}).get('mechanism_ids') or []),
            'mechanism_signature': node.get('mechanism_signature')
                                   or (node.get('research_intent') or {}).get('mechanism_signature'),
            'continuation_relation': _relation(node)}


def check_retunes(portfolio, snapshot, view):
    """A Parent gets one numeric retune; another must change the mechanism or address an obstacle."""
    earlier = {}
    for identity, node in view['nodes'].items():
        if _relation(node) == RETUNE and node.get('parent_id'):
            earlier.setdefault(node['parent_id'], identity)
    for identity, ticket in snapshot.get('tickets', {}).items():
        relation = ((ticket.get('continuation') or {}).get('mechanism_change') or {}).get('relation')
        if (relation == RETUNE and ticket.get('parent_node_id')
                and not (ticket.get('status') == 'cancelled' and not ticket.get('execution_started'))):
            earlier.setdefault(ticket['parent_node_id'], identity)
    for index, position in enumerate(portfolio, 1):
        relation = ((position.get('continuation') or {}).get('mechanism_change') or {}).get('relation')
        if relation != RETUNE:
            continue
        parent = position['parent_node_id']
        if parent in earlier:
            raise ProtocolError(f'portfolio position {index}: Parent {parent} already had its numeric retune '
                                f'({earlier[parent]}); retuning numbers again after a result is score-chasing')
        earlier[parent] = f'portfolio position {index}'


def contribution_probe(position):
    """A position that probes a contribution rather than improving the Parent."""
    return position['kind'] == 'ablation' or position.get('intervention_direction') == 'validate'


def check_ablation(position, view):
    """Search Policy schedules an ablation for a stated question, never to fill a share of the round."""
    if not contribution_probe(position):
        return
    basis = position.get('ablation_basis')
    if not basis:
        raise ProtocolError('an ablation needs ablation_basis: the question it answers, why existing evidence '
                            'does not answer it, and which decision its result changes')
    unknown = sorted(set(basis.get('evidence_node_ids', [])) - set(view['nodes']))
    if unknown:
        raise ProtocolError(f'ablation_basis cites unknown evidence {unknown}')


def technical_failure(node):
    """A failed execution, or an analyzed run whose target mechanism never executed."""
    if node.get('execution_status') in {'buggy', 'retryable', 'failed', 'timeout'}:
        return True
    failure = (node.get('activation_evidence') or {}).get('execution_failure') or {}
    return node.get('mechanism_result') == 'inconclusive' and failure.get('mechanism_executed') is False


def recovery_source(node_id, view):
    """The original failed node and its bound intent, consistent along the recovery chain."""
    origin = recovery_origin(node_id, view)
    intent = copy.deepcopy(view['nodes'][origin].get('research_intent'))
    current = node_id
    while current != origin:
        node = view['nodes'][current]
        if node.get('research_intent') != intent:
            raise ProtocolError(f'recovery chain node {current} does not carry the original bound intent of {origin}')
        current = node['parent_id']
    return origin, intent


def check_obstacles(positions, window):
    """Bound re-planning: a direction stopped twice by plan obstacles must change."""
    def direction(entry):
        return entry.get('parent_node_id'), entry.get('approach_id') or entry.get('objective')
    stopped = [direction(entry) for entry in window['tickets'].values() if entry.get('plan_obstacle')]
    for position in positions:
        if stopped.count(direction(position)) >= OBSTACLE_LIMIT:
            raise ProtocolError(f'{OBSTACLE_LIMIT} plan obstacles already stopped this direction in the window; '
                                'revise its scope or drop it')


def recovery_origin(node_id, view):
    visited = set()
    while node_id not in visited:
        visited.add(node_id)
        node = view['nodes'].get(node_id) or {}
        if node.get('role') != 'recovery' or not node.get('parent_id'):
            return node_id
        node_id = node['parent_id']
    raise ProtocolError('cyclic recovery ancestry')


def check_recoveries(portfolio, snapshot, view):
    lineage = selected_lineage(snapshot)
    prior = lineage.get('recovery_registrations', {})
    additions = {}
    for position in portfolio:
        if position['kind'] == 'recovery':
            origin = recovery_origin(position['parent_node_id'], view)
            additions[origin] = additions.get(origin, 0) + 1
    for origin, added in additions.items():
        archived = {identity for identity, node in view['nodes'].items()
                    if node.get('role') == 'recovery' and recovery_origin(identity, view) == origin}
        existing = len(archived) + sum(entry['origin'] == origin and entry.get('node_id') not in archived
                                      for entry in prior.values())
        if existing + added > RECOVERY_LIMIT:
            raise ProtocolError(f'failed node {origin}: recovery limit {RECOVERY_LIMIT}, existing={existing}, added={added}')


def is_contribution_attempt(window, entry):
    targets = set(window.get('ablation_mechanism_ids', []))
    return ((entry['kind'] == 'ablation' or entry.get('intervention_direction') in {'remove', 'validate'})
            and (not window.get('ablation_requires_target') or not targets or targets.intersection(entry.get('mechanism_ids', []))))


def ablation_satisfied(window, view):
    if not window.get('ablation_required'):
        return True
    for entry in window['tickets'].values():
        node = view['nodes'].get(entry.get('node_id')) or {}
        if (entry['status'] in {'completed', 'failed'} and node.get('mechanism_result')
                and is_contribution_attempt(window, entry)):
            return True
    return False


def require_settled(snapshot, view):
    window = selected_lineage(snapshot)['exploration_window']
    sync_tickets(snapshot)
    for entry in window['tickets'].values():
        if entry['status'] not in TERMINAL_TICKET_STATES:
            raise ProtocolError('window cannot end while registered tickets are unfinished')
        if entry['status'] == 'completed' and entry['kind'] in COUNTED_KINDS | {'recovery'}:
            node = view['nodes'].get(entry.get('node_id')) or {}
            if (not node.get('mechanism_result') or not (node.get('aggregate_score') or {}).get('complete')
                    or not set(snapshot['settings']['search_seeds']).issubset(node.get('evaluations', []))):
                raise ProtocolError('window cannot end before all completed nodes are analyzed')
        if entry['status'] == 'failed' and entry.get('node_id'):
            if not (view['nodes'].get(entry['node_id']) or {}).get('mechanism_result'):
                raise ProtocolError('failed node must be analyzed before window selection')


def check_end_decision(decision, view, research_state=None):
    if not decision:
        raise ProtocolError('empty portfolio requires an explicit window_end decision')
    references = decision['evidence_node_ids']
    if not references or set(references) - set(view['nodes']):
        raise ProtocolError('window_end requires known result evidence')
    for comparison in decision['candidate_comparisons']:
        if comparison['node_id'] not in view['nodes']:
            raise ProtocolError('window_end candidate comparison cites unknown evidence')
    if decision['reason'] == 'no_supported_routes' and research_state:
        active = {identity for identity, route in research_state.get('approaches', {}).items()
                  if route['status'] == 'active'}
        if active:
            raise ProtocolError('no_supported_routes requires suspending, blocking or ending every active approach')


def end_window(snapshot, view, decision=None, research_state=None):
    window = open_window(snapshot)
    require_settled(snapshot, view)
    if used(window) < WINDOW_LIMIT:
        check_end_decision(decision, view, research_state)
    window['end_decision'] = copy.deepcopy(decision) if decision else {'reason': 'capacity_exhausted'}
    window['status'] = 'awaiting_selection'


def paired_comparison(snapshot, view, node_id, anchor_id):
    seeds = [str(seed) for seed in snapshot['settings']['search_seeds']]
    replicas = view.get('replicas', {})
    candidate = replicas.get(node_id, {})
    anchor = replicas.get(anchor_id, {})
    tasks = {}
    for task in snapshot['settings']['task_ids']:
        differences = []
        for seed in seeds:
            value = finite_float((candidate.get(seed) or {}).get('per_task_scores', {}).get(task))
            reference = finite_float((anchor.get(seed) or {}).get('per_task_scores', {}).get(task))
            if value is None or reference is None:
                return {'anchor': anchor_id, 'paired_complete': False, 'task_safe': False, 'tasks': tasks}
            differences.append(value - reference)
        mean = statistics.fmean(differences)
        error = statistics.stdev(differences) / math.sqrt(len(differences)) if len(differences) > 1 else 0.0
        margin = snapshot['settings']['task_regression_margins'][task]
        regression = -mean > margin + 1e-12 and -mean > 2 * error + 1e-12
        tasks[task] = {'by_seed': dict(zip(seeds, differences)), 'mean_delta': mean,
                       'standard_error': error, 'margin': margin, 'material_regression': regression}
    return {'anchor': anchor_id, 'paired_complete': True,
            'task_safe': not any(task['material_regression'] for task in tasks.values()), 'tasks': tasks}


def finish_window(snapshot, shortlist):
    lineage = selected_lineage(snapshot)
    window = lineage['exploration_window']
    sync_tickets(snapshot)
    for approach_id in sorted(window.get('reservations') or {}):
        release(window, approach_id, 'the exploration window closed', status='settled_at_close')
    window['reservation_settlement'] = {approach_id: r.get('released_unused', 0)
                                        for approach_id, r in (window.get('reservations') or {}).items()}
    window.update(status='closed', closed_round=snapshot['round'], selected_anchor=lineage['anchor'])
    lineage.setdefault('exploration_history', []).append(copy.deepcopy(window))
    barren = lineage['anchor'] == window['anchor'] and not (set(shortlist['candidates']) - {window['anchor']})
    count = lineage.get('unchanged_empty_windows', 0) + 1 if barren else 0
    lineage['unchanged_empty_windows'] = count
    if count >= 2:
        snapshot['saturation_notice'] = {'reason': 'two consecutive windows retained the same Anchor with no other eligible candidate',
            'round': snapshot['round'], 'window_id': window['window_id'], 'anchor': lineage['anchor']}
    open_window(snapshot)
