"""Scientific relationships committed with the campaign snapshot.

Tickets, intent journals and catalog nodes own designs and execution evidence.
The tree links those identities to claims and preserves each attributed revision.
"""
from __future__ import annotations

from . import ProtocolError, canonical_hash, write_json
from . import anonymity, multilineage


def initialize(question):
    return {'nodes': {'root': node(None, None, question)}, 'accounts': {}, 'handoffs': {},
            'current_accounts': {}}


def node(parent_id, lineage, question):
    return {'parent_id': parent_id, 'question': question, 'lineage_id': lineage,
            'revisions': [], 'summaries': [], 'experiments': {}}


def ancestors(nodes, ident):
    while ident is not None:
        yield ident
        ident = nodes[ident]['parent_id']


def require_keys(row, keys, label):
    missing = [key for key in keys if not row.get(key)]
    if missing:
        raise ProtocolError(f"{label} requires {', '.join(missing)}")


def claim(tree, value, lineage, provenance, known_nodes, *, revise=False):
    nodes = tree['nodes']
    ident, parent = value['id'], value['parent_id']
    old = nodes.get(ident)
    if parent not in nodes or nodes[parent]['lineage_id'] not in (None, lineage):
        raise ProtocolError('hypothesis primary parent must exist within its direction')
    if old and (old['lineage_id'] != lineage or old['parent_id'] != parent):
        raise ProtocolError('hypothesis identity already belongs to a different path')
    if old and not revise and (not old['revisions'] or old['revisions'][-1]['claim'] != value):
        raise ProtocolError('only method research may revise an existing scientific claim')
    if set(value['source_node_ids']) - set(known_nodes):
        raise ProtocolError('hypothesis cites unknown experiment evidence')
    for edge in value['relations']:
        if edge['target_id'] == ident or edge['target_id'] not in nodes:
            raise ProtocolError('hypothesis relation needs another existing hypothesis')
    if not old:
        old = nodes[ident] = node(parent, lineage, value['question'])
    if not old['revisions'] or old['revisions'][-1]['claim'] != value:
        old['question'] = value['question']
        old['revisions'].append({'claim': value, 'provenance': provenance})


def register_idea(snapshot, ticket, proposal, known):
    """Purpose: Bind one Discovery direction against the latest portfolio.

    Input: Locked campaign snapshot, Draft ticket, validated proposal and known evidence.
    Output: The initial claim and its ticket association in the snapshot.
    """
    tree = snapshot['hypothesis_tree']
    value = proposal['initial_hypothesis']
    if value['parent_id'] != 'root' or value['id'] in tree['nodes']:
        raise ProtocolError('Idea opens a distinct direction under the campaign root')
    # Check literal repeats against committed state even when replaying an older dispatch contract.
    def design_key(method):
        refs = method.get('references') or [{}]
        source = refs[0].get('url') or refs[0].get('citation')
        return source, ' '.join(method.get('first_design', '').split())

    proposed = design_key(proposal)
    for lid, lineage in snapshot['lineages'].items():
        other = lineage.get('method_proposal')
        if lid == ticket['lineage_id'] or not other:
            continue
        source, design = design_key(other)
        if design == proposed[1] and (source == proposed[0] or (snapshot.get('active_plan') or {}).get('serial_designs')):
            raise ProtocolError(f'Idea repeats the first design already bound to {lid}; '
                                'read the updated portfolio and propose a distinct decision rule')
    claim(tree, value, ticket['lineage_id'], {'ticket_id': ticket['ticket_id'], 'role': 'idea'}, known)
    ticket['hypothesis_ids'] = [value['id']]


def catalog_membership(tree):
    """Inverse evidence edges for the catalog release built at this boundary."""
    membership = {}
    for ident, row in tree['nodes'].items():
        nodes = set(row.get('historical_node_ids', []))
        for edge in row['experiments'].values():
            nodes.update(a['node_id'] for a in edge.get('attempts', {}).values())
        for nid in nodes:
            membership.setdefault(nid, []).append(ident)
    return membership


def design_for_node(tree, node_id):
    if node_id:
        for row in tree['nodes'].values():
            for design_id, edge in row['experiments'].items():
                if any(a['node_id'] == node_id for a in edge.get('attempts', {}).values()):
                    return design_id
    return None


def targets(snapshot, ticket):
    intent = ticket.get('research_intent') or ticket.get('recovery_intent') or {}
    if ids := (intent.get('hypothesis_ids') or ticket.get('hypothesis_ids')):
        return ids
    parent = ticket.get('parent_node_id') or ticket.get('node_id')
    design = design_for_node(snapshot['hypothesis_tree'], parent)
    return [ident for ident, row in snapshot['hypothesis_tree']['nodes'].items()
            if parent and (parent in row.get('historical_node_ids', []) or
                           (design in row['experiments'] and
                            row['experiments'][design].get('association') != 'post_hoc'))]


