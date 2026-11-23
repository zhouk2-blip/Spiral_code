"""What one campaign does next, read from its durable state.

``advance`` performs the deterministic steps that are ready and returns
everything else as work for the outer orchestrator: run one agent, run one
slot command, or wait for a human. The order of steps lives here. Every step
runs through a command of the ``Port`` that ``graph_policy`` supplies, so
advance and the individual subcommands stay one implementation.

This module keeps no copy of campaign state. The snapshot, the run-control
transactions, the binding journals, the slot files and the request and
response files are the state; here they are only read.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import re
from pathlib import Path
from typing import Any, Iterator, Mapping, Protocol

from . import ProtocolError, read_json
from . import agents, campaign, execution, exploration, handoffs, heldout, task_inputs

#: What one ``advance`` call reports.
#:   work         the outer orchestrator has agent or slot work to do
#:   waiting      work is underway outside advance (a seed run, a setup)
#:   human        the campaign waits at a human gate
#:   complete     the campaign is locked and its confirmation report is written
#:   blocked      a step failed or made no progress; the reason says why
#:   busy         another advance holds this campaign
#:   step_limit   the step bound was reached; call advance again
STATUSES = ('work', 'waiting', 'human', 'complete', 'blocked', 'busy', 'step_limit')

#: Deterministic steps one advance call may perform before it returns.
STEP_LIMIT = 32

#: Slot states before a smoke run has passed for the bound implementation.
SMOKE_DUE = {'building', 'implemented'}

#: What a performed step reports about its command's result.
_STEP_FIELDS = ('round', 'plan_hash', 'stage', 'campaign_status', 'ticket_id', 'node_id', 'status',
                'anchors', 'anchor', 'already_bound', 'already_closed', 'already_applied', 'window_status',
                'dossiers', 'locked', 'execution_slot_count')


class Port(Protocol):
    """Everything advance reads from, or does to, one campaign.

    Each command takes its own short campaign lock, exactly as its subcommand
    does when run alone.
    """
    paths: Any

    # Durable state.
    def snapshot(self) -> dict[str, Any]: ...
    def transactions(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]: ...
    def bindings(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]: ...
    def bound(self, ticket_id: str, role: str, phase: str, fingerprint: str) -> bool: ...
    def selection_path(self, snapshot: Mapping[str, Any]) -> Path: ...
    def resources_changed(self, snapshot: Mapping[str, Any]) -> bool: ...

    # Commands.
    def plan(self) -> Any: ...
    def sync_resources(self) -> Any: ...
    def close_round(self) -> Any: ...
    def publish_site(self, result: dict[str, Any]) -> Any: ...
    def reselect_anchor(self) -> Any: ...
    def dossiers(self) -> Any: ...
    def confirm(self) -> Any: ...
    def reserve(self, slot: int) -> Any: ...
    def bind(self, ticket_id: str, role: str, phase: str, response: Path) -> Any: ...
    def replay(self, binding: Mapping[str, Any]) -> Any: ...
    def brief(self, slot: int, role: str) -> Mapping[str, Any]: ...
    def check_report(self, snapshot: Mapping[str, Any], ticket: Mapping[str, Any], role: str,
                     report: Mapping[str, Any]) -> Any: ...
    def curations(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]: ...
    def curate(self, ticket_id: str) -> Any: ...


@contextlib.contextmanager
def exclusive(paths) -> Iterator[bool]:
    """One advance per campaign at a time; a second caller is told, never kept waiting.

    The lock covers only deterministic steps. No agent, seed run or human
    decision is awaited while it is held: advance returns that work instead.
    """
    paths.root.mkdir(parents=True, exist_ok=True)
    with (paths.root / '.advance.lock').open('a+b') as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def advance(port: Port, max_steps: int = STEP_LIMIT) -> dict[str, Any]:
    """Perform every deterministic step that is ready, then return the outer work.

    Finish saved run-control and binding work first, then close a finished
    round or plan the next one, reserve idle slots and bind the responses that
    have arrived. Agent, slot and human work is returned with stable
    identities; the orchestrator does it and calls advance again. A step that
    would run twice in one call is reported as blocked instead.
    """
    with exclusive(port.paths) as held:
        if not held:
            return outcome(port.snapshot(), 'busy', reason='another advance is running for this campaign')
        performed: list[dict[str, Any]] = []
        background: list[dict[str, Any]] = []

        def finish(result: dict[str, Any]) -> dict[str, Any]:
            # Background work (a site republication) is started, never waited on.
            return {**result, 'background': background} if background else result

        def stop(status: str, **fields: Any) -> dict[str, Any]:
            return finish(outcome(port.snapshot(), status, performed=performed, **fields))

        refused: dict[str, dict[str, Any]] = {}
        for _ in range(max_steps):
            try:
                decided = _next_step(port, port.snapshot(), refused)
            except ProtocolError as exc:
                return stop('blocked', reason=str(exc))
            if isinstance(decided, dict):
                return finish({**decided, 'performed': performed})
            step, target, action, refuse = decided
            if any((done['step'], done['target']) == (step, target) for done in performed):
                return stop('blocked', reason=f'{step} {target} made no progress')
            try:
                result = action()
            except agents.PendingAgentDecision as exc:
                return stop('work', work=[_campaign_agent_work(port.paths.root, step, exc)])
            except ProtocolError as exc:
                if refuse is not None:
                    try:
                        refused[target] = refuse(exc)
                    except ProtocolError as failure:
                        return stop('blocked', reason=f'{step} {target}: {exc}; {failure}')
                    continue
                if getattr(exc, 'response_path', None):
                    return stop('work', work=[_campaign_agent_work(port.paths.root, step, exc, rejection=str(exc))])
                return stop('blocked', reason=f'{step} {target}: {exc}')
            performed.append({'step': step, 'target': target, 'result': _step_summary(result)})
            if isinstance(result, Mapping):
                background.extend(result.get('background') or [])
        return stop('step_limit', reason=f'{max_steps} deterministic steps done; call advance again')


def _next_step(port: Port, snapshot, refused):
    """The next deterministic step as (step, target, action, refuse), or a stopping outcome."""
    paths = port.paths
    saved = port.transactions(snapshot)
    for item in saved:
        if item['kind'] == 'plan':
            return 'resume_plan', f"round-{item['round']}", port.plan, None
        if item['kind'] == 'round_close':
            return 'resume_round_close', f"round-{item['round']}", port.close_round, None
    for item in port.bindings(snapshot):
        return 'resume_binding', f"{item['ticket_id']}:{item['handoff']}", lambda: port.replay(item), None
    status, closed = snapshot['campaign_status'], campaign.round_closed(snapshot)
    if snapshot.get('locked') or status == 'complete':
        if status == 'complete' and not paths.confirmation.is_file():
            return 'confirm', 'confirmation', port.confirm, None
        return outcome(snapshot, 'complete',
                       confirmation=str(paths.confirmation) if paths.confirmation.is_file() else None)
    finishing = [item for item in saved if item['kind'] == 'finalization']
    if finishing and (closed or campaign.round_complete(snapshot)):
        # Recorded nodes still owe cleanup; finish it before the round moves on.
        return outcome(snapshot, 'work', work=[
            _slot_work(paths, 'finalize', item['ticket_id'], int(item['slot'])) for item in finishing])
    if closed:
        gate = _boundary(port, snapshot)
        if gate is not None:
            return gate
    if not closed and not snapshot.get('pending_anchor_selection') and campaign.round_complete(snapshot):
        # A knowledge-tree round closes only after each recorded research node was curated.
        owed = _curation_step(port, snapshot, refused)
        if isinstance(owed, tuple):
            return owed
        if owed:
            return outcome(snapshot, 'work', work=owed)
    if snapshot.get('pending_anchor_selection') or (not closed and campaign.round_complete(snapshot)):
        return ('close_round', f"round-{snapshot['active_plan']['round']}",
                lambda: port.publish_site(port.close_round()), None)
    if closed:
        if port.resources_changed(snapshot):
            return 'sync_resources', 'slurm', port.sync_resources, None
        held = _heldout_step(port, snapshot)
        if held is not None:
            return held
        window = _window(snapshot)
        suffix = f"-window-{window['window_id']}" if window else ''
        return 'plan', f"round-{int(snapshot['round']) + 1}{suffix}", port.plan, None
    return _round_step(port, snapshot, refused)


def _heldout_step(port: Port, snapshot):
    """Before the next round, a new Anchor is measured on the held-out suite with every slot.

    Only a repository with a held-out suite does this, and only in Research in
    Depth once the profile is baselined. The results are for the human: no agent
    context reads them, and a failed seed is recorded, not retried.
    """
    paths = port.paths
    if (snapshot['campaign_status'] != 'research_in_depth' or not heldout.enabled(paths.repo)
            or not (snapshot.get('profile_epoch') or {}).get('baselined')):
        return None
    anchor = (exploration.selected_lineage(snapshot) or {}).get('anchor')
    if not anchor or not (paths.run / 'nodes' / anchor / 'optimize.py').is_file():
        return None
    node_root = heldout.root(paths.repo, paths.run_tag) / anchor
    pending = heldout.pending(node_root, heldout.tasks(paths.repo))
    if not pending:
        return None
    busy = [seed for seed in pending if heldout.running(node_root, seed)]
    free = [seed for seed in pending if seed not in busy][:max(0, int(snapshot['settings']['execution_slot_count']) - len(busy))]
    work = [{'id': f'heldout:{anchor}:seed-{seed}', 'kind': 'slot', 'step': 'heldout', 'slot': slot,
             'node_id': anchor, 'seed': seed,
             'commands': [f'bash server/heldout_eval.sh {paths.run_tag} {anchor} {seed}'],
             'done_when': f'{node_root}/seed-{seed}/summary.json exists'}
            for slot, seed in enumerate(free, start=len(busy))]
    waiting = [{'id': f'heldout:{anchor}:seed-{seed}', 'kind': 'wait', 'node_id': anchor, 'seed': seed,
                'reason': f'held-out evaluation of the Anchor runs seed {seed}'} for seed in busy]
    return outcome(snapshot, 'work' if work else 'waiting', work=work, waiting=waiting)


def _window(snapshot):
    """The selected lineage's exploration window in Research in Depth, if any."""
    if snapshot['campaign_status'] != 'research_in_depth':
        return None
    lineage = exploration.selected_lineage(snapshot) or {}
    return lineage.get('exploration_window')


