#!/usr/bin/env python3
"""CLI and orchestration adapter for the Agent-Directed Research Graph Protocol.

This file wires the command line to ``policy_core`` and holds the command
implementations ``advance`` composes. ``advance`` is the normal entry:
``policy_core.loop`` decides the next step from saved state and runs it through
``AdvancePort``, the same command functions the other subcommands expose for
compatibility and debugging.
Campaign rules live in ``policy_core.campaign``, evidence in
``policy_core.evidence``, research-agent dispatch in ``policy_core.agents``, and
slots and receipts in ``policy_core.execution``.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import fcntl
import functools
import json
import re
import subprocess
import shutil
import sys
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.protocol.policy_core import (  # noqa: E402
    TERMINAL_TICKET_STATES,
    ProtocolError,
    append_jsonl,
    canonical_hash,
    file_sha256,
    read_json,
    utc_now,
    validate_payload,
    write_json,
)
from src.protocol.policy_core import (  # noqa: E402
    agents,
    campaign,
    evidence,
    execution,
    molecules,
    paper_baseline,
    catalog,
    contexts,
    research,
    reviews,
    handoffs,
    catalog_maintenance,
    anonymity,
    knowledge_campaign,
    hypotheses,
    hypothesis_migration,
    literature,
    loop,
    close_recovery,
    site_publication,
    task_inputs,
    transactions,
    bundle_changes,
    exploration,
)


class Paths:
    """Resolved campaign paths for one run tag."""

    def __init__(self, repo: Path, run_tag: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", run_tag):
            raise ProtocolError("run_tag may contain only letters, digits, dot, underscore, hyphen")
        self.repo = repo
        self.run_tag = run_tag
        self.run = repo / "runs" / run_tag
        self.root = self.run / "policy"
        self.settings = self.root / "settings.json"
        self.snapshot = self.root / "snapshot.json"
        self.events = self.root / "events.jsonl"
        self.plans = self.root / "plans"
        self.shortlists = self.root / "shortlists"
        self.dossiers = self.root / "dossiers"
        self.reports = self.root / "reports"
        self.confirmation = self.root / "confirmation.json"
        self.human_actions = self.root / "human_actions.jsonl"
        self.slots = repo / ".slots"
        self.lock = self.root / ".lock"

    def worktree(self, slot: Any) -> Path:
        """The build worktree of one Execution Slot."""
        return self.repo / ".worktrees" / f"slot-{slot}"

    def slot_file(self, slot: Any, suffix: str) -> Path:
        """One slot's file under the shared .slots directory, e.g. ``slot-0.ticket.json``."""
        return self.slots / f"slot-{slot}.{suffix}"

    def ledger(self) -> evidence.Ledger:
        return evidence.Ledger(self.root)

    def adapter(self) -> agents.FileAdapter:
        return agents.FileAdapter(self.root)


@contextlib.contextmanager
def campaign_lock(paths: Paths) -> Iterator[None]:
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.lock.touch(exist_ok=True)
    paths.slots.mkdir(parents=True, exist_ok=True)
    with (paths.slots / '.handoff.lock').open('a+b') as shared, paths.lock.open("r+", encoding="utf-8") as handle:
        # Slot files are shared across runs; serialize metadata handoffs across
        # campaign locks as well. No evaluator or semantic wait holds this lock.
        fcntl.flock(shared.fileno(), fcntl.LOCK_EX)
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            with evidence.view_cache():
                yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            fcntl.flock(shared.fileno(), fcntl.LOCK_UN)


def load_snapshot(paths: Paths) -> dict[str, Any]:
    snapshot = read_json(paths.snapshot)
    if not isinstance(snapshot, dict):
        raise ProtocolError(
            f"no campaign snapshot at {paths.snapshot}; run 'graph_policy.py init' first"
        )
    return snapshot


def commit(paths: Paths, snapshot: Mapping[str, Any], event: str, detail: Mapping[str, Any]) -> None:
    write_json(paths.snapshot, snapshot)
    append_jsonl(
        paths.events,
        {
            "sequence": int(snapshot["sequence"]),
            "event": event,
            "stage": snapshot["stage"],
            "campaign_status": snapshot["campaign_status"],
            "round": int(snapshot["round"]),
            "detail": dict(detail),
            "at": utc_now(),
        },
    )


INTENT_ROLE = handoffs.INTENT_ROLE


def reused_node(ticket: Mapping[str, Any]) -> str | None:
    """The node a replication or baseline re-runs, if this ticket is one."""
    if str(ticket["kind"]) not in {"replication", "baseline"}:
        return None
    return ticket.get("node_id") or ticket.get("parent_node_id")


def require_ticket(snapshot: Mapping[str, Any], ticket_id: str) -> dict[str, Any]:
    ticket = snapshot["tickets"].get(ticket_id)
    if ticket is None:
        raise ProtocolError(f"unknown Research Ticket {ticket_id}")
    return ticket


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------


def init_command(paths: Paths, settings_path: Path) -> dict[str, Any]:
    with campaign_lock(paths):
        if paths.snapshot.is_file():
            raise ProtocolError(f"campaign {paths.run_tag} already exists")
        raw = read_json(settings_path)
        if not isinstance(raw, dict):
            raise ProtocolError(f"{settings_path} is not a campaign settings object")
        raw.setdefault("run_tag", paths.run_tag)
        allocation = execution.slurm_allocation()
        if allocation:
            raw['assigned_gpu_ids'] = allocation['assigned_gpu_ids']
        snapshot = campaign.initial_snapshot(raw)
        snapshot['hypothesis_tree'] = hypotheses.initialize(campaign.global_objective(snapshot)['research_question'])
        if allocation:
            snapshot['slurm_allocation'] = allocation
        write_json(paths.settings, snapshot["settings"])
        execution.SlotPool(paths.slots, snapshot["settings"]["assigned_gpu_ids"]).register()
        commit(paths, snapshot, "campaign_initialized", {"settings_hash": snapshot["settings_hash"]})
        return {
            "run_tag": paths.run_tag,
            "stage": snapshot["stage"],
            "settings_hash": snapshot["settings_hash"],
            "execution_slot_count": snapshot["settings"]["execution_slot_count"],
            "lineage_budget": len(snapshot["lineages"]),
        }


def hypotheses_command(paths, ident=None):
    snapshot = load_snapshot(paths)
    tree = snapshot.get('hypothesis_tree')
    if tree is None:
        raise ProtocolError('campaign has no hypothesis state; preview adopt-hypotheses at a settled boundary')
    nodes = tree['nodes']
    if ident is None:
        result = {'round': snapshot['round'], 'frontier': {i: {
            'parent_id': row['parent_id'], 'question': row['question'],
            'assessment': (row['summaries'][-1]['assessment'] if row['summaries'] else 'unknown')}
            for i, row in nodes.items()}}
    elif ident in nodes:
        result = {'id': ident, 'path': list(reversed(list(hypotheses.ancestors(nodes, ident)))), **nodes[ident]}
    else:
        raise ProtocolError('unknown hypothesis ID')
    if anonymity.enabled(paths.root):
        return anonymity.present(result, paths.run, anonymity.for_campaign(paths.root, snapshot))
    return result


def adopt_hypotheses_command(paths, *, apply=False, mapping=None):
    """Preview by default. Only the snapshot commit activates the new protocol."""
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        assignments = read_json(mapping) if mapping is not None else {}
        if 'hypothesis_tree' in snapshot:
            receipt = snapshot['hypothesis_tree'].get('adoption', {})
            if mapping is not None and receipt.get('mapping') != assignments:
                raise ProtocolError('campaign already adopted another historical mapping')
            return {'status': 'already_active', 'receipt': receipt}
        if (snapshot.get('locked') or not catalog.safe_boundary(snapshot)
                or pending_transactions(paths, snapshot) or pending_bindings(paths, snapshot)
                or read_json(paths.root / 'catalog/reviews/PENDING.json')):
            raise ProtocolError('adopt at a settled unlocked boundary with all pending work resolved')
        tree, archive, receipt = hypothesis_migration.preview(paths.root, snapshot,
            paths.ledger().view('campaign', snapshot), assignments)
        if apply:
            path = paths.root / 'hypotheses' / 'migration' / (receipt['archive_hash'] + '.json')
            if path.exists() and canonical_hash(read_json(path)) != receipt['archive_hash']:
                raise ProtocolError('historical migration archive failed integrity check')
            if not path.exists():
                write_json(path, archive)
            snapshot = campaign.advance(snapshot)
            snapshot['hypothesis_tree'] = tree
            commit(paths, snapshot, 'hypotheses_adopted', receipt)
        return {'status': 'adopted' if apply else 'preview', 'receipt': receipt}


def _sync_resources_locked(paths: Paths, snapshot, allocation):
    """Apply a live allocation only before an unfrozen round, under campaign_lock."""
    if (allocation is None or snapshot.get('locked') or not campaign.round_closed(snapshot)
            or pending_transactions(paths, snapshot) or pending_bindings(paths, snapshot)):
        return snapshot
    gpu_ids = allocation['assigned_gpu_ids']
    changed = snapshot['settings']['assigned_gpu_ids'] != gpu_ids
    obsolete = execution.check_slot_resize(paths.slots, gpu_ids)
    updated = snapshot
    if changed or snapshot.get('slurm_allocation') != allocation:
        updated = campaign.update_execution_resources(snapshot, gpu_ids)
        updated['slurm_allocation'] = allocation
        commit(paths, updated, 'execution_resources_synced', {
            'previous_gpu_ids': snapshot['settings']['assigned_gpu_ids'],
            'allocation': allocation, 'settings_hash': updated['settings_hash'],
        })
    # Repeating a sync repairs mirrors after any post-commit interruption.
    write_json(paths.settings, updated['settings'])
    execution.SlotPool(paths.slots, gpu_ids).register()
    for path in obsolete:
        path.unlink(missing_ok=True)
    return updated


def sync_resources_command(paths: Paths, allocation) -> dict[str, Any]:
    with campaign_lock(paths):
        snapshot = _sync_resources_locked(paths, load_snapshot(paths), allocation)
        return {'execution_slot_count': snapshot['settings']['execution_slot_count'],
                'slurm_allocation': snapshot.get('slurm_allocation')}


def sync_command(paths: Paths) -> dict[str, Any]:
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        snapshot = _sync_resources_locked(paths, snapshot, execution.slurm_allocation())
        pool = execution.SlotPool(paths.slots, snapshot["settings"]["assigned_gpu_ids"])
        pool.register()
        recovered = execution.recover(pool, paths.slots, run_tag=paths.run_tag, settings_hash=snapshot['settings_hash'])
        view = paths.ledger().view("campaign", snapshot)
        commit(paths, snapshot, "campaign_synced", {"recovered_slots": recovered})
        return {
            "run_tag": paths.run_tag,
            "stage": snapshot["stage"],
            "campaign_status": snapshot["campaign_status"],
            "round": snapshot["round"],
            "node_count": len(view["nodes"]),
            "execution_slot_count": pool.count,
            "recovered_slots": recovered,
        }


def plan_command(paths: Paths) -> dict[str, Any]:
    with campaign_lock(paths):
        answered: list[tuple[Any, Any]] = []
        try:
            return _plan_locked(paths, answered)
        except ProtocolError as exc:
            # A refusal of the consumed Search Policy decision names the request
            # it answered, so the role can correct its response in place.
            if answered and not isinstance(exc, agents.PendingAgentDecision) and not getattr(exc, 'response_path', None):
                adapter, context = answered[-1]
                exc.role = 'search_policy'
                exc.request_path, exc.response_path = adapter.locate('search_policy', context)
            raise


