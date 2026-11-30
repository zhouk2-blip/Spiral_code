"""Scientific responses for a synthetic campaign with no evaluator or oracle."""


def idea(lineage):
    return {'initial_hypothesis': {
        'id': 'h-' + lineage, 'parent_id': 'root', 'question': 'Can feedback correct repeated proposals?',
        'explanation': 'Updating a conditional sampler after each observation can redirect proposals.',
        'rationale': 'Repeated selections consumed two of four synthetic decisions.',
        'assumptions': ['The feature map preserves repeat neighborhoods.'],
        'uncertain_assumptions': ['Early coverage may be too sparse.'],
        'prediction': 'After a repeat, the next decision changes neighborhoods.',
        'conditions': ['Repeated proposals and sequential feedback'], 'next_test': 'Trace the first repeat.',
        'relations': [], 'source_node_ids': []},
        'references': [{'kind': 'paper', 'citation': 'Synthetic sampler source for ' + lineage,
                        'url': 'https://example.org/fixture/sampler/' + lineage}],
        'source_evidence': 'The synthetic reference updates proposal weights after each draw.',
        'transfer_rationale': 'Our test supplies the feedback needed to perform that update.',
        'first_design': {
            'L02': 'Keep the sampler fixed and use novelty to break ties in the final ranking.',
            'L03': 'Partition the candidates by predicted outcome, then draw once per occupied bin.',
            'L04': 'Use a held-out observation to decide whether the surrogate should be refit.',
        }.get(lineage, 'Track repeat neighborhoods and condition proposal selection on feedback.')}


def contrast(context):
    """A concrete same-input counterexample for fixture requests that have a comparable peer."""
    if not context.get('serial_designs'):
        return {}
    if context['role'] == 'idea':
        refs = [m['lineage_id'] for m in context['bound_methods']]
    else:
        refs = [p['design_ref'] for p in context['round_designs']
                if p['parent_node_id'] == context['comparison_parent_id']]
    if not refs:
        return {}
    return {'decision_contrast': {'against': refs[-1],
            'shared_input': 'A repeats a sampled neighborhood; B opens an unobserved one.',
            'prior_output': 'A', 'proposed_output': 'B'}}


def design(ids):
    return {'hypothesis_ids': ids, 'design_comparison': {
        'source_computation': 'Draw from a fixed sampler, then rank by the posterior.',
        'candidate_computation': 'Update neighborhood memory, condition the sampler and jointly rank the batch.',
        'alternative_design': 'Change only the posterior representation while retaining the proposal distribution.',
        'decision_rationale': 'Repeated neighborhoods appear before ranking, so change both interacting paths.',
        'numerical_basis': 'Two of four trace decisions revisit one neighborhood.',
        'new_capability': 'A repeated observation can redirect the next proposal.'}}


def layered_evidence(node_id):
    return {'claims': {layer: {'status': 'undetermined', 'prediction': 'Fixture prediction.',
        'observed': 'Synthetic fixture output; no scientific conclusion.', 'baseline_type': 'code_parent',
        'sources': [f'policy/nodes/{node_id}.json'], 'reason': 'Exercise the protocol only.'}
        for layer in ('execution', 'direct_behavior', 'downstream_behavior', 'score', 'contribution')},
        'falsifier_layers': ['direct_behavior'], 'interpretation_status': 'needs_review'}


def implications(ids):
    return {'hypothesis_implications': [{'hypothesis_id': i, 'prediction_comparison':
        'The controller switched neighborhoods on both repeated observations.',
        'alternative_explanation': 'The posterior ranker could also have changed the choice.',
        'post_hoc': 'Sparse coverage may explain the score loss.', 'uncertainty': 'Separate proposals from ranking.'}
        for i in ids]} if ids else {}


def synthesis(context):
    return {'hypothesis_summaries': [{'hypothesis_id': i, 'assessment': 'mixed',
        'conclusion': ('Across the observed designs, a sampler switch alone does not establish a score gain.'
                       if i == 'root' else 'The fixed ranker can undo proposal diversity even after a switch.'
                       if i.endswith('-ranking') else 'Memory can redirect proposals under repeated feedback.'),
        'conditions': ['Synthetic repeated neighborhoods'], 'uncertainty': 'Ranking and proposal effects interact.',
        'next_test': 'Hold the sampler fixed and change how ranking uses memory.', 'source_node_ids': refs}
        for i, refs in context['hypotheses']['round_scope'].items()],
        'saturation': {'status': 'open', 'reason': 'The ranking question is open.'}}


def account(context):
    if context['hypotheses']['account_revision'] and not context['hypotheses']['review_due']:
        return {'reuse_revision': context['hypotheses']['account_revision'], 'reason': 'Same feedback mechanism.'}
    direction = 'h-' + context['selected_lineage']
    refinement = dict(context['hypotheses']['paths'][direction]['claim'],
        id=direction + '-ranking', parent_id=direction, question='Does downstream ranking erase sampler feedback?',
        explanation='A fixed ranker discards redirected samples when posterior ranks tie.',
        prediction='With fixed proposals, conditioning the ranker on memory changes the selected batch.',
        relations=[{'target_id': direction, 'relation': 'complements', 'condition': 'Tied posterior ranks'}],
        source_node_ids=[context['current_anchor']])
    return {'reason': 'Entering the selected feedback method.', 'account': {
        'method': 'Feedback-conditioned proposals', 'source_explanation': 'Memory changes the next sample.',
        'primary_references': ['https://example.org/fixture/sampler'],
        'observations': ['Two repeated neighborhoods changed the next draw.'],
        'unknowns': ['Does the ranker retain those samples?'], 'failure_cases': ['Flat posterior scores'],
        'architectural_opportunities': ['Feed proposal memory to the batch ranker.'],
        'distinguishing_predictions': ['Candidate order changes even with fixed proposals.'],
        'considered_hypothesis_ids': [direction, refinement['id']], 'claims': [refinement], 'source_node_ids': [context['current_anchor']]}}
