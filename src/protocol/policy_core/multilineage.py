"""Campaign-wide Parent selection on the frozen Discovery evaluation profile."""
from collections import Counter

from . import ProtocolError, validate_payload
from .evidence import macro_mean


MODE = 'explore_exploit'
SEARCH = 'multi_lineage_search'
DEFAULT_PARENT_ROUNDS = 3


def enabled(snapshot):
    """Read the workflow frozen at launch. Unmarked historical runs use staged search."""
    return snapshot['settings'].get('search_workflow') == MODE


def frontier(snapshot, view):
    """Purpose: Describe measured Parents across all code lineages at a closed round.

    Input: The campaign snapshot and its Search-only ledger view.
    Output: Node cards, including used opportunities and the move from the last Parent.
    """
    history = snapshot['hypothesis_tree'].get('search_rounds', [])
    used = Counter(entry['parent_node_id'] for entry in history)
    last = history[-1] if history else None
    limit = snapshot['settings']['max_parent_rounds']
    cards = {}
    for nid, node in view['nodes'].items():
        lineage = node['lineage_id']
        if (lineage not in snapshot['lineages'] or node.get('execution_status') != 'ok'
                or not node.get('aggregate_score', {}).get('complete') or not node.get('receipts_valid')
                or macro_mean(node) is None or not node.get('mechanism_result')):
            continue
        if not last:
            move = 'open'
        elif lineage != last['lineage_id']:
            move = 'switch_lineage'
        elif node.get('parent_id') == last['parent_node_id']:
            move = 'deepen'
        else:
            move = 'revisit'
        cards[nid] = {'lineage_id': lineage, 'parent_id': node.get('parent_id'),
                      'mean': macro_mean(node), 'mechanism_result': node['mechanism_result'],
                      'mechanism_signature': node.get('mechanism_signature'),
                      'hypothesis_ids': (node.get('research_intent') or {}).get('hypothesis_ids', []),
                      'rounds_used': used[nid], 'rounds_remaining': max(0, limit - used[nid]),
                      'move': move}
    return cards


def select(snapshot, view, decision):
    """Purpose: Admit one Parent and one distinct research question per execution slot.

    Input: Frozen campaign, ledger view and the Search Policy response.
    Output: Validated round decision with the Parent's lineage and navigation history.
    """
    validate_payload('parent_selection', decision, label='Parent selection')
    nid = decision['parent_node_id']
    parent = frontier(snapshot, view).get(nid)
    if not parent or not parent['rounds_remaining']:
        raise ProtocolError('choose a measured Parent with remaining rounds')
    positions = decision['positions']
    if len(positions) != snapshot['settings']['execution_slot_count']:
        raise ProtocolError('plan one sibling question per execution slot')
    if len({' '.join(p['question'].casefold().split()) for p in positions}) != len(positions):
        raise ProtocolError('each sibling needs a distinct question')
    if set(decision['source_node_ids']) - view['nodes'].keys():
        raise ProtocolError('Parent selection cites unknown experiment evidence')
    claims = snapshot['hypothesis_tree']['nodes']
    for position in positions:
        ids = position['hypothesis_ids']
        if (len(set(ids)) != len(ids) or 'root' in ids or set(ids) - claims.keys()
                or not any(claims[h]['lineage_id'] == parent['lineage_id'] for h in ids)):
            raise ProtocolError('each sibling needs distinct existing claims, including one in its lineage')
    return {**decision, 'lineage_id': parent['lineage_id'], 'move': parent['move']}


def register(snapshot, work_plan):
    """Purpose: Charge the actual Parent when its round is durably admitted.

    Input: Writable snapshot and a new, validated, round-numbered work plan.
    Output: One history entry tying the selected questions to their executable tickets.
    """
    decision = work_plan['parent_selection']
    parent = decision['parent_node_id']
    tickets = work_plan['tickets']
    if (len(tickets) != snapshot['settings']['execution_slot_count']
            or any(t['kind'] != 'improve' or t['parent_node_id'] != parent for t in tickets)):
        raise ProtocolError('every slot must modify the selected Parent')
    history = snapshot['hypothesis_tree'].setdefault('search_rounds', [])
    if sum(r['parent_node_id'] == parent for r in history) >= snapshot['settings']['max_parent_rounds']:
        raise ProtocolError('Parent has exhausted its modification rounds')
    history.append({**decision, 'round': work_plan['round'], 'move': work_plan['parent_move'],
                    'lineage_id': tickets[0]['lineage_id'], 'ticket_ids': [t['ticket_id'] for t in tickets]})