def _boundary(port: Port, snapshot):
    """At a closed round: a human gate, an ended window's selection, or nothing."""
    paths = port.paths
    status, human = snapshot['campaign_status'], None
    command = f'python3 src/protocol/graph_policy.py human --run-tag {paths.run_tag} --input ACTION.json'
    if status == 'awaiting_human_selection':
        if not any(paths.dossiers.glob('*.json')):
            return 'write_dossiers', f"round-{snapshot['round']}", port.dossiers, None
        human = {'gate': 'lineage_selection', 'actions': ['select_lineage'],
                 'dossiers': sorted(str(path) for path in paths.dossiers.glob('*.json'))}
    elif status == 'awaiting_finetune_selection':
        # Research in Depth was stopped: a human names the node Finetune refines.
        lineage = exploration.selected_lineage(snapshot) or {}
        human = {'gate': 'finetune_selection', 'actions': ['select_finetune_node'],
                 'selected_lineage': lineage.get('lineage_id'), 'formal_anchor': lineage.get('anchor')}
    elif status == 'awaiting_final_nomination' or (status == 'confirmation_pending'
                                                   and not snapshot.get('nominated_node')):
        # Finetune is finished. A campaign stopped before Finetune existed waits
        # here too, under the status it was stopped with.
        lineage = exploration.selected_lineage(snapshot) or {}
        human = {'gate': 'final_nomination', 'actions': ['nominate_final_node'],
                 'formal_anchor': lineage.get('anchor'),
                 'finetune_base_node': (snapshot.get('finetune') or {}).get('base_node')}
    window = _window(snapshot)
    if window and window['status'] == 'awaiting_selection':
        frozen = read_json(port.selection_path(snapshot))
        if frozen is not None and not frozen['candidates']:
            human = {'gate': 'empty_candidate_pool', 'actions': ['select_anchor', 'stop_research_in_depth'],
                     'shortlist': str(port.selection_path(snapshot)), 'window_id': window['window_id']}
        else:
            return 'reselect_anchor', f"window-{window['window_id']}", lambda: _reselect_anchor(port), None
    if human:
        return outcome(snapshot, 'human', human={**human, 'command': command})
    return None


