"""Agent-authored response formats and their projection into immutable campaign records.

The binder keeps one scientific record per decision. Raw responses and bound hashes stay
replayable across prompt revisions; normalization happens before scientific validation.
"""
from __future__ import annotations

from . import ProtocolError, validate_payload


def _rename(row, **names):
    """Purpose: Copy a record with renamed fields, retaining optional data.
    Input: A validated row and its author-to-record field names.
    Output: A new dictionary with the same values.
    """
    return {names.get(key, key): value for key, value in row.items()}


def _idea(method, sources, design, initial_hypothesis, follow_up):
    """Purpose: Bind a proposal with source-specific evidence and a single design.
    Input: The five validated Idea groups.
    Output: The proposal consumed by the hypothesis register and Draft.
    """
    refs = [{k: s[k] for k in ('kind', 'citation', 'url') if k in s} for s in sources]
    evidence = '\n'.join(f"{s['citation']} — {s['rule']}\n{s['evidence']}" for s in sources)
    return {**_rename(method, name='method_name', tags='method_tags', principle='method_thesis'),
            **_rename(design, loop='first_design', budget_fit='transfer_rationale',
                      difference='differentiation', contrast='decision_contrast'),
            'references': refs, 'source_evidence': evidence, 'initial_hypothesis': initial_hypothesis,
            'first_improvement_direction': follow_up}


def _design(design, test):
    """Purpose: Register the common comparison, dashboard summary and predictions.
    Input: Validated design and test groups from Draft or Improve.
    Output: The common fields of their frozen research intent.
    """
    comparison = {'source_computation': design['baseline']['loop'],
                  'candidate_computation': design['candidate'],
                  'alternative_design': design['choice']['alternative'],
                  'decision_rationale': design['choice']['reason'],
                  'new_capability': design['new_capability']}
    return {'approach': {'method_basis': design['baseline']['summary'], 'novelty': design['new_capability']},
            'design_comparison': comparison,
            **_rename(test, observables='activation_observables', score_effect='expected_score_effect',
                      conditions='applicability_conditions', batch_size='oracle_suggestion_batch_size')}


def _draft(design, mechanism, test, binding, **conditions):
    """Purpose: Register a root experiment against the published computation.
    Input: Draft's design, mechanism, test, binding and conditional ticket fields.
    Output: The complete research intent.
    """
    return {**conditions, **_design(design, test), 'observed_bottleneck': design['problem'],
            **_rename(mechanism, id='mechanism_signature', claim='mechanism', implementation='implementation_change'),
            **_rename(binding, evidence_node_ids='used_evidence_node_ids', batch_size='oracle_suggestion_batch_size')}


def _improve(evidence, change, test, **conditions):
    """Purpose: Bind one Child intervention and its actual Parent measurements.
    Input: Improve's evidence, change, predictions and conditional ticket fields.
    Output: The complete research intent.
    """
    intent = _design(change, test)
    intent['design_comparison']['numerical_basis'] = evidence['measurements']
    if 'contrast' in change:
        intent['decision_contrast'] = change['contrast']
    return {**conditions, **intent, 'observed_bottleneck': evidence['parent_bottleneck'],
            'used_evidence_node_ids': evidence['source_node_ids'], 'mechanism': change['new_capability'],
            'mechanism_signature': change['mechanism_id'], 'implementation_change': change['implementation']}


def _debug(failure, repair, scope):
    """Purpose: Bind a repair while preserving the registered scientific scope.
    Input: The failure evidence, repair actions and scope explanation.
    Output: A recovery repair record.
    """
    return {'failure': failure, 'repair': repair,
            **_rename(scope, preserved='preserves_mechanism', why='mechanism_preserved')}


def _analyze(verdict, evidence, interpretation):
    """Purpose: Separate dashboard prose from audit measurements and hypothesis effects.
    Input: The three validated analysis groups.
    Output: A ledger-ready analysis report.
    """
    verdict, evidence, interpretation = dict(verdict), dict(evidence), dict(interpretation)
    summary = {'headline': verdict.pop('headline'), 'results': evidence.pop('results'),
               'insights': interpretation.pop('insights')}
    if not interpretation.get('hypotheses'):
        interpretation.pop('hypotheses', None)
    return {'finding_summary': summary, **verdict, **_rename(evidence, observables='observable_measurements'),
            **_rename(interpretation, hypotheses='hypothesis_implications', failure_causes='possible_failure_causes',
                      conditions='applicability_conditions')}


