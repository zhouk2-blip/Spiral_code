#!/usr/bin/env python3
"""Validate slot ownership and persist execution facts without evaluator results."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.protocol import graph_policy as gp
from src.candidate import candidate_snapshot
from src.protocol.policy_core import ProtocolError, canonical_hash, read_json, utc_now, write_json
from src.protocol.policy_core import campaign, handoffs, loop, paper_baseline
from src.evaluator.evaluation_contract import EvaluationContractError, validate_candidate_evaluation_payload


def inspect_slot(repo, run_tag, slot, *, seed=None, exit_code=None, ticket_id=None, ready=False, changes=False,
                 seal=False):
    """Purpose: Validate slot ownership and atomically admit a formal Candidate.

    Input: Repository, campaign, slot and requested checks or execution receipt.
    Output: A checked reservation or persisted receipt. A formal launch also seals its bundle.
    """
    paths = gp.Paths(repo.resolve(), run_tag)
    with gp.campaign_lock(paths):
        snapshot = gp.load_snapshot(paths)
        reserved = handoffs.reservation(paths, snapshot, slot)
        reserved['framework_ref'] = snapshot.get('framework_commit', 'agent/root')
        ticket = snapshot['tickets'][reserved['ticket']['ticket_id']]
        if ticket_id is not None and ticket['ticket_id'] != ticket_id:
            raise ProtocolError('late execution receipt belongs to an earlier slot ticket')
        if seed is not None and seed not in ticket['seeds']:
            raise ProtocolError('seed is outside the frozen ticket panel')
        if (ready or seal) and ticket['kind'] in gp.INTENT_ROLE and not ticket.get('research_intent'):
            raise ProtocolError('bind the Research Intent before evaluating this ticket')
        if changes or seal:
            # The last check before sealing: actual Candidate files, same rule as binding.
            gp.check_candidate_changes(paths, snapshot, ticket, ticket.get('research_intent'))
            gp.check_implementation_ready(paths, ticket,
                required='hypothesis_tree' in snapshot and ticket['kind'] in gp.INTENT_ROLE)
            gp.check_preparation_inputs(paths, snapshot, ticket)
        if seal:
            candidate_snapshot.seal(paths.worktree(slot), reserved['stage_profile']['stage'], repo / '.candidate-assets')
            reserved['run_paper_baseline'] = False
            if ticket.get('objective') == campaign.DRAFT_ROOT_OBJECTIVE and ticket['kind'] in {'draft', 'recovery'}:
                parent = ticket.get('parent_node_id')
                inherited = paths.run / 'nodes' / parent / 'paper-baseline/candidate' if parent else None
                proposal = snapshot['lineages'][ticket['lineage_id']]['method_proposal']
                plan = paper_baseline.freeze(paths.worktree(slot), proposal, reserved['stage_profile'],
                                             ticket['seeds'][0], inherited=inherited)
                reserved['run_paper_baseline'] = plan['status'] == 'ready'
        if exit_code is None:
            return reserved
        if seed is None or not 0 <= exit_code <= 255:
            raise ProtocolError('execution receipt requires a seed and a process exit code')
        directory = handoffs.staging(paths, ticket) / f'seed-{seed}'
        try:
            summary = read_json(directory / 'summary.json')
        except ProtocolError as exc:
            if not isinstance(exc.__cause__, json.JSONDecodeError):
                raise
            summary = None
        status = 'retryable' if exit_code in (124, 137, 143) else 'buggy'
        if summary is None and (directory / 'summary.json').exists():
            status = 'retryable'
        if summary is not None:
            try:
                validate_candidate_evaluation_payload(summary)
                if summary['seed'] != seed:
                    raise ProtocolError('summary seed differs from the reserved seed')
                status = summary['status'] if exit_code == 0 else 'retryable'
            except EvaluationContractError:
                status = 'retryable'
        receipt = {'run_tag': run_tag, 'ticket_id': ticket['ticket_id'], 'slot': slot, 'seed': seed,
                   'profile_hash': canonical_hash(reserved['stage_profile']), 'exit_code': exit_code,
                   'status': status, 'observed_at': utc_now()}
        previous = read_json(directory / 'execution.json')
        if previous:
            if any(previous.get(k) != v for k, v in receipt.items() if k != 'observed_at'):
                raise ProtocolError('conflicting exit receipt for the same ticket seed')
            receipt = previous
        write_json(directory / 'execution.json', receipt)
        (directory / 'parsed.env').write_text(f'status={status}\nseed={seed}\nexit={exit_code}\n')
        # Seeds that share the slot's lease finish one after another: the state
        # keeps naming the ones still running, so none of them is due again.
        state_file = paths.slots / f'slot-{slot}.state'
        current = state_file.read_text(encoding='utf-8').strip() if state_file.is_file() else None
        remaining = [value for value in loop.running_seeds(current) if value != seed]
        state_file.write_text((loop.running_state(remaining) if remaining else f'parsed seed={seed}') + '\n')
        return receipt


def field(payload, path):
    """One dotted field of the checked reservation.

    A plain path must exist. ``a|b`` takes the first alternative that is set and
    may resolve to nothing, printed as an empty line.
    """
    alternatives = path.split('|')
    for alternative in alternatives:
        value = payload
        for key in alternative.split('.'):
            if not isinstance(value, dict) or key not in value:
                if len(alternatives) == 1:
                    raise ProtocolError(f'slot reservation has no {path}')
                value = None
                break
            value = value[key]
        if value not in (None, ''):
            return value
    if len(alternatives) == 1:
        raise ProtocolError(f'slot reservation has no {path}')
    return ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['check', 'parse'])
    parser.add_argument('--repo', type=Path, default=REPO)
    parser.add_argument('--run-tag', required=True)
    parser.add_argument('--slot', type=int, required=True)
    parser.add_argument('--seed', type=int)
    parser.add_argument('--exit-code', type=int)
    parser.add_argument('--ticket')
    parser.add_argument('--ready', action='store_true', help='Require the intent before launching evaluation.')
    parser.add_argument('--changes', action='store_true',
                        help='Check introduced models/dependencies against the code Parent before sealing.')
    parser.add_argument('--seal', action='store_true', help='Verify and seal the Candidate under the campaign lock.')
    parser.add_argument('--fields', nargs='+', metavar='KEY',
                        help='Print these dotted fields of the checked reservation, one per line.')
    args = parser.parse_args()
    if args.command == 'parse' and args.exit_code is None:
        parser.error('parse requires --exit-code')
    result = inspect_slot(args.repo, args.run_tag, args.slot, seed=args.seed,
                          exit_code=args.exit_code if args.command == 'parse' else None,
                          ticket_id=args.ticket, ready=args.ready, changes=args.changes, seal=args.seal)
    if args.fields:
        print('\n'.join(str(field(result, path)) for path in args.fields))
    else:
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ProtocolError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