def bind_design(snapshot, ticket, intent, known):
    """Purpose: Freeze the scientific targets and comparison for a design.

    Input: Campaign snapshot, planned ticket, validated intent and known evidence.
    Output: Experiment links on the hypotheses tested by this ticket.
    """
    tree = snapshot['hypothesis_tree']
    ids = intent.get('hypothesis_ids', [])
    new = intent.get('proposed_hypothesis')
    if ticket['kind'] == 'improve' and snapshot.get('campaign_status') == multilineage.SEARCH:
        computation = ' '.join(intent['design_comparison']['candidate_computation'].casefold().split())
        for peer in snapshot['tickets'].values():
            bound = (peer.get('research_intent') or {}).get('design_comparison', {})
            if (peer['ticket_id'] != ticket['ticket_id']
                    and computation == ' '.join(bound.get('candidate_computation', '').casefold().split())):
                raise ProtocolError('another sibling already registered this candidate computation')
    if ticket.get('recovery_intent'):
        if intent != ticket['recovery_intent']:
            raise ProtocolError('repair must retain the original scientific design')
        return
    if ticket['stage'] == 'research_in_depth' or ticket['kind'] == 'draft':
        if set(ids) != set(ticket.get('hypothesis_ids', [])) or new:
            raise ProtocolError('design changed the bound research question')
    if ticket['stage'] == 'discovery' and set(ticket.get('hypothesis_ids', [])) - set(ids):
        raise ProtocolError('the design must retain the Discovery hypotheses assigned on its ticket')
    if new:
        if new['id'] not in ids or new['parent_id'] == 'root' or ticket['stage'] != 'discovery':
            raise ProtocolError('Discovery refinement needs a scientific parent and experiment')
        claim(tree, new, ticket['lineage_id'], {'role': 'improve', 'ticket_id': ticket['ticket_id']}, known)
    if len(ids) != len(set(ids)) or not ids or set(ids) - tree['nodes'].keys() or 'root' in ids:
        raise ProtocolError('design needs distinct, existing hypothesis targets')
    if not any(tree['nodes'][ident]['lineage_id'] == ticket['lineage_id'] for ident in ids):
        raise ProtocolError('design must address its selected direction')
    for ident, row in tree['nodes'].items():
        if ident not in ids:
            row['experiments'].pop(ticket['ticket_id'], None)
    for ident in ids:
        tree['nodes'][ident]['experiments'][ticket['ticket_id']] = {
            'round': ticket['round'], 'intent_hash': canonical_hash(intent),
            'claim_revision': len(tree['nodes'][ident]['revisions']),
            **{k: ticket[k] for k in ('goal_id', 'approach_id', 'method_account_revision',
                                      'parent_node_id', 'lineage_id', 'question') if k in ticket}}


def record(snapshot, ticket, node_id, result):
    if ticket['stage'] == 'confirmation':
        return
    tree = snapshot['hypothesis_tree']
    registered = targets(snapshot, ticket)
    parent = ticket.get('parent_node_id') or ticket.get('node_id')
    design = ticket['ticket_id']
    if ticket['kind'] in {'recovery', 'replication', 'baseline'}:
        design = design_for_node(tree, parent) or parent
    analysis = result.get('analysis') or {}
    ids = set(registered) | {r['hypothesis_id'] for r in analysis.get('hypothesis_implications', [])}
    for ident in sorted(ids):
        edge = tree['nodes'][ident]['experiments'].setdefault(design, {
            'round': ticket['round'], 'association': 'registered' if ident in registered else 'post_hoc'})
        edge.setdefault('attempts', {})[ticket['ticket_id']] = {
            'node_id': node_id, 'kind': ticket['kind'], 'round': ticket['round'],
            'seeds': [r['seed'] for r in result['replicas']],
            'report_hash': canonical_hash(analysis) if analysis else None}


def round_scope(tree, snapshot):
    scope = {}
    current = set(snapshot.get('tickets', {}))
    for ident, row in tree['nodes'].items():
        evidence = {attempt['node_id'] for edge in row['experiments'].values()
                    for tid, attempt in edge.get('attempts', {}).items() if tid in current}
        if evidence:
            for ancestor in ancestors(tree['nodes'], ident):
                scope.setdefault(ancestor, set()).update(evidence)
    return {k: sorted(v) for k, v in scope.items()}


def validate_summaries(report, context):
    scope = context['hypotheses']['round_scope']
    rows = report.get('hypothesis_summaries', [])
    if len(rows) != len(scope) or {r['hypothesis_id'] for r in rows} != set(scope):
        raise ProtocolError('Curate must synthesize every affected hypothesis and ancestor once')
    known = set(context['evidence_index']['known_node_ids'])
    for row in rows:
        refs = set(row['source_node_ids'])
        if refs - known or set(scope[row['hypothesis_id']]) - refs:
            raise ProtocolError('synthesis must cite its current evidence and only known experiments')


