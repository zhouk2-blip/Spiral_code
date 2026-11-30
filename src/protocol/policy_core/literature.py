"""Bottleneck and iterative literature review provenance.

A reused review must name a node that actually holds a recorded review, read
from the trusted evidence index, or the ticket's frozen Search Policy review.
A known node ID alone proves nothing. A historical source shows only that the
source exists; the current adoption still states what it takes, how it is
implemented, where it deviates and why it applies here.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import ProtocolError, read_json

NODE_ID = re.compile(r'n-[0-9a-f]{12}')

STAGNATION_REASON = 'no new supported learning or performance progress'


def bottleneck_due(state):
    return bool(state.get('blocker') or STAGNATION_REASON in state.get('review_due', []))


def review_required(intent, context):
    """Whether an intent needs a literature_review before binding.

    An introduced model or package needs its web source, and a position planned
    from a literature review carries its adoptions. A recorded requirement
    (stagnation or a blocker) or a method change may instead draw on the
    knowledge tree, through a knowledge_basis.
    """
    depth_improve = (context.get('stage') == 'research_in_depth' and context.get('role') == 'improve'
                     and context.get('depth_improvement', context.get('allow_method_replacement', True)))
    if depth_improve and (context.get('literature_basis') or intent.get('new_assets') or intent.get('new_dependencies')
                          or context.get('new_assets') or context.get('new_dependencies')):
        return True
    if not (context.get('require_literature_review') or (depth_improve and intent.get('method_change'))):
        return False
    if context.get('hypotheses'):
        return True
    return not (intent.get('knowledge_basis') or context.get('knowledge_basis'))


def node_review(node):
    return node.get('literature_review') or (node.get('research_intent') or {}).get('literature_review') or {}


def node_reader(context):
    """Read a cited node from its indexed record, else from the supplied view."""
    nodes = (context.get('evidence_view') or {}).get('nodes', {})
    template = (context.get('evidence_index') or {}).get('node_path_template')

    def read(node_id):
        if not isinstance(node_id, str) or not NODE_ID.fullmatch(node_id):
            raise ProtocolError(f'invalid literature source node id {node_id!r}')
        if template:
            path = Path(template.format(node_id=node_id))
            if path.resolve().parent != Path(template).parent.resolve():
                raise ProtocolError('literature source path leaves the evidence index')
            record = read_json(path)
            if record is not None:
                return record
        return nodes.get(node_id)
    return read


def review_holder(node_id, read):
    """Follow code ancestry from ``node_id`` to the node that holds a review."""
    chain = []
    current = node_id
    while current:
        if current in chain:
            raise ProtocolError('cyclic code ancestry while resolving a literature review: '
                                + ' -> '.join([*chain, current]))
        chain.append(current)
        node = read(current)
        if node is None:
            raise ProtocolError('literature source node has no readable record: ' + current)
        if node_review(node):
            return current, node_review(node), chain
        current = node.get('parent_id')
    return None, None, chain


def inherited_review(parent_id, context):
    """The nearest recorded review on the Parent's code ancestry, for a brief."""
    if not parent_id:
        return None
    try:
        holder, review, chain = review_holder(parent_id, node_reader(context))
    except ProtocolError as exc:
        return {'unresolved': str(exc)}
    if not holder:
        return None
    template = (context.get('evidence_index') or {}).get('node_path_template')
    return {'holder_node_id': holder, 'ancestry': chain, 'conclusion': review.get('conclusion'),
            'source_urls': [source['url'] for source in review.get('sources', [])],
            'record_path': template.format(node_id=holder) if template else None,
            'how_to_reuse': 'Cite holder_node_id in source_node_ids. Its review proves only that the '
                            'sources exist; state each adoption, its implementation, deviations and '
                            'applicability to this node.'}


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
        check_reuse(review, context, urls)


def check_reuse(review, context, urls):
    """Verify a reused review against the records it cites, never IDs alone."""
    refs = set(review.get('source_review_refs', []))
    available = context.get('search_policy_review') or {}
    allowed = {available.get('review_id'), available.get('path')} - {None}
    if refs - allowed:
        raise ProtocolError('reused literature review cites unknown search policy review')
    ids = set(review['source_node_ids'])
    if not ids and not refs:
        raise ProtocolError('a reused literature review must cite known source nodes or a search policy review')
    read = node_reader(context)
    reusable = {source['url'] for source in available.get('sources', [])} if refs else set()
    for node_id in sorted(ids):
        record = read(node_id)
        if record is None:
            raise ProtocolError('reused literature source has no readable record: ' + node_id)
        held = node_review(record)
        if not held:
            holder, _, _ = review_holder(node_id, read)
            hint = f'; its code ancestor {holder} holds the review, so cite that node' if holder else ''
            raise ProtocolError('reused source node has no recorded literature review: ' + node_id + hint)
        reusable |= {source['url'] for source in held.get('sources', [])}
    if not urls.issubset(reusable):
        raise ProtocolError('a reused review may carry only sources from the reviews it cites; '
                            'record a new search for others')
    if any(not str(adoption.get('applicability') or '').strip() for adoption in review.get('adoptions', [])):
        raise ProtocolError('each adoption in a reused review must state its applicability to the current node')


def check_bottleneck_review(payload, known):
    review = payload.get('bottleneck_review')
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