def _plan_locked(paths, answered):
    snapshot = load_snapshot(paths)
    if any(t.get('status') not in TERMINAL_TICKET_STATES for t in snapshot['tickets'].values()):
        existing = read_json(paths.plans / f"round-{snapshot['active_plan']['round']:04d}.json")
        if existing:
            return existing
    ledger = paths.ledger()
    view = ledger.view("campaign", snapshot)
    if 'hypothesis_tree' in snapshot and not reviews.enabled(paths.root):
        reviews.initialize(paths.root)
    managed = reviews.enabled(paths.root)
    research_store = None
    research_state = None
    # Complete a committed round close, including its knowledge work when a
    # catalog is enabled, before a new plan replaces the closed tickets.
    if _resume_round_close(paths, snapshot, view) is not None:
        snapshot = load_snapshot(paths)
        view = ledger.view('campaign', snapshot)
    if managed:
        snapshot = _prepare_exploration_window(paths, snapshot, view)
        try:
            reviews.resolve_due(paths.root, snapshot, view)
        except agents.PendingAgentDecision:
            if catalog.settings(paths.root)['require_semantic_review']:
                raise
        catalog_store = catalog.CatalogStore(paths.root)
        round_pin = read_json(catalog_store.root / 'rounds' / f"round-{snapshot['round'] + 1:04d}.json")
        release = catalog_store.load(round_pin['version']) if round_pin else catalog_store.current()
        view['catalog'] = release
    snapshot = _prepare_exploration_window(paths, snapshot, view)
    # A plan saved but not committed is registered as saved: its policy
    # decision, admitted research cost and tickets are never recomputed.
    transaction = transactions.read(paths.root, 'plan', snapshot['round'] + 1)
    if transaction and transaction['base_sequence'] == snapshot['sequence']:
        if transaction.get('research_state'):
            research.ResearchStore(paths.root, transaction['research_state']['lineage_id']).save(transaction['research_state'])
        work_plan = transaction['plan']
        snapshot = campaign.register_plan(snapshot, work_plan)
        write_json(paths.plans / f"round-{work_plan['round']:04d}.json", work_plan)
        commit(paths, snapshot, 'round_planned', {'round': work_plan['round'], 'plan_hash': work_plan['plan_hash']})
        return work_plan
    previous = snapshot
    snapshot = _sync_resources_locked(paths, snapshot, execution.slurm_allocation())
    if snapshot is not previous:
        view = ledger.view('campaign', snapshot)
        if managed:
            view['catalog'] = release
    decision = None
    # Hidden confirmation plans its replication without any research agent.
    if snapshot["stage"] == "research_in_depth" and snapshot["campaign_status"] == "research_in_depth":
        direction = campaign.research_direction(snapshot)
        if managed:
            research_store = research.ResearchStore(paths.root, direction['selected_lineage'], catalog.settings(paths.root))
            research_state = research_store.load()
        epoch = snapshot.get("profile_epoch") or {}
        # A window with no committed position may still choose its oracle batch.
        reopen = bool(epoch.get("baselined")) and exploration.fresh(snapshot["lineages"][direction["selected_lineage"]])
        if not epoch or epoch.get("baselined"):
            context = contexts.compact_context('search_policy', agents.context_for(
                "search_policy",
                global_objective=campaign.global_objective(snapshot),
                selected_lineage=direction["selected_lineage"],
                current_anchor=snapshot["lineages"][direction["selected_lineage"]]["anchor"],
                exploration_window=campaign.research_anchor_context(snapshot, view, direction['selected_lineage']),
                evidence_view=view,
                active_round_injection=snapshot.get("active_injection"),
                execution_slot_count=snapshot["settings"]["execution_slot_count"],
                open_profile_epoch=not epoch or reopen,
                plan_obstacles=[{'ticket_id': t['ticket_id'], 'parent_node_id': t.get('parent_node_id'),
                                 'approach_id': t.get('approach_id'), 'objective': t.get('objective'),
                                 **t['plan_obstacle']}
                                for t in snapshot['tickets'].values() if t.get('plan_obstacle')],
                allowed_oracle_batches=snapshot["settings"][
                    "suggestion_batch_size_by_stage"
                ]["research_in_depth"]["agent_choice"],
            ), paths.root, snapshot,
                ticket={'catalog_version': release['version']} if managed else None, view=view)
            if 'hypothesis_tree' in snapshot:
                snapshot, context = _research_handoff(paths, snapshot, direction['selected_lineage'],
                                                       context, view, answered)
            if anonymity.enabled(paths.root):
                labels = anonymity.for_campaign(paths.root, snapshot)
                context = anonymity.present(context, paths.run, labels)
                _refuse_leaked_objectives(context, labels, 'the search policy request')
            adapter = paths.adapter()
            decision = agents.request("search_policy", context, adapter)
            answered.append((adapter, context))
            for index, position in enumerate(decision['portfolio'] if 'hypothesis_tree' not in snapshot else [], 1):
                knowledge_campaign.require_basis(paths.root, position,
                                                 label=f'portfolio position {index}')
            if managed:
                # In a tree campaign the tree classifies: a position's mechanisms are the
                # tree nodes it targets, and the ones its knowledge_basis names by default.
                tree_nodes = set() if 'hypothesis_tree' in snapshot else knowledge_campaign.live_nodes(paths.root)
                for position in decision['portfolio']:
                    references = position.get('mechanism_ids') or (
                        list((position.get('knowledge_basis') or {}).get('node_ids', [])) if tree_nodes else [])
                    position['mechanism_ids'] = catalog_maintenance.resolve_mechanisms(
                        release, references,
                        ambiguous='ambiguous mechanism alias in portfolio; select concrete catalog identities',
                        unknown='unknown mechanism reference in portfolio; use a catalog identity or a new m- identity',
                        known=tree_nodes)
                for index, position in enumerate(decision['portfolio'], 1):
                    if not exploration.contribution_probe(position) or not position.get('mechanism_ids'):
                        continue
                    answered_by = catalog.answered_contribution(release, position['parent_node_id'], position['mechanism_ids'])
                    if answered_by:
                        raise ProtocolError(
                            f'portfolio position {index} repeats a contribution question that applicable evidence '
                            f'on this Parent already answers ({", ".join(answered_by)}); an ablation needs a question '
                            'existing evidence does not answer, and a missing answer stays undetermined')
                research_state = research_store.update(decision.get('research_updates', {}),
                    release['entries'], release['version'], persist=False, findings=release.get('handoffs', {}),
                    labels=anonymity.for_campaign(paths.root, snapshot) if anonymity.enabled(paths.root) else None)
            if not decision['portfolio'] and epoch.get('baselined'):
                snapshot = campaign.end_exploration_window(snapshot, view, decision.get('window_end'), research_state)
                if research_store and research_state:
                    research_store.save(research_state)
                commit(paths, snapshot, 'exploration_window_ended', {'decision': decision.get('window_end')})
                return {'round': snapshot['round'], 'window_status': 'awaiting_selection',
                        'next_command': f'python3 src/protocol/graph_policy.py reselect-anchor --run-tag {paths.run_tag}'}
        if not epoch:
            # Opening the stage: the Agent picks the oracle feedback batch,
            # then the protocol re-baselines the Anchor under that profile.
            batch = decision.get("oracle_suggestion_batch_size")
            if batch is None:
                raise ProtocolError(
                    "opening Research in Depth requires the Agent Search Policy to choose "
                    "an oracle suggestion batch size"
                )
            snapshot = campaign.open_profile_epoch(
                snapshot, int(batch), rationale=decision["policy_summary"]
            )
            if research_store and research_state:
                # Opening the profile is a separate durable campaign event.
                # Keep the policy decision before it so an interrupted
                # baseline plan can recover goals and reserve its own cost.
                research_store.save(research_state)
            commit(paths, snapshot, "profile_epoch_opened", snapshot["profile_epoch"])
            decision = None
        elif (reopen and decision['portfolio'] and decision.get("oracle_suggestion_batch_size") is not None
              and int(decision["oracle_suggestion_batch_size"]) != int(epoch["suggestion_batch_size"])):
            # A fresh window changes the oracle feedback batch: a new profile
            # epoch, and the Anchor is re-baselined before any Child runs.
            snapshot = campaign.open_profile_epoch(
                snapshot, int(decision["oracle_suggestion_batch_size"]), rationale=decision["policy_summary"]
            )
            if research_store and research_state:
                research_store.save(research_state)
            commit(paths, snapshot, "profile_epoch_opened", snapshot["profile_epoch"])
            decision = None
    work_plan = campaign.plan(snapshot, view, decision)
    if 'hypothesis_tree' in snapshot:
        for ticket in work_plan['tickets']:
            lineage = snapshot['lineages'][ticket['lineage_id']]
            proposal = lineage.get('method_proposal') or {}
            redesign = lineage.get('discovery_redesign')
            if redesign and ticket['kind'] in {'draft', 'improve'}:
                ticket['follow_up_of'] = redesign['failed_node']
                ticket['source_node_ids'] = list(dict.fromkeys(
                    n for n in (ticket.get('parent_node_id'), redesign['failed_node']) if n))
                ticket['hypothesis_ids'] = redesign['hypothesis_ids']
            if (ticket['stage'] == 'discovery' and ticket['kind'] == 'improve'
                    and not snapshot.get('discovery_screen') and proposal.get('initial_hypothesis')):
                opening = proposal['initial_hypothesis']['id']
                ticket['hypothesis_ids'] = list(dict.fromkeys([opening, *ticket.get('hypothesis_ids', [])]))
            if ticket['kind'] in {'recovery', 'replication', 'baseline'} and ticket['stage'] != 'confirmation':
                ids = hypotheses.targets(snapshot, ticket)
                if ids:
                    ticket['hypothesis_ids'] = ids
                account = snapshot['hypothesis_tree']['current_accounts'].get(ticket['lineage_id'])
                if account:
                    ticket['method_account_revision'] = account
            if ticket['kind'] == 'recovery' and not ticket.get('recovery_intent'):
                ticket['recovery_origin'], ticket['recovery_intent'] = exploration.recovery_source(
                    ticket['parent_node_id'], view)
        work_plan['plan_hash'] = canonical_hash({k: v for k, v in work_plan.items()
                                                if k not in {'plan_hash', 'created_at'}})
    if 'hypothesis_tree' not in snapshot and catalog.settings(paths.root)['single_phase_implement']:
        for ticket in work_plan['tickets']:
            if ticket['stage'] == 'research_in_depth' and ticket['kind'] in {'improve', 'ablation'}:
                ticket['single_phase'] = True
    if 'hypothesis_tree' not in snapshot and knowledge_campaign.enabled(paths.root):
        work_plan['knowledge_seq'] = knowledge_campaign.pin_round(paths.root, work_plan['round'])
    if managed:
        version = reviews.pin_round(paths.root, work_plan['round'])
        work_plan['catalog_version'] = version
        for ticket in work_plan['tickets']:
            if ticket.get('catalog_version') not in (None, version):
                raise ProtocolError('portfolio catalog version differs from the frozen round version')
            ticket['catalog_version'] = version
            ticket.setdefault('goal_id', f"{ticket['stage']}:{ticket['lineage_id']}:{ticket.get('layer_id') or 'method'}")
            ticket.setdefault('approach_id', ticket.get('layer_id') or ticket['kind'])
            ticket.setdefault('question', ticket.get('objective') or 'Establish the bound method and its evidence.')
            ticket.setdefault('rationale', (decision or {}).get('policy_summary') or ticket['question'])
            ticket['mechanism_ids'] = _ticket_mechanisms(ticket, release, view)
            ticket.setdefault('source_node_ids', [ticket['parent_node_id']] if ticket.get('parent_node_id') else [])
            ticket.setdefault('conditions', ['frozen stage profile', 'declared Parent and active Layer'])
        if research_store and (decision is not None or any(t['kind'] == 'baseline' for t in work_plan['tickets'])):
            cost = len(snapshot['settings']['search_seeds']) * len(snapshot['settings']['task_ids']) * snapshot['settings']['oracle_budget_per_task']
            research_state = research_store.admit(work_plan['tickets'], oracle_per_ticket=cost, state=research_state, persist=False)
        work_plan['plan_hash'] = canonical_hash({k: v for k, v in work_plan.items() if k not in {'plan_hash', 'created_at'}})
    transactions.write(paths.root, 'plan', work_plan['round'],
                       {'base_sequence': snapshot['sequence'], 'plan': work_plan, 'research_state': research_state})
    if research_store and research_state:
        research_store.save(research_state)
    snapshot = campaign.register_plan(snapshot, work_plan)
    write_json(paths.plans / f"round-{work_plan['round']:04d}.json", work_plan)
    commit(
        paths,
        snapshot,
        "round_planned",
        {"round": work_plan["round"], "plan_hash": work_plan["plan_hash"]},
    )
    return work_plan


def _research_handoff(paths, snapshot, lineage, context, view, answered):
    tree = snapshot['hypothesis_tree']
    key = canonical_hash([lineage, snapshot['round'] + 1, context['current_anchor'],
                          context['exploration_window'], snapshot.get('profile_epoch')])
    if key not in tree['handoffs']:
        method_request = {**context, 'mode': 'method_research',
                          'source_method': snapshot['lineages'][lineage].get('method_proposal')}
        if context.get('plan_obstacles'):
            method_request['hypotheses'] = {**context['hypotheses'],
                'review_due': ' '.join(filter(None, [context['hypotheses'].get('review_due'),
                                                     'Review the returned scope obstacles.']))}
        if anonymity.enabled(paths.root):
            labels = anonymity.for_campaign(paths.root, snapshot)
            method_request = anonymity.present(method_request, paths.run, labels)
            _refuse_leaked_objectives(method_request, labels, 'method research')
        adapter = paths.adapter()
        decision = agents.request('search_policy', method_request, adapter)
        answered.append((adapter, method_request))
        snapshot = campaign.advance(snapshot)
        hypotheses.method_handoff(snapshot, lineage, key, decision, view['nodes'])
        snapshot['hypothesis_tree']['handoffs'][key].update(request_hash=canonical_hash(method_request),
                                                            response_hash=canonical_hash(decision),
                                                            review_reason=method_request['hypotheses'].get('review_due'))
        commit(paths, snapshot, 'method_research_bound', {'handoff': key, 'lineage_id': lineage})
    return snapshot, {**context, 'mode': 'experiment_planning',
                      'single_mechanism': snapshot.get('discovery_design') == 'idea_root',
                      'method_handoff': {'id': key, **snapshot['hypothesis_tree']['handoffs'][key]},
                      'hypotheses': hypotheses.context(paths.root, snapshot, {}, lineage, 'search_policy')}


def _ticket_mechanisms(ticket, release, view):
    """A Depth replication or recovery tests the mechanisms of the node it re-runs or repairs.

    Research admission needs them; a recovery reuses the original intent, so its
    registered mechanisms come first and the catalog assignment second.
    """
    if (ticket.get('mechanism_ids') or ticket['kind'] not in {'replication', 'recovery'}
            or ticket.get('stage') not in {'research_in_depth', 'finetune'}):
        return list(ticket.get('mechanism_ids') or [])
    target = ticket.get('node_id') or ticket.get('parent_node_id')
    intent = ((view.get('nodes') or {}).get(target) or {}).get('research_intent') or {}
    return list(intent.get('mechanism_ids') or (release['entries'].get(target) or {}).get('mechanism_ids', []))


def next_command(paths: Paths, slot: int) -> dict[str, Any]:
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        old = read_json(paths.slot_file(slot, 'ticket.json'), {})
        if (old.get('run_tag') not in (None, paths.run_tag) or
                (old and old.get('run_tag') is None and
                 old.get('stage_profile', {}).get('settings_hash') != snapshot['settings_hash'])):
            raise ProtocolError('slot still belongs to another run; reconcile its owner first')
        if paths.slot_file(slot, 'blueprint.json').exists():
            raise ProtocolError('slot has an interrupted Blueprint binding; repeat bind-blueprint first')
        if paths.slot_file(slot, 'cleanup.json').exists():
            raise ProtocolError('slot has an interrupted plan-obstacle binding; repeat bind-intent first')
        if paths.slot_file(slot, 'finalized.json').exists() or paths.worktree(slot).exists():
            raise ProtocolError('slot has unfinished cleanup; finalize its previous ticket first')
        snapshot, ticket = campaign.reserve_ticket(snapshot, slot)
        stage = "confirmation" if snapshot["campaign_status"] == "confirmation_pending" else ticket["stage"]
        profile = campaign.stage_profile(
            snapshot, stage, batch_size=snapshot["active_plan"]["suggestion_batch_size"]
        )
        pool = execution.SlotPool(paths.slots, snapshot["settings"]["assigned_gpu_ids"])
        pool.claim(slot, ticket["ticket_id"], ticket["seeds"][0] if ticket["seeds"] else -1)
        reservation = {
            "run_tag": paths.run_tag,
            "ticket": ticket,
            "stage_profile": profile,
            "gpu_id": pool.gpu_ids[slot],
            "profile_epoch": (snapshot.get("profile_epoch") or {}).get("epoch"),
        }
        write_json(paths.slot_file(slot, 'ticket.json'), reservation)
        paths.slot_file(slot, 'brief.json').unlink(missing_ok=True)
        commit(paths, snapshot, "ticket_reserved", {"ticket_id": ticket["ticket_id"], "slot": slot})
        return reservation


def _raw_agent_context(
    paths: Paths,
    snapshot: Mapping[str, Any],
    ticket: Mapping[str, Any],
    role: str,
    view: Mapping[str, Any],
    *,
    node_id: str | None = None,
) -> dict[str, Any]:
    """Build the context one research role is judged against.

    Briefs and validation share this role contract. Binding also rechecks the
    reservation and newer parallel intents against the current campaign state.
    """
    lineage_id = str(ticket["lineage_id"])
    settings = snapshot["settings"]
    if role in {"draft", "improve", "debug"}:
        # Only Finetune works under a Blueprint. Discovery improves freely and
        # Research in Depth plans its own experiments, so neither is given one.
        refining = str(ticket["stage"]) == "finetune"
        return agents.context_for(
            role,
            evidence_view=view,
            suggestion_batch_size=(snapshot.get("active_plan") or {}).get(
                "suggestion_batch_size"
            ),
            minimum_mean_effect=evidence.minimum_mean_effect(settings, str(ticket["stage"])),
            blueprint=campaign.finetune_blueprint(snapshot, view, lineage_id) if refining else None,
            active_layer=ticket.get("layer_id") if refining else None,
        )
    if role == "blueprint":
        current = campaign.finetune_blueprint(snapshot, view, lineage_id)
        return agents.context_for(
            "blueprint",
            lineage_id=lineage_id,
            blueprint_version=current["blueprint_version"] if current else None,
            blueprint_floor=int((snapshot.get("finetune") or {}).get("blueprint_floor", 0)),
            evidence_view=view,
        )
    if role == "analyze":
        return agents.context_for(
            "analyze",
            node_id=node_id,
            research_intent=ticket.get("research_intent") or view['nodes'].get(reused_node(ticket), {}).get('research_intent'),
            # How far the objective separated what this node generated, derived
            # by trusted code. A score delta over a set the objective did not
            # separate is not evidence about the mechanism that produced it.
            objective_response=molecules.objective_readings(
                molecular_digest(paths, ticket, settings)
            ),
        )
    if role == "idea":
        return agents.context_for(
            "idea",
            lineage_id=lineage_id,
            evidence_view=view,
            bound_methods=[
                item.get("method_proposal")
                for item in snapshot["lineages"].values()
                if item.get("method_proposal")
            ],
        )
    raise ProtocolError(f"role {role} is dispatched by plan or close-round, not per ticket")


def execution_started_command(paths, ticket_id):
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        ticket = require_ticket(snapshot, ticket_id)
        handoffs.active_ticket(paths, snapshot, ticket_id)
        if not ticket.get('execution_started'):
            snapshot = campaign.advance(snapshot)
            snapshot['tickets'][ticket_id]['execution_started'] = True
            commit(paths, snapshot, 'ticket_execution_started', {'ticket_id': ticket_id})
        return {'ticket_id': ticket_id, 'execution_started': True}


def _prepare_exploration_window(paths, snapshot, view):
    if (snapshot['campaign_status'] == 'research_in_depth'
            and (snapshot.get('active_plan') or {}).get('round', 0) > snapshot['round']):
        raise campaign.CampaignError('close-round before planning the next exploration batch')
    if (snapshot['campaign_status'] != 'research_in_depth' or
            not (snapshot.get('profile_epoch') or {}).get('baselined')):
        return snapshot
    if reviews.enabled(paths.root) and not view.get('catalog'):
        view = {**view, 'catalog': catalog.CatalogStore(paths.root).current()}
    updated = campaign.open_exploration_window(snapshot, view)
    if updated != snapshot:
        updated = campaign.advance(updated)
        commit(paths, updated, 'exploration_window_updated', {
            'window_id': updated['lineages'][updated['research_direction']['selected_lineage']]['exploration_window']['window_id']})
    window = updated['lineages'][updated['research_direction']['selected_lineage']]['exploration_window']
    if window['status'] != 'open':
        raise campaign.CampaignError('exploration window ended; run reselect-anchor before plan')
    return updated


def _refuse_leaked_objectives(value, labels, what: str) -> None:
    """A design role never receives a real Objective name.

    Anonymity is best effort by design - the module says so, and the role
    contracts carry the rest - but a name the benchmark declared surviving into
    the request is a defect in this code, not a judgement call. Refusing here
    turns it into a stopped round instead of a silently task-aware optimizer.
    """
    leaked = anonymity.audit(value, labels)
    if leaked:
        raise ProtocolError(f'{what} still names {leaked}; a design role reads labelled Objectives only')