def _blueprint(workflow, layers, edges, schedule, **revision):
    """Purpose: Derive both neighbourhoods and wave allocation from a single graph and schedule.
    Input: The workflow, functional layers, dependency edges, schedule and revision metadata.
    Output: A blueprint ready for the existing graph, budget and continuity checks.
    """
    rows = []
    for layer in layers:
        ident = layer['id']
        rows.append({**_rename(layer, id='layer_id', kind='layer_kind', role='role_in_method',
                               questions='research_questions', observables='activation_observables',
                               entry='entry_rule', exit='exit_rule'),
                     'upstream_dependencies': [a for a, b in edges if b == ident],
                     'downstream_consumers': [b for a, b in edges if a == ident]})
    order = [entry['layer'] for entry in schedule]
    if len(set(order)) != len(order):
        raise ProtocolError('schedule lists a layer more than once')
    if len({tuple(edge) for edge in edges}) != len(edges):
        raise ProtocolError('edges lists a dependency more than once')
    return {**_rename(workflow, version='blueprint_version', thesis='method_thesis',
                      inputs='workflow_inputs', outputs='workflow_outputs'), **revision, 'workflow_layers': rows,
            'dependency_edges': edges, 'development_order': order,
            'planned_waves_by_layer': {entry['layer']: entry['waves'] for entry in schedule}}


def _portfolio(portfolio, updates, **record):
    """Purpose: Bind one round decision and one rationale per experiment.
    Input: Round-level evidence, position rows, updates and conditional window fields.
    Output: A portfolio ready for ticket admission.
    """
    scope = _rename(record.pop('round'), question='policy_summary', allocation='allocation_rationale',
                    evidence_ids='cited_evidence_node_ids', finding_ids='curate_findings_used')
    rows = [_rename(row, parent='parent_node_id', scope='objective', why='rationale',
                    capabilities='parent_capabilities', outcomes='outcome_decisions',
                    direction='intervention_direction') for row in portfolio]
    return {**scope, 'portfolio': rows, **updates, **record}


def _anchor(decision, evidence, next, injection_disposition):
    """Purpose: Bind the chosen Anchor, attribution evidence and follow-up questions.
    Input: The four groups of an Anchor selection.
    Output: The selection record used by the shortlist and boundary gates.
    """
    return {**_rename(decision, reason='rationale'),
            **_rename(evidence, retained_mechanisms='retained_confirmed_mechanisms', finding_ids='curate_findings_used'),
            **_rename(next, scope_fit='next_scope_compatibility', headroom='remaining_headroom',
                      questions='enabled_next_questions'), 'injection_disposition': injection_disposition}


# The first group distinguishes a current answer from a previously saved flat record.
_FORMATS = {
    ('idea', 'method_proposal'): ('idea_output', 'method', _idea),
    ('draft', 'research_intent'): ('draft_output', 'design', _draft),
    ('improve', 'research_intent'): ('improve_output', 'change', _improve),
    ('debug', 'recovery_repair'): ('debug_output', 'scope', _debug),
    ('analyze', 'analysis_report'): ('analyze_output', 'verdict', _analyze),
    ('blueprint', 'layer_blueprint'): ('blueprint_output', 'workflow', _blueprint),
    ('search_policy', 'search_policy'): ('portfolio_output', 'round', _portfolio),
    ('search_policy', 'anchor_decision'): ('anchor_output', 'decision', _anchor),
}


def schema_name(role, kind):
    """Purpose: Select the authoring schema for a single role and payload kind.
    Input: The dispatched role and the requested kind.
    Output: Its definition name in the protocol schema.
    """
    entry = _FORMATS.get((role, kind))
    return entry[0] if entry else kind


def bind(role, kind, response):
    """Purpose: Translate an authored answer at the protocol boundary before binding.
    Input: Role, payload kind and a current or previously persisted response object.
    Output: A record to pass through the scientific schema and context checks.
    """
    entry = _FORMATS.get((role, kind))
    if entry and entry[1] in response:
        schema, _, convert = entry
        validate_payload(schema, response, label=f'{role} output')
        return convert(**response)
    return dict(response)
