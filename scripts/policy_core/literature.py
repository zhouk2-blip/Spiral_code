"""Bottleneck and iterative literature review provenance."""
from __future__ import annotations

from . import ProtocolError

STAGNATION_REASON = 'no new supported learning or performance progress'


def bottleneck_due(state):
    return bool(state.get('blocker') or STAGNATION_REASON in state.get('review_due', []))


def review_required(intent, context):
    if context.get('require_literature_review'):
        return True
    return bool(context.get('stage') == 'research_in_depth' and context.get('role') == 'improve'
                and context.get('allow_method_replacement', True) and (
                    bottleneck_due(context.get('research_state') or {})
                    or context.get('literature_basis') or intent.get('method_change')
                    or intent.get('new_assets') or intent.get('new_dependencies')
                    or context.get('new_assets') or context.get('new_dependencies')))


def node_review(node):
    return node.get('literature_review') or (node.get('research_intent') or {}).get('literature_review') or {}


def check_review(review, context, known):
    if review.get('basis') not in {'literature', 'internal_evidence', 'mixed'} or 'adoptions' not in review:
        raise ProtocolError('new literature_review requires basis and adoptions')
    adoptions = review['adoptions']
    if review['basis'] in {'literature', 'mixed'} and not adoptions:
        raise ProtocolError('literature or mixed basis requires at least one adoption')
    if review['basis'] == 'internal_evidence' and (adoptions or not review.get('internal_evidence_reason', '').strip()):
        raise ProtocolError('internal_evidence basis requires empty adoptions and internal_evidence_reason')
    urls = {source['url'] for source in review['sources']}
    if any(adoption['source_url'] not in urls for adoption in adoptions):
        raise ProtocolError('adoption source_url must match a literature_review source URL')
    if set(review['source_node_ids']) - known:
        raise ProtocolError('literature review cites unknown source nodes')
    if review['status'] == 'searched' and not review['queries']:
        raise ProtocolError('a searched literature review must record its actual queries')
    if review['status'] == 'reused':
        refs = set(review.get('source_review_refs', []))
        available = context.get('search_policy_review') or {}
        allowed = {available.get('review_id'), available.get('path')} - {None}
        if refs - allowed:
            raise ProtocolError('reused literature review cites unknown search policy review')
        ids = set(review['source_node_ids'])
        if not ids and not refs:
            raise ProtocolError('a reused literature review must cite known source nodes or a search policy review')
        for node_id in ids:
            node = (context.get('evidence_view') or {}).get('nodes', {}).get(node_id)
            if node is not None and not node_review(node):
                raise ProtocolError('reused source node has no recorded literature review: ' + node_id)
        if refs and not urls.issubset({source['url'] for source in available['sources']}):
            raise ProtocolError('reused search policy sources must come from the frozen review')


def check_bottleneck_review(payload, context, known):
    review = payload.get('bottleneck_review')
    if (context.get('require_bottleneck_review') or bottleneck_due(context.get('research_state') or {})) and not review:
        raise ProtocolError('stagnation or a progress blocker requires bottleneck_review before portfolio planning')
    if not review:
        if any(position.get('literature_basis') for position in payload['portfolio']):
            raise ProtocolError('literature_basis requires a supplied bottleneck_review')
        return
    if set(review['observed_bottleneck']['evidence_node_ids']) - known:
        raise ProtocolError('observed_bottleneck cites unknown evidence nodes')
    urls = {source['url'] for source in review['sources']}
    covered = set()
    methods = set()
    for method in review['candidate_methods']:
        if method['method'] in methods:
            raise ProtocolError('bottleneck candidate methods must have distinct names')
        methods.add(method['method'])
        if set(method['source_urls']) - urls:
            raise ProtocolError('candidate method source_urls must match review sources')
        for number in method['portfolio_positions']:
            if number > len(payload['portfolio']):
                raise ProtocolError('bottleneck method refers to an unknown portfolio position')
            position = payload['portfolio'][number - 1]
            basis = position.get('literature_basis') or {}
            if basis.get('review_ref') not in {review['review_id'], review.get('path')} or basis.get('method') != method['method']:
                raise ProtocolError('bottleneck method positions must carry matching literature_basis')
            covered.add(number)
    for number, position in enumerate(payload['portfolio'], 1):
        if position.get('literature_basis') and number not in covered:
            raise ProtocolError('literature_basis position has no matching candidate method')

