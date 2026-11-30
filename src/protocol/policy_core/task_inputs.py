"""Small role dispatches and field lookup in the exact request saved for a role."""
from __future__ import annotations

import re
from pathlib import Path

from . import ProtocolError, agent_outputs, output_example, read_json


def task_spec(policy: Path, path: Path, request: dict) -> dict:
    """Purpose: Give a role just enough information to locate its work.

    Input: The campaign policy directory, immutable request path and role-visible request.
    Output: Identifiers and paths to pass directly to the research subagent.
    """
    context = request['context']
    ticket = request.get('ticket') or context.get('ticket') or {}
    focus = request.get('focus', {})
    spec = {
        'role': request['role'], 'run_tag': policy.parent.name,
        'ref': path.relative_to(policy).as_posix(), 'response_path': request['response_path'],
        'output_schema': request.get('output_schema'), 'payload_kind': request['payload_kind'], 'phase': request.get('phase'), 'mode': context.get('mode'),
        'ticket_id': ticket.get('ticket_id'), 'round': ticket.get('round', context.get('round')),
        'lineage_id': focus.get('lineage_id') or context.get('selected_lineage'),
        'parent_node_id': ticket.get('parent_node_id'), 'node_id': context.get('node_id'),
    }
    if request['role'] in ('draft', 'improve', 'debug'):
        spec['worktree'] = focus.get('artifacts', {}).get('worktree')
    if request.get('alternative_payload_kinds'):
        spec['alternative_payload_kinds'] = request['alternative_payload_kinds']
    return {key: value for key, value in spec.items() if value is not None}


def _field(request: dict, pointer: str):
    """Read a field from a saved request by JSON Pointer, preserving its JSON type."""
    if not pointer.startswith('/'):
        raise ProtocolError(f'expected a field such as /context/hypotheses, got {pointer!r}')
    value = request
    for part in pointer[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r'0|[1-9][0-9]*', key) and int(key) < len(value):
            value = value[int(key)]
        else:
            raise ProtocolError(f'field does not exist in this request: {pointer}')
    return value


def lookup(policy: Path, ref: str, fields: list[str], *, keys: bool = False):
    """Purpose: Read the inputs from dispatch time, even after a slot is reused.

    Input: Campaign policy directory, relative task reference, JSON Pointers and lookup mode.
    Output: Top-level keys when no fields are given, or the requested fields or key lists.
    """
    relative = Path(ref)
    path = (policy / relative).resolve()
    if (relative.is_absolute() or not path.is_relative_to(policy.resolve())
            or '..' in relative.parts or path.parent.name != 'requests' or path.suffix != '.json'):
        raise ProtocolError('expected a versioned request reference from this campaign')
    # Ticket and round filenames end in their request hash. Legacy node Curate
    # requests instead have a distinct, write-once file per numbered attempt.
    if not (re.search(r'-(?:[0-9a-f]{12}|[0-9a-f]{16})$', path.stem)
            or re.fullmatch(r'curate-node-.+-[0-9]+', path.stem)):
        raise ProtocolError('expected a versioned request, not a mutable alias')
    request = read_json(path)
    if not isinstance(request, dict) or not {'role', 'context', 'response_path', 'payload_kind'} <= request.keys():
        raise ProtocolError(f'no role request at {ref}')
    if request['role'] == 'search_policy' and 'output_example' not in request:
        schema = agent_outputs.schema_name('search_policy', request['payload_kind'])
        request = {**request, 'output_schema': schema, 'output_example': output_example(schema, request["context"])}
    if not fields:
        return sorted(request)
    result = {}
    for pointer in fields:
        value = _field(request, pointer)
        if keys:
            if isinstance(value, dict):
                value = sorted(value)
            elif isinstance(value, list):
                value = {'length': len(value)}
            else:
                raise ProtocolError(f'cannot list keys of a scalar: {pointer}')
        result[pointer] = value
    return result