def synthesize(snapshot, report):
    tree = snapshot['hypothesis_tree']
    round_number = snapshot['active_plan']['round']
    for row in report.get('hypothesis_summaries', []):
        record = tree['nodes'][row['hypothesis_id']]
        record['summaries'].append({'round': round_number, 'claim_revision': len(record['revisions']), **row})
    if report.get('method_review_reason'):
        tree['review_due'] = report['method_review_reason']


def method_handoff(snapshot, lineage, key, decision, known):
    tree = snapshot['hypothesis_tree']
    revisions = tree['accounts'].setdefault(lineage, {})
    account = decision.get('account')
    if account:
        claim_ids = [c['id'] for c in account['claims']]
        if len(claim_ids) != len(set(claim_ids)):
            raise ProtocolError('a method review may revise each claim only once')
        if set(account['source_node_ids']) - set(known):
            raise ProtocolError('method account cites unknown experiment evidence')
        revision = canonical_hash(account)
        for value in account['claims']:
            claim(tree, value, lineage, {'role': 'search_policy', 'revision': revision,
                                         'reason': decision['reason']}, known, revise=True)
        if (set(account['considered_hypothesis_ids']) - tree['nodes'].keys() or
                not any(tree['nodes'][i]['lineage_id'] == lineage for i in account['considered_hypothesis_ids'])):
            raise ProtocolError('method account must identify the principles considered within its direction')
        revisions[revision] = account
    else:
        revision = decision['reuse_revision']
        if tree.get('review_due') or revision != tree['current_accounts'].get(lineage):
            raise ProtocolError('method research must supply a current substantive review')
    tree['current_accounts'][lineage] = revision
    tree['handoffs'][key] = {'revision': revision, 'reason': decision['reason'],
                             'lineage_id': lineage, 'round': snapshot['round'] + 1}
    tree.pop('review_due', None)
    return revision


def context(policy, snapshot, ticket, lineage, role):
    tree = snapshot['hypothesis_tree']
    nodes = tree['nodes']
    scope = round_scope(tree, snapshot) if role == 'curate' else {}
    focus = set(targets(snapshot, ticket)) | set(scope)
    if not focus and role != 'curate':
        focus.update(k for k, v in nodes.items() if v['lineage_id'] == lineage and lineage)
    if role == 'search_policy' and snapshot.get('campaign_status') == multilineage.SEARCH:
        focus.update(k for k in nodes if k != 'root')
    # Planning can cite every frontier ID. Inline the latest eight paths and
    # every explicitly assigned ticket or current Curate target.
    direct = focus if ticket.get('ticket_id') or scope else sorted(
        focus, key=lambda i: (-(nodes[i]['summaries'] or [{}])[-1].get('round', 0), i))[:8]
    ids = {ancestor for ident in direct for ancestor in ancestors(nodes, ident)} | {'root'}
    if not lineage:
        lineage = (snapshot.get('research_direction') or {}).get('selected_lineage')
    account = tree['current_accounts'].get(lineage)

    def card(ident):
        row = nodes[ident]
        return {'parent_id': row['parent_id'], 'question': row['question'],
                'claim': (row['revisions'][-1]['claim'] if row['revisions'] else None),
                'historical_findings': {fid: tree['historical_findings'][fid] for fid in
                                        row.get('historical_findings', [])[-4:]},
                'latest_obstacle': (row.get('obstacles') or [None])[-1],
                'summary': (row['summaries'][-1] if row['summaries'] else None),
                'recent_experiments': [{'design_id': tid, 'intent_hash': edge.get('intent_hash'),
                                        'association': edge.get('association', 'registered'),
                                        'latest_attempt': list(edge.get('attempts', {}).values())[-1:]}
                                       for tid, edge in list(row['experiments'].items())[-4:]]}
    result = {'targets': sorted(focus), 'paths': {i: card(i) for i in sorted(ids)},
              'frontier': {i: [v['parent_id'], v['question']] for i, v in nodes.items()},
              'account_revision': account, 'method_account': tree['accounts'].get(lineage, {}).get(account),
              'review_due': tree.get('review_due'), 'round_scope': scope}
    # During Discovery the Idea binding supplies the primary-source account.
    # Preserve those references for Analyze and for cross-lineage Curate.
    source_lineages = {nodes[i]['lineage_id'] for i in ids} - {None}
    result['source_methods'] = {}
    for lid in sorted(source_lineages):
        proposal = snapshot['lineages'][lid].get('method_proposal') or {}
        result['source_methods'][lid] = {k: proposal[k] for k in
            ('method_name', 'source_evidence', 'transfer_rationale', 'first_design', 'references') if k in proposal}
    detail = tree
    if role in anonymity.DESIGN_ROLES and anonymity.enabled(policy):
        detail = anonymity.present(tree, policy.parent, anonymity.for_campaign(policy, snapshot))
    path = policy / 'hypotheses' / 'views' / (canonical_hash(detail) + '.json')
    if not path.exists():
        write_json(path, detail)
    result['history_path'] = str(path)
    return result