def _reselect_anchor(port: Port):
    """Select the Anchor at an ended window; an empty candidate pool is left to a human."""
    try:
        return port.reselect_anchor()
    except campaign.CampaignError:
        frozen = read_json(port.selection_path(port.snapshot()))
        if frozen is not None and not frozen['candidates']:
            return {'status': 'empty_candidate_pool'}
        raise


def _round_step(port: Port, snapshot, refused):
    """In an open round: reserve an idle slot, take one ticket's deterministic step, or report the work."""
    paths = port.paths
    pool = execution.SlotPool(paths.slots, snapshot['settings']['assigned_gpu_ids'])
    reserved = {int(slot): ticket_id for slot, ticket_id in snapshot['slot_reservations'].items()}
    pending = any(ticket.get('status') == 'pending' for ticket in snapshot['tickets'].values())
    # A recorded node is curated while the other slots still run.
    owed = _curation_step(port, snapshot, refused)
    if isinstance(owed, tuple):
        return owed
    work, waiting = list(owed), []
    for slot in range(pool.count):
        marker = read_json(paths.slot_file(slot, 'finalized.json')) or {}
        if marker.get('run_tag') == paths.run_tag:
            work.append(_slot_work(paths, 'finalize', marker['ticket_id'], slot))
            continue
        if slot in reserved:
            found = _ticket_step(port, snapshot, snapshot['tickets'][reserved[slot]], refused)
            if isinstance(found, tuple):
                return found
            (work if found['kind'] in {'agent', 'slot'} else waiting).append(found)
            continue
        if not pending:
            continue
        unavailable = _slot_unavailable(paths, pool, slot)
        if unavailable:
            waiting.append({'id': f'slot-{slot}:unavailable', 'kind': 'wait', 'slot': slot, 'reason': unavailable})
            continue
        return 'reserve_slot', f'slot-{slot}', lambda: port.reserve(slot), None
    if not work and not waiting:
        return outcome(snapshot, 'blocked', reason='the open round has unfinished tickets on no slot')
    if not work and all(item.get('blocked') for item in waiting):
        return outcome(snapshot, 'blocked', waiting=waiting, reason='; '.join(item['reason'] for item in waiting))
    return outcome(snapshot, 'work' if work else 'waiting', work=work, waiting=waiting)