def agent_context(paths, snapshot, ticket, role, view, *, node_id=None):
    raw = _raw_agent_context(paths, snapshot, ticket, role, view, node_id=node_id)
    result = contexts.compact_context(role, raw, paths.root, snapshot, ticket, view)
    result['comparison_parent_id'] = reused_node(ticket) or ticket.get('parent_node_id')
    result['stage'] = ticket['stage']
    result['require_literature_review'] = bool(ticket.get('require_literature_review'))
    depth_improve = role == 'improve' and ticket['kind'] == 'improve' and ticket['stage'] == 'research_in_depth'
    result['depth_improvement'] = depth_improve
    result['allow_method_replacement'] = depth_improve and snapshot.get('discovery_design') != 'idea_root'
    for key in ('literature_basis', 'knowledge_basis', 'search_policy_review', 'continuation',
                'recovery_intent', 'recovery_repair'):
        if ticket.get(key):
            result[key] = ticket[key]
    if depth_improve:
        result.update(_parent_changes(paths, ticket, view))
        result['require_literature_review'] = literature.review_required({}, result)
        result['inherited_literature'] = literature.inherited_review(ticket.get('parent_node_id'), result)
    result['require_layered_evidence'] = bool(ticket.get('catalog_version') and ticket['kind'] in INTENT_ROLE and role == 'analyze')
    if role == 'analyze':
        result['execution_logs'] = _execution_logs(paths, ticket)
        result['implementation_record'] = _implementation_view(paths, ticket)
    if role == 'analyze':
        if ticket.get('objective') == campaign.DRAFT_ROOT_OBJECTIVE and ticket.get('slot') is not None:
            result['paper_baseline'] = paper_baseline.evidence(handoffs.staging(paths, ticket))
        parent_id = result['comparison_parent_id']
        parent_replicas = paths.ledger().replicas(parent_id, snapshot['settings']['search_seeds'])
        parent_lock = paths.run / 'nodes' / str(parent_id) / 'requirements.lock'
        if parent_lock.is_file():
            for replica in parent_replicas.values():
                replica['environment_lock_hash'] = file_sha256(parent_lock)
        replicas = {}
        slot = ticket.get('slot')
        if slot is not None:
            reservation = read_json(paths.slot_file(int(slot), 'ticket.json'), {})
            staging = paths.worktree(int(slot)) / 'runs/staging'
            result['citation_trajectory_paths'] = handoffs.trajectories(
                handoffs.active_seed_dirs(paths, ticket, snapshot['settings']['search_seeds']))
            for seed in ticket['seeds']:
                if seed in snapshot['settings']['search_seeds']:
                    replica = execution.replica_from_artifacts(staging / f'seed-{seed}', seed=seed,
                        slot=slot, gpu_id=reservation['gpu_id'], profile=reservation['stage_profile'],
                        run_tag=paths.run_tag, ticket_id=ticket['ticket_id'])
                    if replica:
                        replicas[str(seed)] = replica
                        if (staging / 'requirements.lock').is_file():
                            replica['environment_lock_hash'] = file_sha256(staging / 'requirements.lock')
        result['comparison'] = catalog.comparison({'parent_id': parent_id}, replicas, parent_replicas,
            snapshot['settings']['search_seeds'], evidence.minimum_mean_effect(snapshot['settings'], ticket['stage']))
        if reused_node(ticket):
            if ticket['kind'] == 'replication' and ticket['stage'] == 'discovery':
                archive = paths.run / 'nodes' / parent_id
                if (archive / 'paper-baseline/plan.json').is_file():
                    result['paper_baseline'] = paper_baseline.evidence(archive)
            result['comparison']['baseline_type'] = 'same_code_profile_baseline' if ticket['kind'] == 'baseline' else 'same_node_replication'
            code_parent = view['nodes'].get(parent_id, {}).get('parent_id')
            if code_parent and ticket['kind'] == 'replication':
                original_replicas = paths.ledger().replicas(code_parent, snapshot['settings']['search_seeds'])
                lock = paths.run / 'nodes' / code_parent / 'requirements.lock'
                if lock.is_file():
                    for replica in original_replicas.values():
                        replica['environment_lock_hash'] = file_sha256(lock)
                result['code_parent_comparison'] = catalog.comparison({'parent_id': code_parent},
                    {**parent_replicas, **replicas}, original_replicas, snapshot['settings']['search_seeds'],
                    evidence.minimum_mean_effect(snapshot['settings'], ticket['stage']))
        result['evidence_layers'] = list(catalog.LAYERS)
    return result


def _implementation_view(paths, ticket):
    """The ticket's verified implementation record, or an explicit legacy gap."""
    staging = handoffs.staging(paths, ticket)
    envelope = read_json(staging / 'implementation.json') if staging else None
    if envelope and envelope.get('ticket_id') == ticket['ticket_id']:
        return {**envelope, 'path': str(staging / 'implementation.json')}
    return {'status': 'missing', 'note': 'No structured implementation record exists (a legacy one-line '
            'acknowledgement or none). Its absence is not evidence of failure; read the source.'}


def _verify_implementation(paths, ticket, record):
    """Check an implementation claim against the actual Candidate and its code Parent."""
    worktree = paths.worktree(int(ticket['slot']))
    parent = paths.run / 'nodes' / str(ticket.get('parent_node_id') or '')
    files = bundle_changes.bundle_files(worktree)
    if not files:
        raise ProtocolError('the slot holds no Candidate bundle to verify')
    changed = bundle_changes.file_changes(worktree, parent if ticket.get('parent_node_id') and parent.is_dir() else None)
    touched = set(changed['added']) | set(changed['modified'])

    def located(path, locator):
        return path in files and locator in (worktree / path).read_text(encoding='utf-8', errors='replace')
    mismatches = [f"{change['path']} is not changed relative to the code Parent" for change in record['changes']
                  if change['path'] not in touched | set(changed['removed'])]
    mismatches += [f"{change['path']} does not contain {change['locator']!r}" for change in record['changes']
                   if change.get('locator') and change['path'] in touched and not located(change['path'], change['locator'])]
    mismatches += [f"observable {source['observable']} is not at {source['path']} {source['locator']!r}"
                   for source in record['observable_sources'] if not located(source['path'], source['locator'])]
    if record['status'] == 'implemented':
        registered = {item['name'] for item in ticket['research_intent']['activation_observables']}
        unsourced = sorted(registered - {source['observable'] for source in record['observable_sources']})
        if unsourced:
            mismatches.append(f'registered observables without a source location: {unsourced}')
        if not record['changes'] or not (touched or changed['removed']):
            mismatches.append('an implemented record must name the actual changes to the code Parent')
    smoke = handoffs.staging(paths, ticket) / 'smoke' / 'smoke.log'
    if record.get('smoke_log') and (Path(record['smoke_log']) != smoke or not smoke.is_file()):
        mismatches.append("smoke_log is not this ticket's existing smoke log")
    if mismatches:
        raise ProtocolError('implementation record disagrees with the Candidate: ' + '; '.join(mismatches))
    return {'bundle_digest': canonical_hash(files), 'changed_files': changed,
            'smoke_log_present': smoke.is_file(), 'verified_at': utc_now()}


def check_implementation_ready(paths, ticket, *, required=False):
    """Purpose: Verify that evaluation will run the implementation bound to this design.

    Input: Campaign paths, the current ticket and whether a structured record is required.
    Output: The verified summary, or None for a historical unrecorded implementation.
    """
    summary = ticket.get('implementation_record')
    if not summary:
        if required:
            raise ProtocolError('bind the implementation record before evaluating this design')
        return None
    if summary['status'] != 'implemented':
        raise ProtocolError(f"the implementation record reports {summary['status']}; resolve it before evaluation")
    return _bound_implementation(ticket, handoffs.staging(paths, ticket), paths.worktree(int(ticket['slot'])))


def _execution_logs(paths, ticket):
    """The ticket's own run logs and receipts, which a technical-failure finding must cite."""
    staging = handoffs.staging(paths, ticket)
    if staging is None:
        return []
    return sorted(str(path) for pattern in ('seed-*/run.log', 'seed-*/execution.json', 'smoke/*.log')
                  for path in staging.glob(pattern))


def _parent_changes(paths, ticket, view):
    """Model and dependency changes of the slot's Candidate against its actual code Parent.

    Lineage history only reports which other nodes already carry an introduced
    model and whether its weights are cached; neither makes it pre-existing here.
    """
    slot = ticket.get('slot')
    if slot is None:
        return {}
    candidate = paths.worktree(int(slot))
    parent = paths.run / 'nodes' / str(ticket.get('parent_node_id') or '')
    changes = bundle_changes.parent_changes(candidate, parent if ticket.get('parent_node_id') and parent.is_dir() else None)
    new_assets, new_dependencies = bundle_changes.introduced(changes)
    introduced = changes['assets']['added'] + changes['assets']['replaced']
    return {'parent_changes': changes, 'new_assets': new_assets, 'new_dependencies': new_dependencies,
            'lineage_asset_uses': bundle_changes.lineage_uses(paths.run, view, ticket['lineage_id'], changes,
                                                              exclude={ticket.get('parent_node_id')}),
            'cached_assets': sorted(entry['name'] for entry in introduced if entry.get('sha256')
                                    and (paths.repo / '.candidate-assets/objects' / entry['sha256']).is_dir())}


def check_candidate_changes(paths, snapshot, ticket, intent, view=None):
    """One rule at intent binding and before formal evaluation.

    In Research in Depth an improve Candidate that introduces a model or a
    dependency relative to its code Parent needs a valid literature review, and
    its bound intent must register what it introduces. Apply cannot add a model
    that planning never registered; removal alone triggers nothing.
    """
    if ticket['stage'] != 'research_in_depth' or ticket['kind'] != 'improve':
        return None
    view = view or paths.ledger().view('campaign', snapshot)
    changes = _parent_changes(paths, ticket, view)
    if not changes or not (changes['new_assets'] or changes['new_dependencies']):
        return changes
    review = (intent or {}).get('literature_review')
    if not review:
        raise ProtocolError('new Candidate assets/dependencies require a literature_review before evaluation')
    literature.check_review(review, {'search_policy_review': ticket.get('search_policy_review'),
                                     'evidence_view': view}, set(view['nodes']))
    missing = bundle_changes.unregistered(changes['parent_changes'], intent)
    if missing:
        raise ProtocolError(f'Candidate introduces {missing} that the bound intent does not register in '
                            'new_assets/new_dependencies; return to planning and bind a revised intent '
                            'before formal evaluation')
    return changes


def checkpoint_sources(paths, snapshot, node_id):
    """A node's public search preparations, in the configured search-seed order.

    Hidden confirmation runs are never a source. The first inheritable entry is
    the default fixed choice; no task, result or hidden seed changes it.
    """
    hidden = snapshot['settings']['confirmation_seeds']
    found = {}
    for directory in handoffs.accepted_seed_dirs(paths, node_id, hidden):
        audit = (read_json(directory / 'candidate_execution.json') or {}).get('prepared_artifact') or {}
        seed = int(directory.name.split('-', 1)[1])
        if audit.get('artifact_id') and seed not in found:
            found[seed] = {'seed': seed, 'artifact_id': audit['artifact_id'], 'content_sha256': audit['content_sha256'],
                           'inheritable': bool((audit.get('preparation') or {}).get('inheritable'))}
    return [found[seed] for seed in snapshot['settings']['search_seeds'] if seed in found]


def _code_ancestry(view, node_id):
    """A node and its code ancestors, nearest first, stopping at a cycle."""
    chain = []
    while node_id and node_id not in chain:
        chain.append(node_id)
        node_id = (view['nodes'].get(node_id) or {}).get('parent_id')
    return chain


def check_preparation_inputs(paths, snapshot, ticket):
    """Before sealing: the declared upstream checkpoints are legal for this ticket and usable.

    A source is the actual code Parent or one of its code ancestors, and the
    artifact one of that node's public search preparations. The bound intent
    registers each input and whether it loads fully or partially. Then the
    shared resolver checks the artifact and its whole upstream chain.
    """
    from src.evaluator import candidate_bundle
    from src.evaluator import prepared_artifact
    slot = ticket.get('slot')
    if slot is None:
        return []
    try:
        declaration = candidate_bundle.read_preparation_inputs(paths.worktree(int(slot)) / 'optimize.py')
    except candidate_bundle.CandidateBundleError as exc:
        raise ProtocolError(str(exc)) from exc
    inputs = (declaration or {}).get('inputs') or []
    if not inputs:
        return []
    view = paths.ledger().view('campaign', snapshot)
    reused = reused_node(ticket)
    intent = ticket.get('research_intent') or (view['nodes'].get(reused) or {}).get('research_intent') or {}
    parent = (view['nodes'].get(reused) or {}).get('parent_id') if reused else ticket.get('parent_node_id')
    registered = {item['name']: item['load'] for item in intent.get('preparation_inputs') or []}
    declared = {item['name']: (item.get('load') or {'mode': 'full'})['mode'] for item in inputs}
    if registered != declared:
        raise ProtocolError(f'preparation inputs {declared} differ from the bound intent registration {registered}; '
                            'register each input and its full or partial load in the intent')
    ancestry = _code_ancestry(view, parent)
    for item in inputs:
        if item['source_node_id'] not in ancestry:
            raise ProtocolError(f"preparation input {item['name']}: {item['source_node_id']} is not the code Parent "
                                'or one of its code ancestors')
        public = {source['artifact_id'] for source in checkpoint_sources(paths, snapshot, item['source_node_id'])}
        if item['artifact_id'] not in public:
            raise ProtocolError(f"preparation input {item['name']}: not a public search preparation of "
                                f"{item['source_node_id']}")
    try:
        return prepared_artifact.resolve_inputs(declaration, paths.repo / '.candidate-cache')
    except prepared_artifact.PreparedArtifactError as exc:
        raise ProtocolError(str(exc)) from exc


def molecular_digest(
    paths: Paths, ticket: Mapping[str, Any], settings: Mapping[str, Any]
) -> dict[str, Any]:
    """The molecules this ticket's node proposed, read from its own staging output.

    Confirmation Seeds are withheld from the whole search, so a seed the campaign
    hides never reaches the digest either.
    """
    slot = ticket.get("slot")
    if slot is None:
        return {"tasks": [], "tasks_without_trajectories": list(settings["task_ids"])}
    seed_dirs = handoffs.active_seed_dirs(paths, ticket, settings['search_seeds'])
    return molecules.node_digest(seed_dirs, tasks=list(settings["task_ids"]))


def _raw_agent_focus(
    paths: Paths,
    snapshot: Mapping[str, Any],
    ticket: Mapping[str, Any],
    role: str,
    view: Mapping[str, Any],
) -> dict[str, Any]:
    """Resolve the concrete artifacts a subagent should open.

    The context carries the evidence; this carries the paths, so the agent never
    has to guess where a parent's replicas or the campaign's clusters live.
    """
    lineage_id = str(ticket["lineage_id"])
    lineage = snapshot["lineages"].get(lineage_id, {})
    slot = ticket.get("slot")
    worktree = paths.worktree(slot) if slot is not None else None
    parent_id = reused_node(ticket) or ticket.get("parent_node_id")
    anchor_id = lineage.get("anchor")
    # The Blueprint this Finetune wrote; an older one of the lineage is history.
    blueprint = campaign.finetune_blueprint(snapshot, view, lineage_id) or {}
    active_layer = next(
        (
            layer
            for layer in blueprint.get("workflow_layers", [])
            if layer["layer_id"] == ticket.get("layer_id")
        ),
        None,
    )
    return {
        "lineage_id": lineage_id,
        "method_proposal": lineage.get("method_proposal"),
        "parent": view["nodes"].get(str(parent_id or "")),
        "anchor": view["nodes"].get(str(anchor_id or "")),
        "siblings": sorted(view["by_lineage"].get(lineage_id, [])),
        "active_layer": active_layer,
        "layer_status": lineage.get("layer_status"),
        "research_direction": campaign.research_direction(snapshot),
        "global_objective": campaign.global_objective(snapshot),
        "active_round_injection": snapshot.get("active_injection"),
        "artifacts": {
            "worktree": str(worktree) if worktree else None,
            "candidate_source": str(worktree / "optimize.py") if worktree else None,
            "candidate_directory": str(worktree) if worktree else None,
            "candidate_assets": str(worktree / "assets.json") if worktree else None,
            "candidate_dependencies": str(worktree / "requirements.in") if worktree else None,
            "parent_source": _node_file(paths, parent_id, "optimize.py"),
            "parent_node_dir": _node_dir(paths, parent_id),
            "parent_evaluations": _seed_artifacts(
                paths, parent_id, snapshot["settings"]["confirmation_seeds"]
            ),
            "this_node_evaluations": [str(p) for p in handoffs.active_seed_dirs(paths, ticket, snapshot['settings']['search_seeds'])],
            # The proposed molecules behind the scalar score, one file per task.
            "this_node_trajectories": handoffs.trajectories(handoffs.active_seed_dirs(paths, ticket, snapshot['settings']['search_seeds'])),
            "parent_trajectories": _trajectory_files(
                paths, parent_id, snapshot["settings"]["confirmation_seeds"]
            ),
            "curate_observations": str(paths.root / "curate" / "observations"),
            "mechanism_clusters": str(paths.root / "curate" / "clusters"),
            "blueprint": (
                str(
                    paths.ledger().blueprint_path(
                        lineage_id, int(blueprint["blueprint_version"])
                    )
                )
                if blueprint and snapshot["stage"] == "finetune"
                else None
            ),
            "blueprint_versions": str(paths.root / "blueprints"),
            # Inheritable unlabeled preparations of the code Parent and its
            # ancestors, default seed first; declare one with
            # src/candidate/preparation_inputs.py.
            "preparation_sources": [
                {"node_id": node_id, "sources": sources} for node_id in _code_ancestry(view, ticket.get("parent_node_id"))
                if (sources := [source for source in checkpoint_sources(paths, snapshot, node_id) if source["inheritable"]])
            ] if role in set(INTENT_ROLE.values()) else [],
            "benchmark_contract": str(paths.repo / "src" / "tool" / "contract.md"),
        },
    }


def agent_focus(paths, snapshot, ticket, role, view):
    focus = _raw_agent_focus(paths, snapshot, ticket, role, view)
    parent = reused_node(ticket) or ticket.get('parent_node_id')
    node_id = ticket.get('node_id')
    focus['lineage_history_ids'] = focus.pop('siblings')
    focus['siblings'] = sorted(nid for nid in focus['lineage_history_ids']
                               if view['nodes'][nid].get('parent_id') == parent
                               and nid not in {parent, node_id}) if parent else []
    # After publication prefer immutable node artifacts over recycled slot paths.
    if ticket.get('status') in TERMINAL_TICKET_STATES and node_id and (paths.run / 'nodes' / node_id).is_dir():
        focus['artifacts'].update(_candidate_artifacts(paths, node_id))
        focus['artifacts']['this_node_evaluations'] = [e['directory'] for e in _seed_artifacts(paths, node_id, snapshot['settings']['confirmation_seeds'])]
        focus['artifacts']['this_node_trajectories'] = _trajectory_files(paths, node_id, snapshot['settings']['confirmation_seeds'])
    focus['artifact_resolution'] = 'Active ticket evidence comes from its staging seeds; historical evidence uses accepted archived attempts.'
    if ticket['kind'] == 'blueprint':
        focus['artifacts']['worktree'] = None
        focus['artifacts'].update(_candidate_artifacts(paths, parent))
    return focus