def _curation_step(port: Port, snapshot, refused):
    """Accept an answered node curation, or list the curations still owed as agent work."""
    owed = []
    for item in port.curations(snapshot):
        target = f"{item['ticket_id']}:curate:node"
        if target in refused:
            owed.append(refused[target])
        elif item['answered']:
            return ('curate_node', target, lambda item=item: port.curate(item['ticket_id']),
                    lambda exc, item=item: _curation_work(port.paths.root, item, exc))
        else:
            owed.append(_curation_work(port.paths.root, item))
    return owed


def _curation_work(policy, item, exc=None):
    """One node-mode Curate request; a refusal names the attempt to answer, which a conflict renews."""
    path = Path(getattr(exc, 'request_path', None) or item['request_path'])
    return {'id': f"{item['ticket_id']}:curate:node", 'kind': 'agent', 'step': 'knowledge', 'role': 'curate',
            'mode': 'node', 'ticket_id': item['ticket_id'],
            'task_spec': task_inputs.task_spec(policy, path, read_json(path)), 'request_path': str(path),
            'response_path': str(getattr(exc, 'response_path', None) or item['response_path']),
            'rejection': str(exc) if exc is not None else None, 'note': item.get('note')}


def _slot_unavailable(paths, pool, slot):
    record = read_json(pool.record_path(slot)) or {}
    owner = read_json(paths.slot_file(slot, 'ticket.json')) or {}
    if record.get('state') == 'busy' or owner:
        holder = owner.get('run_tag') or 'another run'
        return f"slot {slot} holds ticket {record.get('ticket_id') or (owner.get('ticket') or {}).get('ticket_id')} of {holder}"
    for suffix, reason in (('blueprint.json', 'an interrupted Blueprint binding'),
                           ('cleanup.json', 'an interrupted plan-obstacle cleanup'),
                           ('finalized.json', "another run's finalization")):
        if paths.slot_file(slot, suffix).exists():
            return f'slot {slot} has {reason}'
    if paths.worktree(slot).exists():
        return f'slot {slot} has a worktree with no reserved ticket; reconcile it before reuse'
    return None


def _ticket_step(port: Port, snapshot, ticket, refused):
    """One reserved ticket's next deterministic step, or the work or wait it needs."""
    paths = port.paths
    slot, ticket_id = int(ticket['slot']), ticket['ticket_id']
    try:
        handoffs.reservation(paths, snapshot, slot)
    except ProtocolError as exc:
        return {'id': f'{ticket_id}:reservation', 'kind': 'wait', 'ticket_id': ticket_id, 'slot': slot,
                'blocked': True, 'reason': str(exc)}
    if ticket['kind'] == 'blueprint':
        return _role_step(port, ticket, 'blueprint', refused)
    if not paths.worktree(slot).exists():
        return _slot_work(paths, 'setup', ticket_id, slot)
    if slot_state(paths, slot) is None:
        return {'id': f'{ticket_id}:setup', 'kind': 'wait', 'ticket_id': ticket_id, 'slot': slot,
                'reason': 'slot setup has not finished',
                'hint': 'if slot_setup.sh is not running, remove the slot worktree and run it again'}
    role = handoffs.due_role(snapshot, ticket)
    if role and not handoffs.formal_evaluation_started(paths, ticket):
        return _role_step(port, ticket, role, refused)
    progress, detail = evaluation(paths, ticket, seed_concurrency(snapshot))
    if progress == 'smoke':
        # Research agents start on the source; smoke needs the installed environment.
        return environment_wait(paths, ticket_id, slot) or _slot_work(paths, 'smoke', ticket_id, slot,
                                                                        seed=ticket['seeds'][0])
    if progress == 'seed':
        return _slot_work(paths, 'seed', ticket_id, slot, seeds=detail)
    if progress in {'smoke_running', 'seed_running'}:
        return {'id': f"{ticket_id}:{progress.removesuffix('_running')}" + (f'-{_seed_label(detail)}' if detail else ''),
                'kind': 'wait', 'ticket_id': ticket_id, 'slot': slot, 'reason': f'{progress} on slot {slot}'}
    if progress == 'smoke_failed':
        if ticket['kind'] in handoffs.INTENT_ROLE:
            return _role_step(port, ticket, handoffs.INTENT_ROLE[ticket['kind']], refused,
                              note=f'the smoke run failed ({detail}); repair the Candidate and write a new '
                                   'implementation record')
        return {'id': f'{ticket_id}:smoke', 'kind': 'wait', 'ticket_id': ticket_id, 'slot': slot, 'blocked': True,
                'reason': f'the smoke run of an inherited implementation failed; inspect {detail}'}
    # Hidden confirmation results are never shown to a research agent.
    hidden = set(ticket['seeds']) & set(snapshot['settings']['confirmation_seeds'])
    # Analyze alone. The chemistry of the output is read by trusted code into
    # the objective-separation readings in its context, not by a second agent.
    for role in [] if hidden else ['analyze']:
        report, _ = handoffs.report(paths, ticket, role)
        if report is None:
            return _agent_work(port, ticket, role)
        try:
            port.check_report(snapshot, ticket, role, report)
        except ProtocolError as exc:
            return _agent_work(port, ticket, role, rejection=str(exc))
    return _slot_work(paths, 'finalize', ticket_id, slot)


def _role_step(port: Port, ticket, role, refused, note=None):
    """Bind a per-ticket role's answered response, or ask the role for one."""
    ticket_id = ticket['ticket_id']
    phase = handoffs.request_phase(ticket, role)
    target = f'{ticket_id}:{role}:{phase}'
    if target in refused:
        return refused[target]
    response = handoffs.response_path(port.paths.root, ticket_id, role, phase)
    if response.is_file():
        try:
            _, fingerprint = handoffs.read_response(response)
        except ProtocolError as exc:
            return _agent_work(port, ticket, role, rejection=str(exc))
        if not port.bound(ticket_id, role, phase, fingerprint):
            return ('bind', target, lambda: port.bind(ticket_id, role, phase, response),
                    lambda exc: _agent_work(port, ticket, role, rejection=str(exc)))
        note = note or 'the bound response did not finish this phase; write a new response'
    return _agent_work(port, ticket, role, note=note)