def _candidate_artifacts(paths: Paths, node_id: Any) -> dict[str, str | None]:
    """The archived Candidate bundle of one published node."""
    return {'candidate_source': _node_file(paths, node_id, 'optimize.py'),
            'candidate_directory': _node_dir(paths, node_id),
            'candidate_assets': _node_file(paths, node_id, 'assets.json'),
            'candidate_dependencies': _node_file(paths, node_id, 'requirements.in')}


def _node_file(paths: Paths, node_id: Any, name: str) -> str | None:
    if not node_id:
        return None
    path = paths.run / "nodes" / str(node_id) / name
    return str(path) if path.is_file() else None


def _node_dir(paths: Paths, node_id: Any) -> str | None:
    if not node_id:
        return None
    directory = paths.run / "nodes" / str(node_id)
    return str(directory) if directory.is_dir() else None


def _trajectory_files(paths: Paths, node_id: Any, hidden: Sequence[int] = ()) -> list[str]:
    """One published node's per-task trajectories, never a Confirmation Seed."""
    if not node_id:
        return []
    return handoffs.trajectories(handoffs.accepted_seed_dirs(paths, node_id, hidden))


def _seed_artifacts(paths: Paths, node_id: Any, hidden: Sequence[int] = ()) -> list[dict[str, str]]:
    """Resolve a node's per-seed output, never revealing a Confirmation Seed."""
    if not node_id:
        return []
    seeds = []
    for seed_dir in handoffs.accepted_seed_dirs(paths, node_id, hidden):
        label = seed_dir.name.split("-", 1)[1]
        entry = {"seed": label, "directory": str(seed_dir)}
        for name in ("summary.json", "run.log"):
            if (seed_dir / name).is_file():
                entry[name.split(".")[0]] = str(seed_dir / name)
        seeds.append(entry)
    return seeds


def brief_command(paths: Paths, slot: int, role: str | None = None) -> dict[str, Any]:
    """Write the brief one per-ticket subagent reads before it decides.

    ``plan`` and ``close-round`` write their own briefs for the campaign-wide
    roles. This covers the roles bound to one Research Ticket.
    """
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        reservation = handoffs.reservation(paths, snapshot, slot)
        return _write_brief(paths, snapshot, reservation, role)


def _slot_node_id(paths, reservation):
    """The Algorithm Node a slot's current Candidate is evaluated as."""
    from src.evaluator import candidate_bundle
    slot = int(reservation['ticket']['slot'])
    source = paths.worktree(slot) / "optimize.py"
    lock = source.parent / "runs" / "staging" / "requirements.lock"
    if not source.is_file():
        raise ProtocolError(f"slot {slot} has no optimize.py to analyze")
    return evidence.node_id_for(
        candidate_bundle.code_hash(source, lock.read_bytes() if lock.is_file() else b""),
        reservation.get("profile_epoch"),
    )


def _write_brief(paths, snapshot, reservation, role=None):
    ticket = reservation["ticket"]
    resolved = role or handoffs.ticket_role(ticket)
    if resolved is None:
        raise ProtocolError(
            f"a {ticket['kind']} ticket re-runs an existing Algorithm Node and needs no subagent"
        )
    view = paths.ledger().view("campaign", snapshot)
    node_id = _slot_node_id(paths, reservation) if resolved == "analyze" else None
    context = agent_context(paths, snapshot, ticket, resolved, view, node_id=node_id)
    phase = handoffs.request_phase(ticket, resolved)
    brief = {
        "role": resolved,
        "payload_kind": {'apply': 'implementation_record', 'implement': 'implement_response'}.get(
            phase, agents.ROLE_PAYLOADS[resolved]),
        "ticket": {k: v for k, v in ticket.items() if k != 'research_intent'},
        "stage_profile": reservation["stage_profile"],
        # The one compaction of this request's focus.
        "focus": contexts.compact_focus(agent_focus(paths, snapshot, ticket, resolved, view), context),
        "context": contexts.apply_context(context) if phase == 'apply' else context,
        "response_path": str(handoffs.response_path(paths.root, ticket['ticket_id'], resolved, phase)),
        "requested_at": utc_now(),
    }
    if 'hypothesis_tree' in snapshot and phase == 'plan':
        if resolved == 'debug' and ticket.get('recovery_intent'):
            brief['payload_kind'] = 'recovery_repair'
        if resolved == 'debug' or (resolved == 'improve' and ticket['stage'] == 'research_in_depth'):
            brief['alternative_payload_kinds'] = ['plan_obstacle']
    if resolved in anonymity.DESIGN_ROLES and anonymity.enabled(paths.root):
        labels = anonymity.for_campaign(paths.root, snapshot)
        for key in ('ticket', 'focus', 'context'):
            brief[key] = anonymity.present(brief[key], paths.run, labels)
        _refuse_leaked_objectives({k: brief[k] for k in ('ticket', 'focus', 'context')},
                                  labels, f"the {resolved} brief for {ticket['ticket_id']}")
    brief['phase'] = phase
    brief['run_tag'] = paths.run_tag
    brief['intent_hash'] = canonical_hash(ticket['research_intent']) if ticket.get('research_intent') else None
    request_path = handoffs.request_path(paths.root, ticket['ticket_id'], resolved, phase, brief)
    brief['request_path'] = str(request_path)
    path = paths.slot_file(int(ticket['slot']), 'brief.json')
    write_json(path, brief)
    if not request_path.exists():
        write_json(request_path, brief)
    write_json(paths.root / "requests" / f"{ticket['ticket_id']}-{resolved}.json", brief)
    return {
        "role": resolved,
        "ticket_id": ticket["ticket_id"],
        "brief": str(request_path),
        "task_spec": task_inputs.task_spec(paths.root, request_path, brief),
        "slot_brief": str(path),
        "phase": phase,
        "intent_hash": brief['intent_hash'],
        "response_path": brief["response_path"],
    }


# --------------------------------------------------------------------------
# Agent handoffs
# --------------------------------------------------------------------------


class Handoff:
    """How one agent response becomes campaign state for one Research Ticket.

    ``bind_handoff`` owns what every handoff shares: the frozen response, its
    journal, idempotent retry and the next request. A subclass owns only its
    semantics: which response is legal now, what the snapshot records, and
    what follow-up work the binding owes after the commit.
    """

    #: The bound payload kind, the journal key of its normalized payload, and
    #: the ``policy/<journal>/<ticket_id>.json`` directory.
    name = payload_key = journal = ''

    def accept(self, paths, snapshot, ticket, response, current, resume):
        """Validate ``response`` against current state; return journal fields.

        ``current`` is the ticket's present journal record, whichever response
        produced it; ``resume`` is that record only when it came from this same
        response and was interrupted before its commit.
        """
        raise NotImplementedError

    def committed(self, snapshot, ticket, record):
        """Whether the snapshot already carries this binding."""
        raise NotImplementedError

    def commit(self, paths, snapshot, ticket_id, record):
        """Record the binding in the snapshot, commit it, and return it."""
        raise NotImplementedError

    def follow_up(self, paths, snapshot, ticket_id, record):
        """Do the idempotent work owed after commit; return the next request."""
        return None

    def owes(self, paths, snapshot, ticket_id, record=None):
        """Whether a binding with a journaled outcome still owes follow-up work."""
        return False

    def outcome(self, record, next_request):
        return {**record['result'], 'next_request': next_request}


def bind_handoff(paths: Paths, name: str, ticket_id: str, input_path: Path) -> dict[str, Any]:
    """Bind one frozen agent response to its ticket, exactly once.

    Repeating the call with the same response replays the journaled outcome or
    finishes what an interruption left, first the commit and then the follow-up
    work. Neither step runs twice, so a retry never re-binds, re-counts, or
    overwrites a binding the campaign already holds.
    """
    handoff = HANDOFFS[name]
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        ticket = require_ticket(snapshot, ticket_id)
        response, fingerprint = handoffs.read_response(input_path)
        journal = handoffs.BindingJournal(paths.root / handoff.journal, ticket_id, handoff.payload_key)
        record = journal.replay(fingerprint)
        replayed = record is not None and handoff.committed(snapshot, ticket, record)
        if replayed and record.get('outcome') and not handoff.owes(paths, snapshot, ticket_id, record):
            return {**record['outcome'], 'already_bound': True}
        if not replayed:
            record = journal.accept(fingerprint, response, handoff.accept(
                paths, snapshot, ticket, response, journal.record, record))
            replayed = handoff.committed(snapshot, ticket, record)
            if not replayed:
                snapshot = handoff.commit(paths, snapshot, ticket_id, record)
        outcome = handoff.outcome(record, handoff.follow_up(paths, snapshot, ticket_id, record))
        outcome['binding'] = {'handoff': name, 'ticket_id': ticket_id, 'state': handoffs.COMPLETE,
                              'revision': record.get('revision', 1), 'input_hash': record['input_hash'],
                              'journal': str(journal.path)}
        journal.complete(outcome)
        return {**outcome, 'already_bound': replayed}