def _agent_work(port: Port, ticket, role, *, rejection=None, note=None):
    slot = int(ticket['slot'])
    brief = port.brief(slot, role)
    return {'id': f"{ticket['ticket_id']}:{role}:{brief['phase']}", 'kind': 'agent', 'step': 'ticket',
            'role': role, 'phase': brief['phase'], 'ticket_id': ticket['ticket_id'], 'slot': slot,
            'task_spec': brief['task_spec'], 'request_path': brief['brief'], 'response_path': brief['response_path'],
            'reservation': str(port.paths.slot_file(slot, 'ticket.json')), 'rejection': rejection, 'note': note}


def _campaign_agent_work(policy, step, exc, rejection=None):
    path = Path(exc.request_path)
    request = read_json(path)
    return {'id': Path(exc.request_path).stem, 'kind': 'agent', 'step': step, 'role': exc.role,
            'payload_kind': request.get('payload_kind'), 'mode': (request.get('context') or {}).get('mode'),
            'task_spec': task_inputs.task_spec(policy, path, request),
            'request_path': str(path), 'response_path': str(exc.response_path), 'rejection': rejection}


def _seed_label(seeds) -> str:
    return '-'.join(str(seed) for seed in seeds)


def _slot_work(paths, step, ticket_id, slot, seed=None, seeds=None):
    """One slot command and what finishes it.

    A ``seed`` item covers every seed the slot runs together. One seed keeps the
    single-seed shape: ``seed`` holds it and ``done_when`` is its receipt. Several
    share one resource lease, and the item is done once every path in
    ``receipts`` exists.
    """
    tag, staging = paths.run_tag, paths.worktree(slot) / 'runs/staging'
    seeds = [int(value) for value in seeds or ()]
    receipts = [str(staging / f'seed-{value}' / 'execution.json') for value in seeds]
    if len(seeds) == 1:
        seed = seeds[0]
    command, done = {
        'setup': (f'bash server/slot_setup.sh {slot} {tag}', f'.slots/slot-{slot}.state exists'),
        'smoke': (f'bash server/slot_run.sh {slot} {tag} {seed} --smoke',
                  f'.slots/slot-{slot}.state reads smoke_passed or smoke_failed'),
        'seed': (f"bash server/slot_run.sh {slot} {tag} {','.join(str(value) for value in seeds)}",
                 receipts[0] if len(receipts) == 1 else 'every path in receipts exists'),
        'finalize': (f'bash server/slot_finalize.sh {slot} {tag}', 'the ticket is recorded and the slot is clean'),
    }[step]
    work = {'id': f'{ticket_id}:{step}' + (f'-{_seed_label(seeds)}' if step == 'seed' else ''), 'kind': 'slot',
            'step': step, 'ticket_id': ticket_id, 'slot': slot, 'seed': seed,
            'reservation': str(paths.slot_file(slot, 'ticket.json')), 'commands': [command], 'done_when': done}
    if step == 'seed':
        work.update(seeds=seeds, receipts=receipts)
    return work


def _step_summary(result):
    if not isinstance(result, Mapping):
        return result
    summary = {key: result[key] for key in _STEP_FIELDS if key in result}
    if isinstance(result.get('tickets'), list):
        summary['tickets'] = [ticket['ticket_id'] for ticket in result['tickets']]
    if isinstance(result.get('ticket'), Mapping):
        summary['ticket_id'] = result['ticket']['ticket_id']
    return summary