def pending_bindings(paths: Paths, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Accepted responses of current tickets whose commit or follow-up is unfinished.

    Repeating the original bind command with the same response finishes them.
    """
    unfinished = []
    for name, handoff in HANDOFFS.items():
        for path in sorted((paths.root / handoff.journal).glob('*.json')):
            ticket = snapshot['tickets'].get(path.stem)
            if not ticket:
                continue
            record = handoffs.BindingJournal(path.parent, path.stem, handoff.payload_key).record
            if not handoff.committed(snapshot, ticket, record):
                state = handoffs.ACCEPTED
            elif not record.get('outcome') or handoff.owes(paths, snapshot, path.stem, record):
                state = handoffs.COMMITTED
            else:
                continue
            unfinished.append({'handoff': name, 'ticket_id': path.stem, 'state': state, 'journal': str(path)})
    return unfinished


def pending_transactions(paths: Paths, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Saved plan, round-close and node-finalization work this run has not finished.

    Repeating the normal command finishes each one: ``plan``, ``close-round``
    or ``slot_finalize.sh``. ``accepted`` work is saved but not committed;
    ``committed`` work still owes its follow-up.
    """
    unfinished = []
    upcoming = int(snapshot['round']) + 1
    plan = transactions.read(paths.root, 'plan', upcoming)
    if plan and plan['base_sequence'] == snapshot['sequence']:
        unfinished.append({'kind': 'plan', 'round': upcoming, 'state': handoffs.ACCEPTED,
                           'path': str(transactions.locate(paths.root, 'plan', upcoming))})
    current = (snapshot.get('active_plan') or {}).get('round')
    close = transactions.read(paths.root, 'close', current) if current is not None else None
    if close and not close.get('result'):
        state = handoffs.ACCEPTED if snapshot['sequence'] < close['snapshot']['sequence'] else handoffs.COMMITTED
        unfinished.append({'kind': 'round_close', 'round': current, 'state': state,
                           'path': str(transactions.locate(paths.root, 'close', current))})
    for marker in sorted(paths.slots.glob('slot-*.finalized.json')):
        record = read_json(marker) or {}
        if record.get('run_tag') == paths.run_tag:
            ticket = snapshot['tickets'].get(record.get('ticket_id'), {})
            recorded = ticket.get('status') in TERMINAL_TICKET_STATES and ticket.get('node_id') == record.get('node_id')
            unfinished.append({'kind': 'finalization', 'slot': record.get('slot'), 'ticket_id': record.get('ticket_id'),
                               'phase': record.get('phase'),
                               'state': handoffs.COMMITTED if recorded else handoffs.ACCEPTED, 'path': str(marker)})
    return unfinished


def _next_request(paths, snapshot, ticket_id, role):
    """Write the fresh request of the next phase while its ticket holds a slot."""
    ticket = snapshot['tickets'][ticket_id]
    if ticket.get('status') in TERMINAL_TICKET_STATES or ticket.get('slot') is None:
        return None
    return _write_brief(paths, snapshot, handoffs.reservation(paths, snapshot, int(ticket['slot'])), role)


def _sync_reservation(paths, snapshot, ticket_id):
    """Mirror a committed ticket into the slot reservation it still owns."""
    ticket = snapshot['tickets'][ticket_id]
    if ticket.get('slot') is None:
        return
    path = paths.slot_file(int(ticket['slot']), 'ticket.json')
    reservation = read_json(path)
    if (isinstance(reservation, dict) and reservation.get('run_tag', paths.run_tag) == paths.run_tag
            and (reservation.get('ticket') or {}).get('ticket_id') == ticket_id):
        reservation['ticket'] = ticket
        write_json(path, reservation)


class MethodProposalHandoff(Handoff):
    """idea → the lineage's method proposal; the next request is the draft plan."""

    name, payload_key, journal = 'method_proposal', 'method_proposal', 'idea_bindings'

    def accept(self, paths, snapshot, ticket, response, current, resume):
        handoffs.active_ticket(paths, snapshot, ticket['ticket_id'])
        if ticket['kind'] != 'draft':
            raise ProtocolError('only a draft ticket can bind a method proposal')
        proposal = agents.validate('idea', response, agent_context(
            paths, snapshot, ticket, 'idea', paths.ledger().view('campaign', snapshot)))
        lineage = snapshot['lineages'][str(ticket['lineage_id'])]
        if 'hypothesis_tree' in snapshot:
            if snapshot.get('discovery_design') == 'idea_root' and proposal['references'][0]['kind'] != 'paper':
                raise ProtocolError('Idea must identify the base paper as its first reference')
            trial = copy.deepcopy(snapshot)
            hypotheses.register_idea(trial, trial['tickets'][ticket['ticket_id']], proposal,
                                     paths.ledger().view('campaign', snapshot)['nodes'])
        bound = lineage.get('method_proposal')
        if bound and canonical_hash(bound) != canonical_hash(proposal):
            raise ProtocolError(f"lineage {lineage['lineage_id']} already has a method proposal")
        return {'method_proposal': proposal,
                'result': {'lineage_id': lineage['lineage_id'], 'method_name': proposal['method_name']}}

    def committed(self, snapshot, ticket, record):
        bound = snapshot['lineages'][str(ticket['lineage_id'])].get('method_proposal')
        return canonical_hash(bound) == canonical_hash(record['method_proposal'])

    def commit(self, paths, snapshot, ticket_id, record):
        snapshot = campaign.advance(snapshot)
        lineage = snapshot['lineages'][str(snapshot['tickets'][ticket_id]['lineage_id'])]
        lineage['method_proposal'] = record['method_proposal']
        if 'hypothesis_tree' in snapshot:
            hypotheses.register_idea(snapshot, snapshot['tickets'][ticket_id], record['method_proposal'],
                                     paths.ledger().view('campaign', snapshot)['nodes'])
        commit(paths, snapshot, 'method_proposed', {'ticket_id': ticket_id, 'lineage_id': lineage['lineage_id'],
                                                    'method': record['method_proposal']['method_name']})
        return snapshot

    def follow_up(self, paths, snapshot, ticket_id, record):
        _sync_reservation(paths, snapshot, ticket_id)
        return _next_request(paths, snapshot, ticket_id, 'draft')


class IntentHandoff(Handoff):
    """draft/improve/debug plan → the ticket's Research Intent; next is apply.

    A different intent before formal evaluation is a new journaled revision. The
    superseded binding stays in the journal and its apply request stays on disk.
    """

    name, payload_key, journal = 'research_intent', 'research_intent', 'intent_bindings'

    def accept(self, paths, snapshot, ticket, response, current, resume):
        handoffs.active_ticket(paths, snapshot, ticket['ticket_id'])
        if ticket['kind'] == 'draft' and not snapshot['lineages'][str(ticket['lineage_id'])].get('method_proposal'):
            raise ProtocolError('a draft derives its root design from the bound method proposal; bind-idea first')
        role = INTENT_ROLE.get(str(ticket['kind']))
        if role is None:
            raise ProtocolError(
                f"a {ticket['kind']} ticket re-runs an existing Algorithm Node and carries no "
                "Research Intent of its own"
            )
        ledger = paths.ledger()
        context = agent_context(paths, snapshot, ticket, role, ledger.view('campaign', snapshot))
        repair = None
        if ticket.get('recovery_intent') and 'mechanism' not in response:
            # Trusted code supplies the original intent; debug records only the repair.
            repair = validate_payload('recovery_repair', dict(response), label='debug repair')
            if not repair['preserves_mechanism']:
                raise ProtocolError('the repair cannot preserve the bound method and mechanism; '
                                    'plan that change as a counted improve experiment instead')
            intent = agents.validate(role, copy.deepcopy(ticket['recovery_intent']), context)
        else:
            intent = agents.validate(role, response, context)
        if 'hypothesis_tree' not in snapshot and intent.get('knowledge_basis'):
            knowledge_campaign.check_basis(paths.root, intent['knowledge_basis'], label='intent knowledge_basis')
        if intent.get('revisited_cluster') and not reviews.enabled(paths.root):
            ledger.may_reopen(str(intent['revisited_cluster']), intent)
        mechanism_ids = None
        if reviews.enabled(paths.root) and not ticket.get('recovery_intent'):
            intent = _catalog_intent(paths, ticket, intent, hypothesis_mode='hypothesis_tree' in snapshot)
            agents.validate(role, intent, context)
            mechanism_ids = intent['mechanism_ids']
        if handoffs.formal_evaluation_started(paths, ticket) and (
                canonical_hash(ticket.get('research_intent')) != canonical_hash(intent)
                or ticket.get('recovery_repair') != repair):
            raise ProtocolError('cannot change the registered intent after evaluation evidence exists')
        check_candidate_changes(paths, snapshot, ticket, intent)
        if 'hypothesis_tree' in snapshot:
            hypotheses.bind_design(copy.deepcopy(snapshot), ticket, intent, context['evidence_index']['known_node_ids'])
        return {'research_intent': intent, 'mechanism_ids': mechanism_ids, 'role': role,
                'recovery_repair': repair,
                'result': {'ticket_id': ticket['ticket_id'], 'research_intent': intent}}

    def committed(self, snapshot, ticket, record):
        return (canonical_hash(ticket.get('research_intent')) == canonical_hash(record['research_intent'])
                and ticket.get('recovery_repair') == record.get('recovery_repair'))

    def commit(self, paths, snapshot, ticket_id, record):
        snapshot = campaign.advance(snapshot)
        ticket = snapshot['tickets'][ticket_id]
        if record['mechanism_ids'] is not None:
            ticket['mechanism_ids'] = record['mechanism_ids']
        previous_record = ticket.get('implementation_record')
        if previous_record and ticket.get('research_intent'):
            # Older summaries only stored the intent hash inside their staged envelope.
            previous_record.setdefault('intent_hash', canonical_hash(ticket['research_intent']))
        ticket['research_intent'] = record['research_intent']
        if 'hypothesis_tree' in snapshot:
            hypotheses.bind_design(snapshot, ticket, record['research_intent'],
                                   paths.ledger().view('campaign', snapshot)['nodes'])
        if ticket.get('recovery_intent'):
            ticket['recovery_repair'] = record.get('recovery_repair')
        ticket['status'] = 'running'
        commit(paths, snapshot, 'intent_bound', {
            'ticket_id': ticket_id, 'mechanism': record['research_intent']['mechanism'][:120],
            'intent_hash': canonical_hash(record['research_intent']), 'revision': record['revision']})
        return snapshot

    def follow_up(self, paths, snapshot, ticket_id, record):
        _sync_reservation(paths, snapshot, ticket_id)
        return _next_request(paths, snapshot, ticket_id, record['role'])

    def outcome(self, record, next_request):
        # The apply brief fields stay top-level, where callers already read them.
        return {**record['result'], **(next_request or {}), 'next_request': next_request}


def _catalog_intent(paths, ticket, intent, *, hypothesis_mode=False):
    """Resolve a catalog-managed intent's identities against its frozen ticket."""
    intent = dict(intent)
    release = catalog.CatalogStore(paths.root).load(ticket['catalog_version'])
    mids = catalog_maintenance.resolve_mechanisms(
        release, intent.get('mechanism_ids') or ticket.get('mechanism_ids') or [],
        ambiguous='ambiguous mechanism alias; select concrete identities from its catalog mapping',
        unknown='unknown mechanism reference; use a catalog identity or declare a new stable m- identity',
        known=set() if hypothesis_mode else knowledge_campaign.live_nodes(paths.root))
    if not mids:
        mids = ['m-' + canonical_hash({'ticket': ticket['ticket_id']})[:16]]
    selection = intent.get('catalog_selection')
    # In a knowledge-tree campaign the catalog is an internal index: a new identity
    # becomes a provisional one there, and the tree records where it belongs.
    if selection or (any(not catalog.resolve_reference(release, mid) for mid in mids)
                     and not hypothesis_mode and not knowledge_campaign.enabled(paths.root)):
        catalog_maintenance.validate_selection(release, selection, mids)
    planned = {mid for ref in ticket.get('mechanism_ids', [])
               for mid in (catalog.resolve_reference(release, ref) or [ref])}
    if planned and planned != set(mids):
        raise ProtocolError('intent changed the frozen ticket mechanism targets')
    if intent.get('combination') and not ticket.get('combination'):
        raise ProtocolError('a combination requires an explicitly registered portfolio plan')
    if ticket.get('combination'):
        if intent.get('combination') not in (None, ticket['combination']):
            raise ProtocolError('intent changed the frozen combination validation plan')
        intent['combination'] = ticket['combination']
    intent['mechanism_ids'] = mids
    # A design role read its request with Objectives labelled; its copy of a frozen
    # field matches when the two agree through the same labels.
    labels = anonymity.labels(ticket.get('task_ids') or read_json(paths.snapshot)['settings']['task_ids'])
    for key in ('goal_id', 'approach_id', 'question', 'catalog_version', 'source_node_ids', 'conditions', 'rationale'):
        if key in ticket:
            if key in intent and not anonymity.same(intent[key], ticket[key], labels):
                raise ProtocolError(f'bound intent changed the frozen ticket {key}')
            intent[key] = ticket[key]
    if ticket.get('intervention_direction'):
        if intent.get('direction') not in (None, ticket['intervention_direction']):
            raise ProtocolError('intent changed the frozen intervention direction')
        intent['direction'] = ticket['intervention_direction']
    elif ticket['kind'] == 'ablation':
        intent.setdefault('direction', 'remove')
    elif (ticket['kind'] == 'improve' and ticket.get('stage') == 'research_in_depth'
          and intent.get('direction') in {'remove', 'validate'}):
        # Search Policy schedules contribution probes; improve carries out the
        # frozen improvement and does not turn itself into one.
        raise ProtocolError('an improve ticket carries out its frozen improvement and does not become a removal '
                            'or validation probe; if the evidence calls for one, return a plan obstacle '
                            '(requires_scope_change) so Search Policy can schedule it')
    catalog.check_revisit(release, {**ticket, 'mechanism_ids': mids}, intent)
    return intent


def _cleanup_unevaluated_slot(paths, ticket):
    """Free a slot whose ticket ends before any evaluation; refuse if evaluation began."""
    slot = ticket.get('slot')
    if slot is None:
        return
    worktree = paths.worktree(slot)
    if worktree.exists():
        if any((worktree / 'runs/staging').glob('seed-*')):
            raise ProtocolError('Blueprint slot unexpectedly contains evaluation artifacts; preserve it for inspection')
        if (worktree / '.git').exists():
            subprocess.run(['git', '-C', str(paths.repo), 'worktree', 'remove', '--force', str(worktree)],
                           check=True, capture_output=True, text=True)
        else:
            shutil.rmtree(worktree)
    for suffix in ('ticket.json', 'brief.json', 'state'):
        paths.slot_file(slot, suffix).unlink(missing_ok=True)


class BlueprintHandoff(Handoff):
    """blueprint → the Layer Blueprint of the node Finetune refines; the binding completes its ticket.

    Slot cleanup precedes the commit under a slot marker, so an interrupted
    binding never frees a dirty slot. The journal keeps the original receipt
    layout, and only the response it first accepted may finish it.
    """

    name, payload_key, journal = 'layer_blueprint', 'blueprint', 'blueprint_bindings'

    @staticmethod
    def _marker(paths, ticket):
        return paths.slot_file(ticket.get('slot'), 'blueprint.json')

    def accept(self, paths, snapshot, ticket, response, current, resume):
        ticket_id = ticket['ticket_id']
        if current and resume is None:
            raise ProtocolError('Blueprint binding retry has a different response fingerprint')
        if resume:
            # Cleanup may already have removed the reservation. The durable
            # transaction is then the authority, never the response by itself.
            if canonical_hash(ticket) != resume['ticket_hash']:
                raise ProtocolError('interrupted Blueprint binding no longer matches its ticket')
            if read_json(paths.slot_file(ticket['slot'], 'ticket.json')):
                handoffs.active_ticket(paths, snapshot, ticket_id)
            owner = read_json(paths.slot_file(ticket['slot'], 'json'), {})
            if owner.get('ticket_id') not in (None, ticket_id):
                raise ProtocolError('Blueprint slot has been reassigned; preserve its current owner')
        else:
            handoffs.active_ticket(paths, snapshot, ticket_id)
        if ticket['kind'] != 'blueprint':
            raise ProtocolError('only a blueprint ticket can bind a Blueprint')
        lineage_id = str(ticket['lineage_id'])
        lineage = snapshot['lineages'][lineage_id]
        if resume:
            blueprint, previous = resume['blueprint'], resume['previous']
        else:
            view = paths.ledger().view('campaign', snapshot)
            blueprint = agents.validate('blueprint', response, agent_context(
                paths, snapshot, ticket, 'blueprint', view))
            previous = campaign.finetune_blueprint(snapshot, view, lineage_id)
        carried, _waves = campaign.carry_layer_progress(lineage, blueprint, previous)
        campaign.validate_blueprint(
            blueprint,
            snapshot['settings'],
            previous=previous,
            spent_waves=sum((lineage.get('layer_waves') or {}).values()),
            closed_layers=[layer_id for layer_id, state in carried.items()
                           if state in {'closed', 'exhausted'}],
        )
        applied = campaign.apply_blueprint(snapshot, lineage_id, blueprint, previous)['lineages'][lineage_id]
        return {'ticket_hash': resume['ticket_hash'] if resume else canonical_hash(ticket),
                'blueprint': blueprint, 'previous': previous,
                'result': {'lineage_id': lineage_id, 'blueprint_version': applied['blueprint_version'],
                           'development_order': blueprint['development_order'],
                           'layer_status': applied['layer_status'], 'layer_waves': applied['layer_waves']}}

    def committed(self, snapshot, ticket, record):
        return ticket.get('status') == 'completed'

    def commit(self, paths, snapshot, ticket_id, record):
        lineage_id = str(snapshot['tickets'][ticket_id]['lineage_id'])
        snapshot = campaign.apply_blueprint(snapshot, lineage_id, record['blueprint'], record['previous'])
        ticket = snapshot['tickets'][ticket_id]
        marker, owner = self._marker(paths, ticket), {'run_tag': paths.run_tag, 'ticket_id': ticket_id}
        if read_json(marker, owner) != owner:
            raise ProtocolError('Blueprint cleanup marker belongs to another task')
        write_json(marker, owner)
        _cleanup_unevaluated_slot(paths, ticket)
        paths.ledger().store_blueprint(record['blueprint'])
        ticket['status'] = 'completed'
        if ticket.get('slot') is not None:
            execution.SlotPool(paths.slots, snapshot['settings']['assigned_gpu_ids']).release(int(ticket['slot']))
            snapshot['slot_reservations'].pop(str(ticket['slot']), None)
        commit(paths, snapshot, 'blueprint_bound', {
            'lineage_id': lineage_id,
            'blueprint_version': snapshot['lineages'][lineage_id]['blueprint_version'],
            'layers': record['blueprint']['development_order'],
            'revision_of': (record['previous'] or {}).get('blueprint_version'),
        })
        return snapshot

    def follow_up(self, paths, snapshot, ticket_id, record):
        # The Finetune waves come from the next plan, so nothing is requested.
        if self.owes(paths, snapshot, ticket_id):
            self._marker(paths, snapshot['tickets'][ticket_id]).unlink()
        return None

    def owes(self, paths, snapshot, ticket_id, record=None):
        marker = self._marker(paths, snapshot['tickets'][ticket_id])
        return read_json(marker) == {'run_tag': paths.run_tag, 'ticket_id': ticket_id}

    def outcome(self, record, next_request):
        # A receipt written before the shared journal kept its result as outcome.
        result = record.get('result') or {k: v for k, v in record['outcome'].items()
                                          if k not in {'binding', 'next_request'}}
        return {**result, 'next_request': next_request}


class PlanObstacleHandoff(Handoff):
    """A plan that cannot design the frozen task returns it to planning, structured.

    The unstarted ticket is cancelled, so its window position is refunded, and
    the obstacle reaches the next Agent Search Policy, which must dispose of it.
    Nothing is silently swapped for a different experiment. Research in Depth
    only, where a Search Policy plans; apply-phase obstacles belong to the
    implementation record.
    """

    name, payload_key, journal = 'plan_obstacle', 'plan_obstacle', 'obstacle_bindings'

    @staticmethod
    def _marker(paths, slot):
        return paths.slot_file(slot, 'cleanup.json')

    def accept(self, paths, snapshot, ticket, response, current, resume):
        if resume is None or read_json(paths.slot_file(ticket['slot'], 'ticket.json')):
            handoffs.active_ticket(paths, snapshot, ticket['ticket_id'])
        else:
            # Cleanup ran before an interrupted commit; the journal is the authority.
            owner = read_json(paths.slot_file(ticket['slot'], 'json'), {})
            if owner.get('ticket_id') not in (None, ticket['ticket_id']):
                raise ProtocolError('the obstacle slot has been reassigned; preserve its current owner')
        discovery_repair = ('hypothesis_tree' in snapshot and ticket['stage'] == 'discovery'
                            and ticket['kind'] == 'recovery' and response.get('obstacle') == 'requires_scope_change')
        if not discovery_repair and (ticket['stage'] != 'research_in_depth'
                                     or ticket['kind'] not in {'improve', 'ablation', 'recovery'}):
            raise ProtocolError('plan obstacles return Research-in-Depth tasks to the Agent Search Policy; '
                                'other stages keep their deterministic plan')
        if ticket.get('research_intent'):
            raise ProtocolError('an intent is already bound; report implementation obstacles in the apply result')
        if ticket.get('execution_started') or handoffs.formal_evaluation_started(paths, ticket):
            raise ProtocolError('evaluation has started; this ticket can no longer return to planning')
        obstacle = validate_payload('plan_obstacle', dict(response), label='plan obstacle')
        known = set(paths.ledger().view('campaign', snapshot)['nodes'])
        if set(obstacle['evidence_node_ids']) - known:
            raise ProtocolError('plan obstacle cites unknown evidence nodes')
        return {'plan_obstacle': obstacle, 'slot': ticket['slot'],
                'result': {'ticket_id': ticket['ticket_id'], 'status': 'cancelled', 'plan_obstacle': obstacle}}

    def committed(self, snapshot, ticket, record):
        return ticket.get('status') == 'cancelled' and ticket.get('plan_obstacle') == record['plan_obstacle']

    def commit(self, paths, snapshot, ticket_id, record):
        snapshot = campaign.advance(snapshot)
        ticket = snapshot['tickets'][ticket_id]
        marker, owner = self._marker(paths, record['slot']), {'run_tag': paths.run_tag, 'ticket_id': ticket_id}
        if read_json(marker, owner) != owner:
            raise ProtocolError('slot cleanup marker belongs to another task')
        write_json(marker, owner)
        _cleanup_unevaluated_slot(paths, ticket)
        ticket.update(status='cancelled', cancel_reason='plan_obstacle', plan_obstacle=record['plan_obstacle'])
        if 'hypothesis_tree' in snapshot:
            ids = hypotheses.targets(snapshot, ticket)
            obstacle = {'ticket_id': ticket_id, 'round': ticket['round'], **record['plan_obstacle']}
            for ident in ids:
                snapshot['hypothesis_tree']['nodes'][ident].setdefault('obstacles', []).append(obstacle)
            if ticket['stage'] == 'discovery':
                # Return the unfilled screening position to its original design
                # role. The failed code stays in the ledger as scientific evidence.
                lineage = snapshot['lineages'][ticket['lineage_id']]
                lineage['discovery_redesign'] = {'failed_node': ticket['parent_node_id'], 'hypothesis_ids': ids}
                lineage['recovery_target'] = None
                if ticket.get('role') != 'structural':
                    lineage['root_node'] = None
                lineage['first_improve_node'] = None
        execution.SlotPool(paths.slots, snapshot['settings']['assigned_gpu_ids']).release(int(record['slot']))
        snapshot['slot_reservations'].pop(str(record['slot']), None)
        exploration.sync_tickets(snapshot)
        commit(paths, snapshot, 'plan_obstacle_recorded', {
            'ticket_id': ticket_id, 'obstacle': record['plan_obstacle']['obstacle'],
            'blocked_fields': record['plan_obstacle']['blocked_fields']})
        return snapshot

    def follow_up(self, paths, snapshot, ticket_id, record):
        if self.owes(paths, snapshot, ticket_id, record):
            self._marker(paths, record['slot']).unlink()
        return None

    def owes(self, paths, snapshot, ticket_id, record=None):
        slot = (record or {}).get('slot', snapshot['tickets'][ticket_id].get('slot'))
        return read_json(self._marker(paths, slot)) == {'run_tag': paths.run_tag, 'ticket_id': ticket_id}


class ImplementationHandoff(Handoff):
    """apply → a verified implementation record; `implemented` is a claim, not evidence.

    Trusted code computes the Candidate's file digest and the files actually
    changed against the code Parent, and checks every claimed change and
    observable location. The record binds to that digest and its ticket, so a
    later code change, a reused slot or another ticket cannot inherit it.
    Mechanism and contribution are still judged by evaluation and Analyze.
    """

    name, payload_key, journal = 'implementation_record', 'implementation_record', 'implementation_bindings'

    def accept(self, paths, snapshot, ticket, response, current, resume):
        handoffs.active_ticket(paths, snapshot, ticket['ticket_id'])
        if ticket['kind'] not in INTENT_ROLE or not ticket.get('research_intent'):
            raise ProtocolError('an implementation record follows a bound Research Intent')
        record = validate_payload('implementation_record', dict(response), label='implementation record')
        if (record['ticket_id'] != ticket['ticket_id']
                or record['intent_hash'] != canonical_hash(ticket['research_intent'])):
            raise ProtocolError('the implementation record names another ticket or another bound intent')
        if handoffs.formal_evaluation_started(paths, ticket) and ticket.get('implementation_record'):
            raise ProtocolError('formal evaluation has started; the implementation record is frozen')
        verified = _verify_implementation(paths, ticket, record)
        envelope = {'ticket_id': ticket['ticket_id'], 'intent_hash': record['intent_hash'],
                    'record_hash': canonical_hash(record), 'record': record, 'verified': verified}
        return {'implementation_record': record, 'envelope': envelope,
                'result': {'ticket_id': ticket['ticket_id'], 'status': record['status'],
                           'bundle_digest': verified['bundle_digest'], 'changed_files': verified['changed_files']}}

    def committed(self, snapshot, ticket, record):
        return (ticket.get('implementation_record') or {}).get('record_hash') == record['envelope']['record_hash']

    def commit(self, paths, snapshot, ticket_id, record):
        snapshot = campaign.advance(snapshot)
        envelope = record['envelope']
        snapshot['tickets'][ticket_id]['implementation_record'] = {
            'status': envelope['record']['status'], 'record_hash': envelope['record_hash'],
            'intent_hash': envelope['intent_hash'],
            'bundle_digest': envelope['verified']['bundle_digest']}
        commit(paths, snapshot, 'implementation_recorded', {
            'ticket_id': ticket_id, 'status': envelope['record']['status'], 'revision': record['revision']})
        return snapshot

    def follow_up(self, paths, snapshot, ticket_id, record):
        ticket = snapshot['tickets'][ticket_id]
        staging = handoffs.staging(paths, ticket)
        if staging is not None and ticket.get('status') not in TERMINAL_TICKET_STATES:
            write_json(staging / 'implementation.json', record['envelope'])
            if not handoffs.formal_evaluation_started(paths, ticket):
                # A smoke run validated the files before this record; the next must validate these.
                paths.slot_file(int(ticket['slot']), 'state').write_text('implemented\n')
        _sync_reservation(paths, snapshot, ticket_id)
        return None


HANDOFFS = {handoff.name: handoff for handoff in
            (MethodProposalHandoff(), IntentHandoff(), BlueprintHandoff(), PlanObstacleHandoff(),
             ImplementationHandoff())}


def bind_idea_command(paths: Paths, ticket_id: str, input_path: Path) -> dict[str, Any]:
    return bind_handoff(paths, 'method_proposal', ticket_id, input_path)


def bind_intent_command(paths: Paths, ticket_id: str, input_path: Path) -> dict[str, Any]:
    """Bind a plan response: a Research Intent, a recovery repair, or a plan obstacle."""
    response, _ = handoffs.read_response(input_path)
    return bind_handoff(paths, 'plan_obstacle' if 'obstacle' in response else 'research_intent', ticket_id, input_path)


def bind_implementation_command(paths: Paths, ticket_id: str, input_path: Path) -> dict[str, Any]:
    return bind_handoff(paths, 'implementation_record', ticket_id, input_path)


def bind_implement_command(paths: Paths, ticket_id: str, input_path: Path) -> dict[str, Any]:
    """Bind a single-phase implement response: its Research Intent, then its implementation record.

    A plan obstacle binds as in plan. Otherwise the intent binds first (or is
    already bound, or becomes a revision before formal evaluation), and the
    record binds to the intent hash trusted code computes from that binding.
    """
    response, fingerprint = handoffs.read_response(input_path)
    if 'hypothesis_tree' in load_snapshot(paths):
        raise ProtocolError('bind the scientific design before implementing this ticket')
    journal = paths.root / 'implement_bindings' / f'{ticket_id}.json'
    if 'obstacle' in response:
        result = bind_intent_command(paths, ticket_id, input_path)
    else:
        payload = validate_payload('implement_response', dict(response), label='implement response')
        intent_part = paths.root / 'responses' / f'{ticket_id}-implement-intent.json'
        write_json(intent_part, payload['research_intent'])
        intent = bind_intent_command(paths, ticket_id, intent_part)
        ticket = require_ticket(load_snapshot(paths), ticket_id)
        record_part = paths.root / 'responses' / f'{ticket_id}-implement-record.json'
        write_json(record_part, {**payload['implementation_record'], 'ticket_id': ticket_id,
                                 'intent_hash': canonical_hash(ticket['research_intent'])})
        result = {**bind_implementation_command(paths, ticket_id, record_part), 'intent': intent}
    write_json(journal, {'ticket_id': ticket_id, 'fingerprint': fingerprint, 'bound_at': utc_now()})
    return result


def bind_blueprint_command(paths: Paths, ticket_id: str, input_path: Path) -> dict[str, Any]:
    return bind_handoff(paths, 'layer_blueprint', ticket_id, input_path)


def assemble_command(paths: Paths, slot: int) -> dict[str, Any]:
    """Turn one slot's per-seed evaluator output into a completed result.

    Receipts are derived here from the frozen stage profile, so a replica can
    never be described by anything except what the evaluator actually produced.
    """
    with campaign_lock(paths):
        return _assemble(paths, slot)


def _assemble(paths, slot):
    from src.evaluator import candidate_bundle
    snapshot = load_snapshot(paths)
    reservation = handoffs.reservation(paths, snapshot, slot)
    ticket = reservation["ticket"]
    profile = reservation["stage_profile"]
    staging = paths.worktree(slot) / "runs" / "staging"
    source = staging.parent.parent / "optimize.py"
    lock = staging / "requirements.lock"
    if not source.is_file():
        raise ProtocolError(f"slot {slot} has no optimize.py to hash")
    seal = read_json(staging / 'candidate-seal.json')
    if seal and seal['code_hash'] != candidate_bundle.code_hash(source, lock.read_bytes()):
        raise ProtocolError('Candidate bundle changed after formal evaluation began')

    replicas = []
    extra = {int(p.name.split('-', 1)[1]) for p in staging.glob('seed-*')
             if p.is_dir() and p.name.split('-', 1)[1].isdigit()} - set(ticket['seeds'])
    if extra:
        raise ProtocolError(f'staging contains seeds outside the ticket: {sorted(extra)}')
    for seed in ticket['seeds']:
        replica = execution.replica_from_artifacts(staging / f'seed-{seed}', seed=seed,
            slot=slot, gpu_id=reservation['gpu_id'], profile=profile,
            run_tag=paths.run_tag, ticket_id=ticket['ticket_id'])
        if replica:
            replicas.append(replica)
    if not replicas:
        raise ProtocolError(f"slot {slot} produced no evaluator summary or trusted failure receipt")
    missing = sorted(set(ticket["seeds"]) - {item["seed"] for item in replicas})
    if missing:
        raise ProtocolError(f"slot {slot} is missing Evaluation Replicas for seeds {missing}")

    epoch = reservation.get("profile_epoch")
    intent = ticket.get("research_intent")
    reused = reused_node(ticket)
    if intent is None and reused:
        # A replication or baseline inherits the intent of the node it re-runs.
        target = read_json(paths.ledger().nodes_dir / f"{reused}.json") or {}
        intent = target.get("research_intent")
    if intent is None:
        raise ProtocolError(f"ticket {ticket['ticket_id']} has no bound Research Intent")
    check_candidate_changes(paths, snapshot, ticket, intent)
    implementation = _bound_implementation(ticket, staging, source.parent)
    analysis, _ = handoffs.report(paths, ticket, 'analyze')
    result = execution.completed_result(
        ticket,
        source=source.read_bytes(),
        dependency_lock=lock.read_bytes() if lock.is_file() else b"",
        research_intent=intent,
        replicas=replicas,
        analysis=analysis,
        profile_epoch=epoch,
        candidate_bundle_identity=candidate_bundle.extension_identity(source),
        candidate_source_complexity=candidate_bundle.source_complexity(source),
    )
    result['run_tag'] = paths.run_tag
    if implementation:
        result['implementation_record'] = implementation
    node_id = evidence.node_id_for(result['code_hash'], epoch)
    handoffs.archive_replica_refs(paths, result, ticket['ticket_id'], node_id)
    # Preserve the canonical response in the archive too; consumers used the same
    # conflict-checked report resolver, so this copy cannot silently diverge.
    if analysis is not None:
        write_json(staging / 'analysis.json', analysis)
    write_json(staging / "result.json", result)
    return {
        "ticket_id": ticket["ticket_id"],
        "node_id": evidence.node_id_for(result["code_hash"], epoch),
        "code_hash": result["code_hash"],
        "seeds": result["seeds"],
        "result": str(staging / "result.json"),
    }


def _bound_implementation(ticket, staging, worktree):
    """Purpose: Verify the same implementation identity at admission and finalization.

    Input: The ticket, its staging directory and the evaluated source tree.
    Output: The bound record summary or None for a legacy acknowledgement.
    """
    summary = ticket.get('implementation_record')
    envelope = read_json(staging / 'implementation.json')
    if not summary and not envelope:
        return None
    if (not summary or not envelope or envelope.get('ticket_id') != ticket['ticket_id']
            or envelope.get('record_hash') != summary['record_hash']
            or envelope.get('intent_hash') != canonical_hash(ticket.get('research_intent'))):
        raise ProtocolError('the staged implementation record is not the one this ticket bound for its current intent')
    if canonical_hash(bundle_changes.bundle_files(worktree)) != summary['bundle_digest']:
        raise ProtocolError('the Candidate changed after its implementation record')
    return dict(summary)


def record_command(paths: Paths, ticket_id: str, input_path: Path) -> dict[str, Any]:
    """Record one completed ticket: its replicas, its analysis, its observation."""
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        ticket = require_ticket(snapshot, ticket_id)
        result = read_json(input_path)
        if not isinstance(result, dict):
            raise ProtocolError(f"{input_path} is not a completed-result object")
        result_hash = canonical_hash(result)
        receipt_path = paths.root / 'recordings' / f'{ticket_id}.json'
        prior = read_json(receipt_path)
        if ticket.get('status') in TERMINAL_TICKET_STATES:
            if prior and prior['result_hash'] == result_hash and prior.get('outcome'):
                return {**prior['outcome'], 'already_recorded': True}
            raise ProtocolError('completed ticket cannot accept a different or unverified result')
        frozen = handoffs.active_ticket(paths, snapshot, ticket_id)
        target = read_json(paths.root / 'nodes' / f'{reused_node(ticket)}.json', {})
        intent = ticket.get('research_intent') or target.get('research_intent')
        result = handoffs.validate_result(paths, ticket, result, intent, frozen)
        check_candidate_changes(paths, snapshot, ticket, intent)
        if result.get('role') != execution._node_role(ticket):
            raise ProtocolError('result role differs from the frozen intervention')

        ledger = paths.ledger()
        succeeded = any(item["execution_status"] == "ok" for item in result["replicas"])
        if succeeded and not result.get("analysis") and str(ticket["kind"]) in INTENT_ROLE:
            raise ProtocolError(
                f"ticket {ticket_id} succeeded but has no analysis; run the analyze subagent "
                "and write its report to the node's analysis.json before recording"
            )
        expected_node_id = evidence.node_id_for(
            str(result["code_hash"]), result.get("profile_epoch")
        )
        existing = read_json(paths.root / 'nodes' / f'{expected_node_id}.json', {})
        if existing and existing['lineage_id'] != ticket['lineage_id']:
            raise ProtocolError('evaluated Algorithm Node belongs to another lineage')
        if reused_node(ticket) and result['code_hash'] != target.get('code_hash'):
            raise ProtocolError('replication/baseline changed the inherited implementation')
        if result.get('analysis'):
            check_post_run_report(paths, snapshot, ticket, 'analyze', result['analysis'],
                                  expected_node_id, result['research_intent'])

        if prior and prior['result_hash'] != result_hash:
            raise ProtocolError('interrupted record has a different result fingerprint')
        write_json(receipt_path, {'result_hash': result_hash})
        handoffs.archive_replica_refs(paths, result, ticket_id, expected_node_id, input_path)
        for replica in result['replicas']:
            replica['recording_hash'] = result_hash
        if result.get('implementation_record'):
            archived = (paths.run / result['replicas'][0]['artifact_ref']).parent / 'implementation.json'
            result['implementation_record']['path'] = str(archived.relative_to(paths.run))
        node_id = ledger.record(result, snapshot)
        observation = ledger.observe(
            node_id, snapshot, injection=_injection_disposition(snapshot, result)
        )
        node = read_json(ledger.nodes_dir / f"{node_id}.json") or {}
        if ticket.get("slot") is not None:
            execution.SlotPool(paths.slots, snapshot["settings"]["assigned_gpu_ids"]).release(
                int(ticket["slot"])
            )
        all_seeds = sorted({int(item["seed"]) for item in result["replicas"]})
        snapshot = campaign.complete_ticket(
            snapshot,
            ticket_id,
            node_id,
            str(node.get("execution_status") or "retryable"),
            completed_seeds=ledger.successful_seeds(node_id, all_seeds),
        )
        if 'hypothesis_tree' in snapshot:
            hypotheses.record(snapshot, ticket, node_id, result)
            lineage = snapshot['lineages'][ticket['lineage_id']]
            redesign = lineage.get('discovery_redesign')
            if redesign and ticket.get('follow_up_of') == redesign['failed_node']:
                lineage.pop('discovery_redesign')
            if (intent or {}).get('method_change') and ticket['kind'] == 'improve':
                snapshot['hypothesis_tree']['review_due'] = 'Review the implemented architectural change.'
        if ticket["kind"] == "baseline" and node.get("execution_status") == "ok":
            snapshot = campaign.rebaseline_anchor(snapshot, str(ticket["lineage_id"]), node_id)
        outcome = {
            'node_id': node_id, 'code_hash': node.get('code_hash'), 'seeds': node.get('evaluations'),
            'execution_status': node.get('execution_status'), 'mechanism_result': node.get('mechanism_result'),
            'anchor_eligibility': node.get('anchor_eligibility'), 'aggregate_score': node.get('aggregate_score'),
            'observation': observation['node_id'],
        }
        receipt = {'result_hash': result_hash, 'outcome': outcome}
        if 'hypothesis_tree' in snapshot and result.get('analysis') and ticket['stage'] != 'confirmation':
            receipt['analysis'] = result['analysis']
        write_json(receipt_path, receipt)
        commit(
            paths,
            snapshot,
            "ticket_recorded",
            {
                "ticket_id": ticket_id,
                "node_id": node_id,
                "execution_status": node.get("execution_status"),
                "mechanism_result": node.get("mechanism_result"),
                "anchor_eligibility": node.get("anchor_eligibility"),
            },
        )
        return outcome


def check_post_run_report(paths, snapshot, ticket, role, report, node_id, intent):
    """Validate an Analyze report against what its role was shown.

    ``advance`` runs this before it hands out finalization and ``record`` runs
    it again, so a refused report returns to its role before anything is archived.
    """
    context = agents.context_for(
        'analyze', require_layered_evidence=bool(ticket.get('catalog_version') and ticket['kind'] in INTENT_ROLE),
        node_id=node_id, research_intent=intent, execution_logs=_execution_logs(paths, ticket) or None)
    if 'hypothesis_tree' in snapshot and ticket['stage'] != 'confirmation':
        context['hypothesis_targets'] = hypotheses.targets(snapshot, ticket)
        context['known_hypotheses'] = list(snapshot['hypothesis_tree']['nodes'])
    return agents.validate(role, report, context, sources_root=paths.run)


def _injection_disposition(
    snapshot: Mapping[str, Any], result: Mapping[str, Any]
) -> dict[str, Any] | None:
    injection = snapshot.get("active_injection")
    disposition = result.get("round_injection_disposition")
    if injection is None:
        return None
    if not isinstance(disposition, Mapping):
        return {
            "injection_id": injection["injection_id"],
            "status": "not_used",
            "reason": "no disposition was recorded for this node",
        }
    return {**dict(disposition), "injection_id": injection["injection_id"]}


def _publish_site_after_close(paths: Paths, payload: dict[str, Any]) -> dict[str, Any]:
    """A closed round republishes the research site, outside the campaign lock."""
    if not payload.get('already_closed'):
        payload['site_publication'] = site_publication.launch(paths.repo)
    return payload


def close_round_command(paths: Paths) -> dict[str, Any]:
    """Close the wave or round: Curate, shortlist, the Search Policy's Anchor selection, next Anchor.

    The close is resumable. Curate runs once and its shortlist is committed
    before the Search Policy is asked to select the Anchor, so a pending agent
    decision can be answered and the command re-run without re-deriving evidence.
    """
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        ledger = paths.ledger()
        recovered = _resume_round_close(paths, snapshot, ledger.view('campaign', snapshot))
        if recovered is not None:
            return recovered
        if campaign.round_closed(snapshot):
            return {'round': snapshot['round'], 'stage': snapshot['stage'],
                    'campaign_status': snapshot['campaign_status'], 'already_closed': True}

        if not snapshot.get("pending_anchor_selection"):
            if not campaign.round_complete(snapshot):
                raise ProtocolError("the round still has pending, reserved, or running tickets")
            view = ledger.view("campaign", snapshot)
            results = _round_results(snapshot)
            observations = [ledger.observe(str(item["node_id"]), snapshot) for item in results]
            tree_mode = 'hypothesis_tree' not in snapshot and knowledge_campaign.enabled(paths.root)
            if tree_mode:
                owed = knowledge_campaign.due(paths.root, snapshot)
                if owed:
                    raise ProtocolError('the round still owes node curations: '
                                        + ', '.join(ticket['ticket_id'] for ticket in owed))
                # Each node was curated into the knowledge tree; no round-level Curate runs.
                curate = knowledge_campaign.round_report(paths.root, snapshot)
                # The next plan reads the tree as it stands now, whoever writes it later.
                knowledge_campaign.pin_round(paths.root, int(snapshot['active_plan']['round']) + 1)
            else:
                curate = agents.request(
                    "curate",
                    contexts.compact_context('curate', agents.context_for(
                        "curate",
                        round=int(snapshot["round"]),
                        new_observations=observations,
                        evidence_view=view,
                    ), paths.root, snapshot, view=view),
                    paths.adapter(),
                    sources_root=paths.run,
                )
            if 'hypothesis_tree' in snapshot:
                hypotheses.synthesize(snapshot, curate)
            elif not reviews.enabled(paths.root) and not tree_mode:
                ledger.apply_curate_report(curate, observations, int(snapshot["round"]))
            base_sequence = snapshot['sequence']
            snapshot = campaign.note_saturation(snapshot, curate["saturation"])
            snapshot["last_curate_report"] = curate

            view = ledger.view("campaign", snapshot)
            if reviews.enabled(paths.root):
                # Contribution obligations name catalog mechanisms, never free-text components.
                view['catalog'] = catalog.CatalogStore(paths.root).current()
            snapshot = campaign.close_round(snapshot, results, None, evidence_view=view)
            pending = snapshot.get("pending_anchor_selection") or {}
            for lineage_id, shortlist in pending.items():
                write_json(
                    paths.shortlists / f"round-{snapshot['round']:04d}-{lineage_id}.json", shortlist
                )
            if not pending:
                return _commit_round_close(paths, snapshot, view, results, curate, {}, {},
                    base_sequence=base_sequence, event='round_evidence_closed', detail={'shortlists': []})
            commit(paths, snapshot, "round_evidence_closed", {"shortlists": sorted(pending)})

        pending = snapshot["pending_anchor_selection"]
        view = ledger.view("campaign", snapshot)
        results = _round_results(snapshot)
        curate = snapshot.get("last_curate_report")
        decisions: dict[str, Any] = {}
        for lineage_id, shortlist in sorted(pending.items()):
            decisions[lineage_id] = _anchor_decision(
                paths,
                snapshot,
                view,
                lineage_id,
                shortlist,
            )
        base_sequence = snapshot['sequence']
        snapshot = campaign.close_round(snapshot, results, decisions, evidence_view=view)
        snapshot.pop("last_curate_report", None)
        anchors = {lineage_id: snapshot["lineages"][lineage_id]["anchor"] for lineage_id in pending}
        return _commit_round_close(paths, snapshot, view, results, curate, pending, anchors,
            base_sequence=base_sequence, event='round_closed', detail={'anchors': anchors})


def _commit_round_close(paths, snapshot, view, results, curate, shortlists, anchors, *, base_sequence, event, detail):
    """Save the closed round before committing it, then finish its follow-up work.

    The transaction is run control, written with or without a catalog; only the
    knowledge work in ``_finish_round_close`` depends on the catalog.
    """
    transaction = {'base_sequence': base_sequence, 'snapshot': snapshot, 'results': results,
                   'curate': curate, 'shortlists': shortlists, 'anchors': anchors,
                   'event': event, 'detail': detail}
    transactions.write(paths.root, 'close', snapshot['active_plan']['round'], transaction)
    commit(paths, snapshot, event, detail)
    return _finish_round_close(paths, transaction, view)


def _resume_round_close(paths, snapshot, view):
    round_number = (snapshot.get('active_plan') or {}).get('round')
    transaction = transactions.read(paths.root, 'close', round_number) if round_number is not None else None
    if not transaction:
        return None
    if transaction.get('result'):
        return transaction['result']
    target = transaction['snapshot']
    if snapshot['sequence'] < target['sequence']:
        if snapshot['sequence'] != transaction['base_sequence']:
            raise ProtocolError('round close transaction conflicts with campaign state; inspect before resuming')
        commit(paths, target, transaction['event'], transaction['detail'])
    elif snapshot['round'] != target['round']:
        raise ProtocolError('unfinished round ingestion belongs to a different round')
    return _finish_round_close(paths, transaction, view)


def _finish_round_close(paths, transaction, view):
    snapshot = transaction['snapshot']
    report = paths.reports / f"round-{snapshot['round']:04d}.json"
    if not report.is_file():
        report = _write_report(paths, snapshot, view, transaction['results'], transaction['curate'], transaction['shortlists'])
    review_result = recovery_path = None
    if reviews.enabled(paths.root):
        _absorb_research_round(paths, snapshot, view)
        curate, recovery_path = close_recovery.resolved_report(paths.root, transaction)
        review_result = reviews.finish_round(paths.root, load_snapshot(paths), view, curate)
    result = {'round': snapshot['round'], 'stage': snapshot['stage'],
              'campaign_status': snapshot['campaign_status'], 'anchors': transaction['anchors'],
              'report': str(report), 'catalog_review': review_result}
    if recovery_path:
        result['curate_recovery'] = str(recovery_path)
    transaction['result'] = result
    transactions.write(paths.root, 'close', snapshot['active_plan']['round'], transaction)
    return result


def repair_close_review_command(paths: Paths, round_number: int, reason: str) -> dict[str, Any]:
    with campaign_lock(paths):
        if not reviews.enabled(paths.root):
            raise ProtocolError('round-close source-pin repair requires an enabled catalog')
        snapshot = load_snapshot(paths)
        transaction = (transactions.locate(paths.root, 'close', round_number)
                       or transactions.path(paths.root, 'close', round_number))
        return close_recovery.repair(paths.root, transaction, snapshot,
                                     paths.ledger().view('campaign', snapshot), reason)


def _absorb_research_round(paths, snapshot, view):
    direction = snapshot.get('research_direction') or {}
    if reviews.enabled(paths.root) and direction.get('selected_lineage'):
        ledger = paths.ledger()
        replicas = {nid: ledger.replicas(nid, snapshot['settings']['search_seeds']) for nid in view['nodes']}
        research.ResearchStore(paths.root, direction['selected_lineage'], catalog.settings(paths.root)).absorb(snapshot['tickets'], view['nodes'], replicas)


def _anchor_decision(
    paths: Paths,
    snapshot: Mapping[str, Any],
    view: Mapping[str, Any],
    lineage_id: str,
    shortlist: Mapping[str, Any],
    *, frozen_context: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Ask the Search Policy for its Anchor selection, and treat an invalid answer as an abstention.

    An invalid decision must not stall the round. The protocol records why it
    was rejected and applies the deterministic gate-priority fallback, exactly as
    it does for a valid abstention.
    """
    try:
        return agents.request(
            "search_policy",
            frozen_context if frozen_context is not None else _anchor_context(paths, snapshot, view, lineage_id, shortlist),
            paths.adapter(),
        )
    except agents.PendingAgentDecision:
        raise
    except ProtocolError as exc:
        append_jsonl(
            paths.events,
            {
                "event": "anchor_decision_rejected",
                "lineage_id": lineage_id,
                "shortlist": list(shortlist["candidates"]),
                "reason": str(exc),
                "at": utc_now(),
            },
        )
        return None


def _anchor_context(paths, snapshot, view, lineage_id, shortlist):
    """The Search Policy's request in its Anchor-selection mode.

    The same role that arranges each experiment's Parent and change selects the
    Anchor here, over the Eligible Shortlist the protocol froze. The mode names
    the decision asked for, so the answer is held to the Anchor contract and
    never to the portfolio contract.
    """
    context = contexts.compact_context('search_policy', agents.context_for(
        'search_policy', mode=agents.ANCHOR_SELECTION, lineage_id=lineage_id,
        current_anchor=shortlist['current_anchor'], eligible_shortlist=shortlist,
        current_curate_report=snapshot.get('last_curate_report'), stage=snapshot['stage'],
        global_objective=campaign.global_objective(snapshot),
        active_layer=_active_layer(snapshot, lineage_id, view),
        active_round_injection=snapshot.get('active_injection'),
    ), paths.root, snapshot, view=view)
    if anonymity.enabled(paths.root):
        # One role, one view of the benchmark: it reads labelled Objectives in both of its modes.
        labels = anonymity.for_campaign(paths.root, snapshot)
        context = anonymity.present(context, paths.run, labels)
        _refuse_leaked_objectives(context, labels, 'the Anchor selection request')
    return context


def reselect_anchor_command(paths: Paths) -> dict[str, Any]:
    """Select the formal Anchor once at an ended window, without advancing the round."""
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        lineage_id = (snapshot.get('research_direction') or {}).get('selected_lineage')
        lineage = snapshot['lineages'].get(lineage_id) or {}
        window = lineage.get('exploration_window') or {}
        applied = window.get('status') != 'awaiting_selection' and any(entry.get('boundary_reselection') and entry.get('round') == snapshot['round']
                      for entry in lineage.get('anchor_history', []))
        if applied:
            return {'round': snapshot['round'], 'anchor': lineage['anchor'], 'already_applied': True}
        view = paths.ledger().view('campaign', snapshot)
        if not window:
            campaign.require_anchor_reselection(snapshot, view)
        path = _window_selection_path(paths, snapshot)
        shortlist = read_json(path)
        if shortlist is None:
            campaign.require_anchor_reselection(snapshot, view)
            shortlist = campaign.build_shortlist(snapshot, view, lineage_id=lineage_id, scope_node_ids=[])
            write_json(path, shortlist)
        if not shortlist['candidates']:
            raise campaign.CampaignError('no eligible window candidate; use human select_anchor or stop_research_in_depth')
        context_path = paths.root / 'reselection_contexts' / path.name
        context = read_json(context_path)
        if context is None:
            context = _anchor_context(paths, snapshot, view, lineage_id, shortlist)
            write_json(context_path, context)
        decision = _anchor_decision(paths, snapshot, view, lineage_id, shortlist, frozen_context=context)
        snapshot = campaign.reselect_anchor(snapshot, view, shortlist, decision)
        lineage = snapshot['lineages'][lineage_id]
        commit(paths, snapshot, 'anchor_reselected', {'lineage_id': lineage_id,
            'anchor': lineage['anchor'], 'shortlist': str(path), 'boundary_reselection': True})
        return {'round': snapshot['round'], 'anchor': lineage['anchor'], 'already_applied': False}


def _window_selection_path(paths, snapshot):
    """Where the current exploration window's selection shortlist is frozen."""
    lineage_id = snapshot['research_direction']['selected_lineage']
    window = snapshot['lineages'][lineage_id]['exploration_window']
    return paths.shortlists / f"round-{snapshot['round']:04d}-{lineage_id}-window-{window['window_id']:04d}-selection.json"


def _round_results(snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    results = []
    for ticket in snapshot["tickets"].values():
        node_id = ticket.get("node_id")
        if ticket.get("status") not in {"completed", "failed"} or not node_id:
            continue
        results.append(
            {
                "ticket_id": ticket["ticket_id"],
                "node_id": node_id,
                "lineage_id": ticket["lineage_id"],
                "seeds": ticket["seeds"],
                "completed_seeds": ticket.get("completed_seeds") or [],
            }
        )
    return results


def _active_layer(
    snapshot: Mapping[str, Any], lineage_id: str, view: Mapping[str, Any]
) -> dict[str, Any] | None:
    """The active Layer during Finetune, and null where no Blueprint governs the wave."""
    if snapshot["stage"] != "finetune":
        return None
    lineage = snapshot["lineages"][lineage_id]
    blueprint = campaign.finetune_blueprint(snapshot, view, lineage_id) or {}
    return {
        "layer_id": lineage.get("active_layer"),
        "layer_status": lineage.get("layer_status"),
        "research_questions": [
            question
            for layer in blueprint.get("workflow_layers", [])
            if layer.get("layer_id") == lineage.get("active_layer")
            for question in layer.get("research_questions", [])
        ],
    }


def human_command(paths: Paths, input_path: Path) -> dict[str, Any]:
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        action = read_json(input_path)
        if not isinstance(action, dict):
            raise ProtocolError(f"{input_path} is not a human-action object")
        view = (paths.ledger().view('campaign', snapshot)
                if action.get('action') in {'select_anchor', 'select_finetune_node'} else None)
        snapshot = campaign.apply_human_action(snapshot, action, evidence_view=view)
        # The audit log is where a human action is kept in full. The snapshot
        # every agent can read keeps only the fact that one happened.
        append_jsonl(paths.human_actions, {**dict(action), "applied_at": utc_now()})
        commit(paths, snapshot, f"human_{action['action']}", {"author": action.get("author")})
        return {
            "action": action["action"],
            "campaign_status": snapshot["campaign_status"],
            "stage": snapshot["stage"],
            "research_direction": snapshot.get("research_direction"),
            "finetune": snapshot.get("finetune"),
            "nominated_node": snapshot.get("nominated_node"),
        }


def dossiers_command(paths: Paths) -> dict[str, Any]:
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        ledger = paths.ledger()
        written = []
        comparison = []
        for lineage_id, lineage in sorted(snapshot["lineages"].items()):
            if lineage["state"] not in {*campaign.SELECTABLE_LINEAGE_STATES, "frozen_not_selected",
                                        "research_in_depth"}:
                continue
            dossier = ledger.dossier(lineage_id, snapshot)
            comparison.append(
                {
                    "lineage_id": lineage_id,
                    "best_anchor": dossier["best_anchor"],
                    "macro_mean": (dossier["aggregate_score"] or {}).get("macro_mean"),
                    "retained_mechanism_count": dossier["retained_mechanism_count"],
                    "source_complexity": dossier["source_complexity"],
                }
            )
            written.append((lineage_id, dossier))
        for lineage_id, dossier in written:
            dossier["cross_lineage_comparison"] = comparison
            write_json(paths.dossiers / f"{lineage_id}.json", dossier)
        return {"dossiers": [lineage_id for lineage_id, _ in written], "comparison": comparison}


def confirm_command(paths: Paths) -> dict[str, Any]:
    with campaign_lock(paths):
        snapshot = load_snapshot(paths)
        if snapshot["campaign_status"] != "complete":
            raise ProtocolError("hidden confirmation is not finished")
        report = paths.ledger().confirmation_report(snapshot)
        write_json(paths.confirmation, report)
        return report


# --------------------------------------------------------------------------
# Backfill
# --------------------------------------------------------------------------

#: What one backfill request asks for, and the schema each answer is held to.
BACKFILL_PAYLOADS = {
    "approach": "intent_approach",
    "finding_summary": "finding_summary",
}


def _backfill_missing(node: Mapping[str, Any]) -> list[str]:
    """Which reader-facing artifacts this node record does not yet carry."""
    activation = node.get("activation_evidence") or {}
    missing = []
    if not (node.get("research_intent") or {}).get("approach"):
        missing.append("approach")
    if not activation.get("finding_summary"):
        missing.append("finding_summary")
    return missing


def backfill_brief_command(
    paths: Paths, node_id: str | None = None, output_dir: Path | None = None
) -> dict[str, Any]:
    """Write one request per Algorithm Node missing a reader-facing artifact.

    A campaign recorded before ``approach`` and ``finding_summary`` existed
    carries every fact those artifacts re-present, but not the artifacts. This
    builds the same brief the live roles receive, sourced from the published
    node directory instead of a live Execution Slot.

    Nothing here decides anything. The request carries only what the record
    already holds, so a backfilled artifact restates evidence and never adds a
    claim the campaign did not earn.
    """
    snapshot = load_snapshot(paths)
    settings = snapshot["settings"]
    ledger = paths.ledger()
    directory = Path(output_dir) if output_dir else paths.root / "backfill"
    written = []
    for path in sorted(ledger.nodes_dir.glob("n-*.json")):
        node = read_json(path)
        if not isinstance(node, dict):
            continue
        if node_id and node["node_id"] != node_id:
            continue
        missing = _backfill_missing(node)
        if not missing:
            continue
        target = str(node["node_id"])
        lineage = (snapshot.get("lineages") or {}).get(str(node.get("lineage_id")), {})
        seed_dirs = handoffs.accepted_seed_dirs(paths, target, settings["confirmation_seeds"])
        digest = molecules.node_digest(seed_dirs, tasks=list(settings["task_ids"]))
        request = {
            "kind": "backfill",
            "node_id": target,
            "missing": missing,
            "payload_kinds": {name: BACKFILL_PAYLOADS[name] for name in missing},
            "context": {
                "node_id": target,
                "task_ids": list(settings["task_ids"]),
                "method_proposal": lineage.get("method_proposal"),
                "research_intent": node.get("research_intent"),
                "activation_evidence": node.get("activation_evidence"),
                "mechanism_result": node.get("mechanism_result"),
                "anchor_eligibility": node.get("anchor_eligibility"),
                "execution_status": node.get("execution_status"),
                "aggregate_score": node.get("aggregate_score"),
                "role": node.get("role"),
                "stage": node.get("stage"),
                "lineage_id": node.get("lineage_id"),
                "objective_response": molecules.objective_readings(digest),
                "citation_trajectory_paths": handoffs.trajectories(seed_dirs),
            },
            "artifacts": {
                "node_dir": str(paths.run / "nodes" / target),
                "trajectories": sorted(
                    str(item)
                    for seed_dir in seed_dirs
                    for item in (seed_dir / "trajectories").glob("*.jsonl")
                ),
                "source": str(paths.run / "nodes" / target / "optimize.py"),
            },
            "response_path": str(directory / f"{target}.response.json"),
            "requested_at": utc_now(),
        }
        request_path = directory / f"{target}.request.json"
        write_json(request_path, request)
        written.append({"node_id": target, "missing": missing, "request": str(request_path)})
    return {"requests": written, "directory": str(directory), "count": len(written)}


def backfill_apply_command(
    paths: Paths, node_id: str | None = None, output_dir: Path | None = None
) -> dict[str, Any]:
    """Validate the backfill answers and fold them into the recorded evidence.

    Every answer is held to the same schema the live role would face, and an
    answer that fails is refused outright rather than partially applied.
    """
    snapshot = load_snapshot(paths)
    settings = snapshot["settings"]
    ledger = paths.ledger()
    directory = Path(output_dir) if output_dir else paths.root / "backfill"
    applied = []
    for request_path in sorted(directory.glob("n-*.request.json")):
        request = read_json(request_path)
        if not isinstance(request, dict):
            continue
        target = str(request["node_id"])
        if node_id and target != node_id:
            continue
        answer = read_json(Path(request["response_path"]))
        if not isinstance(answer, dict):
            continue
        node = ledger._require_node(target)
        changed = []

        if "approach" in answer:
            node["research_intent"]["approach"] = validate_payload(
                "intent_approach", dict(answer["approach"]), label=f"{target} approach"
            )
            validate_payload(
                "research_intent", node["research_intent"], label=f"{target} research intent"
            )
            changed.append("approach")

        if "finding_summary" in answer:
            activation = node.get("activation_evidence")
            if not isinstance(activation, dict):
                raise ProtocolError(
                    f"node {target} carries no activation evidence, so it has no finding "
                    "to summarise; a node without an Analyze report is not backfilled"
                )
            activation["finding_summary"] = validate_payload(
                "finding_summary",
                dict(answer["finding_summary"]),
                label=f"{target} finding summary",
            )
            changed.append("finding_summary")

        if not changed:
            continue
        validate_payload("algorithm_node", node, label=f"node {target}")
        evidence.write_evidence(ledger.nodes_dir / f"{target}.json", node)
        _refresh_observation(ledger, target, node)
        applied.append({"node_id": target, "applied": changed})
    return {"applied": applied, "count": len(applied)}


def _refresh_observation(
    ledger: evidence.Ledger, node_id: str, node: Mapping[str, Any]
) -> None:
    """Carry a backfilled artifact into the immutable Curate observation.

    The observation is immutable in what it *claims*: its mechanism result,
    scores, and eligibility are untouched. These fields re-present evidence the
    observation already carries, so refreshing them adds no claim.
    """
    path = ledger.observations_dir / f"{node_id}.json"
    observation = read_json(path)
    if not isinstance(observation, dict):
        return
    activation = node.get("activation_evidence") or {}
    observation["finding_summary"] = activation.get("finding_summary")
    observation["research_intent"] = node["research_intent"]
    observation["activation_evidence"] = node.get("activation_evidence")
    validate_payload("curate_observation", observation, label=f"{node_id} observation")
    evidence.write_evidence(path, observation)


def status_command(paths: Paths) -> dict[str, Any]:
    snapshot = load_snapshot(paths)
    view = paths.ledger().view("campaign", snapshot)
    return {
        "run_tag": paths.run_tag,
        "stage": snapshot["stage"],
        "campaign_status": snapshot["campaign_status"],
        "round": snapshot["round"],
        "execution_slot_count": snapshot["settings"]["execution_slot_count"],
        "slurm_allocation": snapshot.get("slurm_allocation"),
        "profile_epoch": snapshot.get("profile_epoch"),
        "finetune": snapshot.get("finetune"),
        "nominated_node": snapshot.get("nominated_node"),
        "nodes": len(view["nodes"]),
        "clusters": len(view["clusters"]),
        "lineages": {
            lineage_id: {
                "state": lineage["state"],
                "anchor": lineage["anchor"],
                "children_used": lineage["children_used"],
                "children_remaining": campaign.children_remaining(snapshot, lineage),
                "active_layer": lineage["active_layer"],
                "anchor_exploration": campaign.research_anchor_context(snapshot, view, lineage_id)
                    if snapshot['stage'] == 'research_in_depth' and lineage['state'] == 'research_in_depth' else None,
            }
            for lineage_id, lineage in sorted(snapshot["lineages"].items())
        },
        "pending_anchor_selection": sorted(snapshot.get("pending_anchor_selection") or {}),
        "pending_bindings": pending_bindings(paths, snapshot),
        "pending_transactions": pending_transactions(paths, snapshot),
        "saturation_notice": snapshot.get("saturation_notice"),
    }


# --------------------------------------------------------------------------
# Unified advance
# --------------------------------------------------------------------------


def advance_command(paths: Paths, max_steps: int = loop.STEP_LIMIT) -> dict[str, Any]:
    """Perform every deterministic step that is ready, then return the outer work (see ``policy_core.loop``)."""
    return loop.advance(AdvancePort(paths), max_steps)


#: The bind command for each per-ticket role and phase.
_BIND = {('idea', 'assess'): bind_idea_command, ('blueprint', 'assess'): bind_blueprint_command,
         **{(role, 'implement'): bind_implement_command for role in set(INTENT_ROLE.values())}}


class AdvancePort:
    """``loop.Port`` for one campaign: the functions the subcommands run."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths

    def snapshot(self):
        return load_snapshot(self.paths)

    @functools.cached_property
    def allocation(self):
        return execution.slurm_allocation()

    def resources_changed(self, snapshot):
        return self.allocation is not None and (
            snapshot.get('slurm_allocation') != self.allocation
            or snapshot['settings']['assigned_gpu_ids'] != self.allocation['assigned_gpu_ids'])

    def sync_resources(self):
        return sync_resources_command(self.paths, self.allocation)

    def transactions(self, snapshot):
        return pending_transactions(self.paths, snapshot)

    def bindings(self, snapshot):
        return pending_bindings(self.paths, snapshot)

    def bound(self, ticket_id, role, phase, fingerprint):
        if phase == 'implement':
            journal = read_json(self.paths.root / 'implement_bindings' / f'{ticket_id}.json') or {}
            return journal.get('fingerprint') == fingerprint
        names = {'idea': ['method_proposal'], 'blueprint': ['layer_blueprint']}.get(role) or (
            ['implementation_record'] if phase == 'apply' else ['research_intent', 'plan_obstacle'])
        for name in names:
            handoff = HANDOFFS[name]
            record = handoffs.BindingJournal(self.paths.root / handoff.journal, ticket_id, handoff.payload_key).record
            if record and record.get('input_hash') == fingerprint:
                return True
        return False

    def selection_path(self, snapshot):
        return _window_selection_path(self.paths, snapshot)

    def plan(self):
        return plan_command(self.paths)

    def close_round(self):
        return close_round_command(self.paths)

    def publish_site(self, result):
        # advance hands the republication back as background work instead of waiting on it.
        work = None if result.get('already_closed') else site_publication.background_work(self.paths.repo)
        return {**result, 'background': [work]} if work else result

    def reselect_anchor(self):
        return reselect_anchor_command(self.paths)

    def dossiers(self):
        return dossiers_command(self.paths)

    def confirm(self):
        return confirm_command(self.paths)

    def reserve(self, slot):
        return next_command(self.paths, slot)

    def bind(self, ticket_id, role, phase, response):
        bind = _BIND.get((role, phase)) or (bind_implementation_command if phase == 'apply' else bind_intent_command)
        return bind(self.paths, ticket_id, response)

    def replay(self, binding):
        """Finish a journaled binding from the response its journal froze."""
        handoff = HANDOFFS[binding['handoff']]
        record = handoffs.BindingJournal(self.paths.root / handoff.journal, binding['ticket_id'], handoff.payload_key).record
        replay = self.paths.root / 'binding_replays' / f"{binding['handoff']}-{binding['ticket_id']}.json"
        write_json(replay, record['response'])
        return bind_handoff(self.paths, binding['handoff'], binding['ticket_id'], replay)

    def brief(self, slot, role):
        return brief_command(self.paths, slot, role)

    def curations(self, snapshot):
        """Each recorded research node's node-mode Curate attempt, written on first need."""
        found, view = [], None
        for ticket in ([] if 'hypothesis_tree' in snapshot else knowledge_campaign.due(self.paths.root, snapshot)):
            current = knowledge_campaign.open_attempt(self.paths.root, ticket['ticket_id'])
            if current is None:
                view = view or self.paths.ledger().view('campaign', snapshot)
                current = knowledge_campaign.open_request(self.paths.root, snapshot, view, ticket)
            found.append({'ticket_id': ticket['ticket_id'], 'request_path': current['request_path'],
                          'response_path': current['response_path'], 'note': current.get('note'),
                          'answered': Path(current['response_path']).is_file()})
        return found

    def curate(self, ticket_id):
        with campaign_lock(self.paths):
            snapshot = load_snapshot(self.paths)
            view = self.paths.ledger().view('campaign', snapshot)
            return knowledge_campaign.accept(self.paths.root, snapshot, view, snapshot['tickets'][ticket_id])

    def check_report(self, snapshot, ticket, role, report):
        reservation = handoffs.reservation(self.paths, snapshot, int(ticket['slot']))
        reused = reused_node(ticket)
        intent = ticket.get('research_intent') or (
            read_json(self.paths.root / 'nodes' / f'{reused}.json') or {}).get('research_intent')
        return check_post_run_report(self.paths, snapshot, ticket, role, report,
                                     _slot_node_id(self.paths, reservation), intent)


# --------------------------------------------------------------------------
# Operational report
# --------------------------------------------------------------------------


def _write_report(
    paths: Paths,
    snapshot: Mapping[str, Any],
    view: Mapping[str, Any],
    results: Sequence[Mapping[str, Any]],
    curate: Mapping[str, Any] | None,
    shortlists: Mapping[str, Any],
    output_dir: Path | None = None,
) -> Path:
    """Answer the twelve questions every wave or round report must answer."""
    destination = Path(output_dir) if output_dir else paths.reports
    round_number = int(snapshot["round"])
    nodes = [view["nodes"][str(item["node_id"])] for item in results if str(item["node_id"]) in view["nodes"]]
    settings = snapshot["settings"]
    report = {
        "run_tag": paths.run_tag,
        "round": round_number,
        "stage": snapshot["stage"],
        "campaign_status": snapshot["campaign_status"],
        "nodes_and_replicas": [
            {
                "node_id": node["node_id"],
                "lineage_id": node["lineage_id"],
                "seeds": node.get("evaluations"),
                "macro_mean": (node.get("aggregate_score") or {}).get("macro_mean"),
                "macro_std": (node.get("aggregate_score") or {}).get("macro_std"),
            }
            for node in nodes
        ],
        "mechanisms_activated": [
            node["node_id"] for node in nodes if node.get("mechanism_result") == "confirmed"
        ],
        "knowledge_only": [
            node["node_id"]
            for node in nodes
            if node.get("mechanism_result") == "confirmed"
            and node.get("anchor_eligibility") in {"rejected", "inconclusive"}
        ],
        "refuted": [node["node_id"] for node in nodes if node.get("mechanism_result") == "refuted"],
        "inconclusive": [
            node["node_id"] for node in nodes if node.get("mechanism_result") == "inconclusive"
        ],
        "shortlist_eligible": {
            lineage_id: shortlist.get("candidates", [])
            for lineage_id, shortlist in shortlists.items()
        },
        "anchor_decisions": {
            lineage_id: (snapshot["lineages"][lineage_id]["anchor_history"] or [])[-1:]
            for lineage_id in shortlists
        },
        "anchor_exploration": {
            lineage_id: campaign.research_anchor_context(snapshot, view, lineage_id)
            for lineage_id in shortlists if snapshot['stage'] == 'research_in_depth'
        },
        "curate_findings": (curate or {}).get("cluster_updates", []),
        "ablations": [node["node_id"] for node in nodes if node.get("role") == "ablation"],
        "complexity": {
            node["node_id"]: {
                "source_complexity": node.get("source_complexity"),
                "retained_mechanisms": len(node.get("retained_mechanisms") or []),
            }
            for node in nodes
        },
        "round_injection": snapshot.get("active_injection"),
        "human_guidance": {
            "selected_lineage": (snapshot.get("research_direction") or {}).get("selected_lineage"),
            "selection_rationale_recorded": bool(snapshot.get("selection_rationale")),
        },
        "slot_allocation": snapshot.get("slot_reservations"),
        "profile": {
            "suggestion_batch_size": (snapshot.get("active_plan") or {}).get("suggestion_batch_size"),
            "task_timeout_seconds": (snapshot.get("active_plan") or {}).get("task_timeout_seconds"),
            "node_timeout_seconds": (snapshot.get("active_plan") or {}).get("node_timeout_seconds"),
            "oracle_budget_per_task": settings["oracle_budget_per_task"],
        },
        "budgets_remaining": {
            lineage_id: {
                "children": campaign.children_remaining(snapshot, lineage),
                "state": lineage["state"],
            }
            for lineage_id, lineage in sorted(snapshot["lineages"].items())
            if lineage["state"] not in {"nonviable", "discovery_screened"}
        },
        "labels": {
            "search_mean_leader": {
                lineage_id: shortlist.get("mean_leader") for lineage_id, shortlist in shortlists.items()
            },
            "current_anchor": {
                lineage_id: lineage["anchor"]
                for lineage_id, lineage in sorted(snapshot["lineages"].items())
                if lineage.get("anchor")
            },
            "human_selected_lineage": (snapshot.get("research_direction") or {}).get(
                "selected_lineage"
            ),
            "human_nominated_final_node": snapshot.get("nominated_node"),
            "confirmation_result": read_json(paths.confirmation),
        },
        "generated_at": utc_now(),
    }
    path = destination / f"round-{round_number:04d}.json"
    write_json(path, report)
    return path


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Each subcommand carries its handler, ``run(paths, args)``, next to its arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    subparsers = parser.add_subparsers(dest="command", required=True)

    def command(name: str, run: Any, help: str) -> argparse.ArgumentParser:
        sub = subparsers.add_parser(name, help=help)
        sub.add_argument("--run-tag", required=True)
        sub.set_defaults(run=run)
        return sub

    command("init", lambda p, a: init_command(p, a.settings),
            "validate and freeze the campaign settings artifact"
            ).add_argument("--settings", required=True, type=Path)
    command('hypotheses', lambda p, a: hypotheses_command(p, a.id),
            'read the hypothesis frontier or one path with its history').add_argument('--id')
    adoption = command('adopt-hypotheses', lambda p, a: adopt_hypotheses_command(
        p, apply=a.apply, mapping=a.mapping), 'preview or commit hypothesis adoption at a settled boundary')
    adoption.add_argument('--apply', action='store_true')
    adoption.add_argument('--mapping', type=Path, help='optional historical insight ID to hypothesis ID JSON object')
    command("sync", lambda p, a: sync_command(p), "reconcile slots and durable state after a restart")
    command("advance", lambda p, a: advance_command(p, a.max_steps),
            "the normal way to run a campaign: perform every ready deterministic "
            "step and return the agent, slot or human work to do next"
            ).add_argument("--max-steps", type=int, default=loop.STEP_LIMIT)
    command("plan", lambda p, a: plan_command(p),
            "freeze the next work plan for the current boundary (advance runs this)")
    command("execution-started", lambda p, a: execution_started_command(p, a.ticket),
            "record the first execution attempt for cancellation accounting"
            ).add_argument("--ticket", required=True)
    command("next", lambda p, a: next_command(p, a.slot),
            "reserve the next ticket for one Execution Slot (advance runs this)"
            ).add_argument("--slot", required=True, type=int)
    briefing = command("brief", lambda p, a: brief_command(p, a.slot, a.role),
                       "write the brief one per-ticket subagent reads (advance runs this)")
    briefing.add_argument("--slot", required=True, type=int)
    briefing.add_argument("--role", choices=sorted(agents.ROLE_PAYLOADS))
    lookup = command("task-input", lambda p, a: task_inputs.lookup(
        p.root, a.ref, a.fields, keys=a.keys), "list or read fields of a pinned research task")
    lookup.add_argument("--ref", required=True, help="the task spec's versioned reference")
    lookup.add_argument("--keys", action="store_true", help="list object keys or an array's length")
    lookup.add_argument("fields", nargs="*", help="JSON Pointers such as /focus/method_proposal")
    command("assemble", lambda p, a: assemble_command(p, a.slot),
            "build one slot's completed result from its replicas"
            ).add_argument("--slot", required=True, type=int)
    for name, run, help_text in (
        ("bind-idea", bind_idea_command, "attach a method proposal to a Discovery lineage"),
        ("bind-intent", bind_intent_command, "attach a pre-registered Research Intent to a ticket"),
        ("bind-blueprint", bind_blueprint_command, "attach the Layer Blueprint of the node Finetune refines"),
        ("bind-implementation", bind_implementation_command, "attach a verified implementation record after apply"),
        ("bind-implement", bind_implement_command, "attach a single-phase implement response: intent, then implementation record"),
        ("record", record_command, "record one completed ticket, its replicas, and its analysis"),
    ):
        sub = command(name, lambda p, a, run=run: run(p, a.ticket, a.input), help_text)
        sub.add_argument("--ticket", required=True)
        sub.add_argument("--input", required=True, type=Path)
    command("close-round", lambda p, a: _publish_site_after_close(p, close_round_command(p)),
            "close the wave or round and select the next Anchor (advance runs this)")
    repair = command("repair-close-review", lambda p, a: repair_close_review_command(p, a.round, a.reason),
                     "repair proven mutable research source pins without rewriting a saved close")
    repair.add_argument("--round", required=True, type=int)
    repair.add_argument("--reason", required=True)
    command("reselect-anchor", lambda p, a: reselect_anchor_command(p),
            "select the formal Anchor at an ended exploration-window boundary (advance runs this)")
    command("human", lambda p, a: human_command(p, a.input),
            "apply one human-only campaign action").add_argument("--input", required=True, type=Path)
    command("dossiers", lambda p, a: dossiers_command(p),
            "write the read-only human-gate lineage dossiers (advance runs this)")
    command("confirm", lambda p, a: confirm_command(p),
            "publish the hidden confirmation report (advance runs this)")
    for name, run, help_text in (
        ("backfill-brief", backfill_brief_command, "write one request per node missing a reader-facing artifact"),
        ("backfill-apply", backfill_apply_command, "validate the backfill answers and fold them into the evidence"),
    ):
        sub = command(name, lambda p, a, run=run: run(p, a.node_id, a.output_dir), help_text)
        sub.add_argument("--node-id")
        sub.add_argument("--output-dir", type=Path)
    command("status", lambda p, a: status_command(p), "print the current campaign state")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        payload = args.run(Paths(args.repo.resolve(), args.run_tag), args)
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        return 0
    except agents.PendingAgentDecision as exc:
        parser.exit(3, f"graph_policy: {exc}\n")
    except (ProtocolError, OSError, ValueError) as exc:
        parser.exit(1, f"graph_policy: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