def environment_wait(paths, ticket_id, slot):
    """A wait while the slot's Candidate environment installs; blocked when the install failed or died."""
    marker = read_json(paths.slots / f'slot-{int(slot)}.env') or {'status': 'ready'}
    if marker.get('status') == 'ready':
        return None
    log = f'.slots/slot-{int(slot)}.env.log'
    retry = 'remove the slot worktree and run its setup again'
    if marker.get('status') == 'installing':
        pid = marker.get('pid')
        try:
            if pid:
                os.kill(int(pid), 0)
            return {'id': f'{ticket_id}:environment', 'kind': 'wait', 'ticket_id': ticket_id, 'slot': slot,
                    'reason': f'the node environment is still installing ({log})'}
        except (OSError, ValueError):
            pass
    return {'id': f'{ticket_id}:environment', 'kind': 'wait', 'ticket_id': ticket_id, 'slot': slot, 'blocked': True,
            'reason': f'the node environment install did not finish; inspect {log} and rerun it', 'hint': retry}


def slot_state(paths, slot) -> str | None:
    path = paths.slot_file(int(slot), 'state')
    return path.read_text(encoding='utf-8').strip() if path.is_file() else None


def seed_concurrency(snapshot: Mapping[str, Any]) -> int:
    """How many of a ticket's formal seeds its slot runs together.

    ``slot_seed_concurrency`` is optional in the campaign settings. Without it a
    slot runs one seed at a time, as every campaign frozen before it did.
    """
    return max(1, int((snapshot.get('settings') or {}).get('slot_seed_concurrency') or 1))


def running_seeds(state: str | None) -> list[int]:
    """The seeds a slot state names as running: ``running seed=0`` or ``running seeds=0,1,2``."""
    match = re.fullmatch(r'running seeds?=(\d+(?:,\d+)*)', state or '')
    return [int(value) for value in match[1].split(',')] if match else []


def running_state(seeds) -> str:
    """The slot state for these running seeds; one seed keeps the single-seed spelling."""
    seeds = [int(value) for value in seeds]
    return f'running seed={seeds[0]}' if len(seeds) == 1 else 'running seeds=' + ','.join(map(str, seeds))


def evaluation(paths, ticket: Mapping[str, Any], concurrency: int = 1) -> tuple[str, Any]:
    """Where a reserved ticket's evaluation stands on its slot.

    One of ``smoke``, ``smoke_running``, ``smoke_failed`` (with the log),
    ``seed`` or ``seed_running`` (with the seeds), or ``evaluated`` (with
    whether any seed succeeded). Seeds are due in ticket order, at most
    ``concurrency`` together, and no new seed is due while one of the slot's
    seeds still runs. A seed is finished when its execution receipt exists,
    success or failure.
    """
    staging = handoffs.staging(paths, ticket)
    state = slot_state(paths, ticket['slot'])
    receipts = {seed: read_json(staging / f'seed-{seed}' / 'execution.json') for seed in ticket['seeds']}
    if not any(receipts.values()) and not handoffs.formal_evaluation_started(paths, ticket):
        if state == 'smoke_running':
            return 'smoke_running', None
        if state == 'smoke_failed':
            return 'smoke_failed', staging / 'smoke' / 'smoke.log'
        if state in SMOKE_DUE:
            return 'smoke', None
    missing = [seed for seed in ticket['seeds'] if not receipts[seed]]
    if missing:
        running = [seed for seed in missing if seed in running_seeds(state)]
        if running:
            return 'seed_running', running
        return 'seed', missing[:max(1, int(concurrency))]
    return 'evaluated', any((receipt or {}).get('status') == 'ok' for receipt in receipts.values())


def outcome(snapshot: Mapping[str, Any], status: str, **fields: Any) -> dict[str, Any]:
    """One advance result: where the campaign stands and what happens next."""
    if status not in STATUSES:
        raise ValueError(f'unknown advance status {status}')
    lineage = (snapshot.get('research_direction') or {}).get('selected_lineage')
    window = ((snapshot['lineages'].get(lineage) or {}).get('exploration_window') or {}) if lineage else {}
    active = int((snapshot.get('active_plan') or {}).get('round', 0))
    return {'status': status, 'stage': snapshot['stage'], 'campaign_status': snapshot['campaign_status'],
            'round': snapshot['round'], 'open_round': active if active > int(snapshot['round']) else None,
            'window': window.get('window_id'), 'work': [], 'waiting': [], **fields}
