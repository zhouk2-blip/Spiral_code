"""Role-specific progressive disclosure, with an independent citation universe."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from . import TERMINAL_TICKET_STATES, canonical_hash, read_json
from .catalog import CatalogStore, contribution_status, excerpt, maintenance, resolve_reference, settings
from .campaign import setting as campaign_setting
from .research import ResearchStore
from . import anonymity, multilineage
from .handoffs import as_finding
from .literature import bottleneck_due

#: Goals and routes that are finished: they stay citable and combinable, so a
#: summary names them, but their full record is read from the history revision.
CLOSED = {'ended', 'answered', 'achieved'}
CLOSED_SUMMARY = {
    'goals': ('goal_id', 'kind', 'question', 'status', 'status_reason', 'revision', 'depends_on'),
    'approaches': ('approach_id', 'goal_id', 'idea', 'status', 'status_reason', 'support_node_ids',
                   'counterexample_node_ids', 'combines_approach_ids', 'reuses_approach_ids', 'depends_on'),
}
CLOSED_TEXT_LIMIT = 300
#: Related nodes, findings and catalog evidence a single-phase implement brief inlines;
#: everything else stays one indexed read away.
FOCUSED_RELATED = 8
#: Who receives the single-phase brief. ``single_phase`` is a property of the
#: ticket, but the brief's narrowing is a property of its reader: the roles that
#: write the code work from the bound intent and need little else. Analyze, which
#: later judges what that code did, reads the same ticket and needs the evidence
#: whole, or it re-reads it from the archive itself.
BRIEF_ROLES = frozenset({'improve', 'draft', 'debug'})


def focused_finding(finding: Mapping[str, Any]) -> dict[str, Any]:
    """A campaign finding in a single-phase brief, its long condition lists cut to a few."""
    return {**excerpt({k: finding[k] for k in ('finding_id', 'kind', 'content', 'status') if k in finding}, 600),
            'source_node_ids': list(finding.get('source_node_ids') or [])[:8],
            'conditions': excerpt(list(finding.get('conditions') or [])[:3], 200)}


def focused_node(node: Mapping[str, Any]) -> dict[str, Any]:
    """A related node in a single-phase brief: what it tried and what it found."""
    intent = node.get('research_intent') or {}
    activation = node.get('activation_evidence') or {}
    score = node.get('aggregate_score') or {}
    return {**{k: node[k] for k in ('node_id', 'parent_id', 'mechanism_result', 'anchor_eligibility',
                                    'execution_status') if k in node},
            'aggregate_score': {k: score[k] for k in ('complete', 'macro_mean', 'macro_std',
                                                      'paired_delta_versus_anchor') if k in score},
            'mechanism': excerpt(intent.get('mechanism'), 400),
            'finding': excerpt((activation.get('finding_summary') or {}).get('headline')
                               if isinstance(activation.get('finding_summary'), Mapping)
                               else activation.get('finding_summary'), 400),
            'hypothesis_implications': excerpt(activation.get('hypothesis_implications', []), 400),
            'detail_note': 'Compact: read the indexed node for intent, measurements and chemistry.'}


def node_summary(node: Mapping[str, Any], limit: int = 800) -> dict[str, Any]:
    keys = ('node_id', 'parent_id', 'lineage_id', 'stage', 'role', 'mechanism_signature',
            'mechanism_result', 'anchor_eligibility', 'execution_status', 'aggregate_score',
            'retained_mechanisms', 'source_complexity', 'task_safe', 'receipts_valid', 'code_hash')
    summary = {k: copy.deepcopy(node[k]) for k in keys if k in node}
    summary['retained_mechanisms'] = excerpt(list(node.get('retained_mechanisms', []))[:12], 200)
    summary['retained_mechanism_count'] = len(node.get('retained_mechanisms', []))
    intent = node.get('research_intent', {})
    if intent.get('literature_review'):
        summary['literature_review'] = copy.deepcopy(intent['literature_review'])
    if intent.get('method_change'):
        summary['method_change'] = copy.deepcopy(intent['method_change'])
    for key in ('declared_parameters', 'continuation'):
        if intent.get(key):
            summary[key] = copy.deepcopy(intent[key])
    summary['research_intent'] = excerpt({k: intent[k] for k in ('mechanism', 'observed_bottleneck',
        'expected_score_effect', 'falsifier',
        'used_evidence_node_ids') if k in intent}, limit)
    summary['research_intent']['activation_observables'] = [excerpt({k: o[k] for k in ('name', 'expected_direction') if k in o}, 300)
        for o in intent.get('activation_observables', [])]
    summary['research_intent']['observable_count'] = len(intent.get('activation_observables', []))
    activation = node.get('activation_evidence') or {}
    summary['activation_evidence'] = excerpt({k: activation[k] for k in ('finding_summary',
        'falsifier_status', 'hypothesis_implications') if k in activation}, limit)
    # What Analyze measured, beside the Parent's value, for every registered observable.
    summary['activation_evidence']['observable_measurements'] = [excerpt({k: m[k] for k in (
        'name', 'observed_direction', 'value', 'parent_value') if k in m}, 400)
        for m in activation.get('observable_measurements', [])]
    for key in ('possible_failure_causes', 'applicability_conditions'):
        summary['activation_evidence'][key] = excerpt(activation.get(key, [])[:5], 400)
    summary['detail_note'] = 'Compact summary; full intent, all observables, conditions and audit text remain in the indexed node.'
    return summary


def cluster_summary(cluster):
    applicability = cluster.get('applicability_summary')
    if isinstance(applicability, list):
        applicability = applicability[:3]
    return {'cluster_id': cluster.get('cluster_id'), 'stable_definition': excerpt(cluster.get('stable_definition'), 500),
            'node_ids': cluster.get('node_ids', []), 'applicability_summary': excerpt(applicability, 250),
            'detail_note': 'Legacy grouping; read indexed cluster for all original conditions and counts.'}


def mechanism_summary(mechanism):
    summary = {k: excerpt(mechanism.get(k), 450) for k in
               ('mechanism_id', 'name', 'principle', 'family_ids', 'boundary', 'lifecycle')}
    summary['conditions'] = excerpt(mechanism.get('conditions', [])[:5], 300)
    summary['source_nodes'] = mechanism.get('source_nodes', [])
    summary['variants'] = [excerpt({k: v[k] for k in ('variant_id','node_id','direction','description') if k in v}, 260)
                           for v in mechanism.get('variants', [])[:5]]
    summary['variant_count'] = len(mechanism.get('variants', []))
    summary['detail_note'] = 'Read this identity at catalog.detail_path for all variants, constraints, sources and historical aliases.'
    return summary


def sibling_intents(snapshot, ticket, *, whole_round=False):
    """Return bound peer plans; serial Improve planning also needs designs that already finished."""
    peers = []
    for tid, peer in sorted(snapshot.get('tickets', {}).items()):
        intent = peer.get('research_intent')
        if tid == ticket.get('ticket_id') or not intent:
            continue
        if whole_round:
            if peer['kind'] not in {'improve', 'ablation'}:
                continue
        elif peer.get('status') in TERMINAL_TICKET_STATES:
            continue
        row = {k: peer.get(k) for k in ('ticket_id', 'parent_node_id', 'goal_id', 'approach_id',
                                        'mechanism_ids', 'question', 'status', 'catalog_version')}
        row.update(mechanism=intent.get('mechanism'), signature=intent.get('mechanism_signature'),
                   falsifier=excerpt(intent.get('falsifier'), 500))
        if whole_round:
            row['design_ref'] = f'{tid}@{canonical_hash(intent)[:16]}'
            row['candidate_computation'] = (intent.get('design_comparison') or {}).get('candidate_computation')
        peers.append(row)
    return peers


#: Handles whose store holds the real Objective names and whose content this
#: request already carries labelled: the ledger record is in
#: ``evidence_view.nodes``, the observation is its Curate-time copy, the cluster
#: is in ``evidence_view.clusters``. A design role is not pointed at the originals.
WITHHELD_FROM_DESIGN = ('node_path_template', 'observation_path_template', 'cluster_path_template')


def _withhold_raw_stores(context, policy: Path, snapshot, version) -> None:
    """Leave a design role no handle on a store that still names the Objectives.

    ``anonymity.present`` labels every name in the request and rewrites every
    node artifact path to its view - and then these handles pointed straight
    back at the raw stores: the ledger record, the observations, and a catalog
    whose current version holds eighty-three thousand readable names. Reading
    one undid the labelling of everything quoted from it.

    The three templates go, because the request already carries their content
    labelled. The catalog stays, because Search Policy and improve are told to
    read it for mechanism identity, and is served as an anonymized view instead:
    one pass per published version, not one per request.
    """
    index = context.get('evidence_index') or {}
    for key in WITHHELD_FROM_DESIGN:
        index.pop(key, None)
    index['published_path_template'] = str(policy / 'views/{node_id}')
    index['when_to_read'] = (
        "Read a node's own evaluation artifacts under published_path_template: source, "
        'run logs and trajectories, as a labelled view. Every recorded intent, measurement '
        'and claim this request needs is already inlined in evidence_view and catalog; the '
        'stores they come from name the Objectives and are not readable from here.')
    mapping = anonymity.for_campaign(policy, snapshot)
    run = Path(policy).parent
    for holder, key in ((index, 'catalog_path'), (context.get('catalog') or {}, 'detail_path')):
        if holder.get(key) and version:
            relative = Path(holder[key]).resolve().relative_to(run.resolve())
            holder[key] = str(run / anonymity.file_view(run, relative, mapping))



def compact_context(role: str, raw: Mapping[str, Any], policy: Path,
                    snapshot: Mapping[str, Any], ticket: Mapping[str, Any] | None = None,
                    view: Mapping[str, Any] | None = None) -> dict[str, Any]:
    ticket = ticket or {}; config = settings(policy)
    # The Search Policy's Anchor selection judges a frozen shortlist. It reads
    # that shortlist's candidates, not the planning state its portfolio reads.
    asked = 'anchor_selection' if raw.get('mode') == 'anchor_selection' and role == 'search_policy' else role
    from . import hypotheses
    from .catalog import query as catalog_query
    hypothesis_mode = 'hypothesis_tree' in snapshot
    focused = bool(ticket.get('single_phase')) and role in BRIEF_ROLES
    related_limit = FOCUSED_RELATED if focused else config['context_related_nodes']
    # Planning keeps its breadth but reads history compactly; full records stay indexed.
    planning = asked == 'search_policy' and config['compact_planning_context']
    context = copy.deepcopy({k: v for k, v in raw.items()
                             if k not in {'evidence_view', 'node_dossiers', 'curate_view'}})
    if context.get('blueprint'):
        context['blueprint'] = excerpt(context['blueprint'], config['context_text_limit'])
    view = view or raw.get('evidence_view') or {}
    nodes = view.get('nodes', {})
    store = CatalogStore(policy)
    version = ticket.get('catalog_version')
    if not version and asked in {'curate', 'anchor_selection'} and raw.get('mode') != 'historical_review':
        round_number = (snapshot.get('active_plan') or {}).get('round')
        if round_number is not None:
            version = read_json(store.round_path(round_number), {}).get('version')
    release = store.load(version) if version else store.current()
    if release:
        version = release['version']
    lineage_id = ticket.get('lineage_id') or raw.get('lineage_id') or raw.get('selected_lineage')
    parent = ticket.get('parent_node_id') or ticket.get('node_id') or raw.get('current_anchor')
    explicit = list(ticket.get('source_node_ids', [])) + list((ticket.get('research_intent') or {}).get('used_evidence_node_ids', []))
    selected = list(dict.fromkeys([parent, ticket.get('follow_up_of')] + explicit))
    if asked == 'search_policy':
        selected += list(raw.get('exploration_window', {}).get('node_ids', []))
    if raw.get('mode') == 'parent_selection':
        # The frontier lists every Parent. Inline detailed evidence for the latest round
        # and its alternatives; older nodes remain addressable through the catalog.
        selected += [t['node_id'] for t in snapshot['tickets'].values() if t.get('node_id')]
        selected += [r['parent_node_id'] for r in raw['recent_selections']]
        selected += [line['root_node'] for line in snapshot['lineages'].values()][:related_limit]
    goal_mechanisms = set()
    direction = snapshot.get('research_direction') or {}
    # One research snapshot per context build; a later build re-reads changed state.
    research = ResearchStore(policy, direction['selected_lineage'], config) if direction.get('selected_lineage') else None
    persistent = research.load() if research and (asked == 'search_policy' or snapshot.get('stage') == 'research_in_depth') else None
    if asked == 'search_policy' and persistent is not None:
        open_goals = {gid: g for gid,g in persistent['goals'].items() if g['status'] in {'open','blocked'}}
        goal_sources = [nid for g in open_goals.values() for nid in g.get('sources', [])]
        for route in persistent['approaches'].values():
            if route['goal_id'] in open_goals and route['status'] in {'active','blocked'}:
                goal_sources.extend(route.get('counterexample_node_ids', []))
                goal_sources.extend(route.get('sources', []))
        selected += list(dict.fromkeys(goal_sources))[:config['context_related_nodes']]
        goal_mechanisms.update(mid for g in open_goals.values() for c in g['criteria'] for mid in c.get('mechanism_ids', []))
    if asked == 'anchor_selection':
        selected += list(raw.get('eligible_shortlist', {}).get('candidates', []))
    if role == 'idea':
        # One bounded finding for each distinct bound method, with full history indexed.
        selected += [l.get('root_node') or l.get('anchor') for l in snapshot.get('lineages', {}).values()]
    if role == 'draft':
        selected += [n['node_id'] for n in sorted(nodes.values(), key=lambda n: n.get('created_at', ''), reverse=True)
                     if n.get('lineage_id') == lineage_id][:config['context_related_nodes']]
    mechanisms = set(ticket.get('mechanism_ids', [])) | goal_mechanisms
    direct_ids = list(selected) + [o['node_id'] for o in raw.get('new_observations', [])]
    if release:
        for nid in direct_ids:
            mechanisms.update(release['entries'].get(nid, {}).get('mechanism_ids', []))
    if release and parent in release['entries']:
        mechanisms.update(release['retained_compositions'].get(parent, []))
        mechanisms.update(release['entries'][parent]['mechanism_ids'])
    if release:
        mechanisms = {mid for reference in mechanisms for mid in resolve_reference(release, reference)}
    related = []
    if release and not hypothesis_mode:
        related = [e for e in release['entries'].values()
                   if mechanisms.intersection(e['mechanism_ids']) or
                   mechanisms.intersection(e['contribution'].get('resolved_target_mechanism_ids',
                                                               e['contribution'].get('target_mechanism_ids', [])))]
        related.sort(key=lambda e: (not any(c['status'] in {'counterexample', 'mixed'} for c in e['claims'].values()),
                                    -(e.get('original_round') or 0), e['node_id']))
        selected += [e['node_id'] for e in related[:related_limit]]
    if role == 'curate':
        selected += [o['node_id'] for o in raw.get('new_observations', [])]
        context['new_observations'] = [excerpt({k: o[k] for k in ('node_id', 'parent_id',
            'lineage_id', 'mechanism_signature', 'mechanism_result', 'anchor_eligibility',
            'falsifier_status', 'finding_summary', 'aggregate_score', 'applicability_conditions',
            'possible_failure_causes') if k in o}, 700) for o in raw.get('new_observations', [])]
        # Newly registered intent is direct evidence. Large audit receipts stay
        # accessible at the indexed original observation and published artifacts.
        for brief, original in zip(context['new_observations'], raw.get('new_observations', [])):
            brief['research_intent'] = original.get('research_intent')
            # Curate cites Analyze by default; it revises an interpreted claim explicitly.
            brief['analysis_interpreted'] = bool((original.get('activation_evidence') or {}).get('evidence_interpretation'))
    selected = [nid for nid in dict.fromkeys(selected) if nid in nodes]
    cluster_ids = {(view.get('observations', {}).get(nid) or {}).get('cluster_id') for nid in selected}
    # A single-phase brief keeps the Parent and Anchor whole and the rest compact.
    anchor = snapshot.get('lineages', {}).get(lineage_id, {}).get('anchor')
    if focused:
        whole = {parent, ticket.get('follow_up_of'), raw.get('current_anchor'), anchor}
    elif planning:
        whole = {raw.get('current_anchor'), anchor, *raw.get('exploration_window', {}).get('node_ids', [])}
    else:
        whole = set(selected)
    context['evidence_view'] = {
        'scope': 'task', 'nodes': {nid: node_summary(nodes[nid]) if nid in whole else focused_node(nodes[nid])
                                   for nid in selected},
        'clusters': {cid: cluster_summary(c) for cid, c in view.get('clusters', {}).items() if cid in cluster_ids},
        'observations': {}, 'blueprints': {}, 'blueprint_history': {},
        'by_lineage': {lid: [nid for nid in selected if nodes[nid].get('lineage_id') == lid]
                       for lid in sorted({nodes[nid].get('lineage_id', '') for nid in selected})},
    }
    context['evidence_index'] = {
        'known_node_ids': sorted(nodes), 'known_cluster_ids': sorted(view.get('clusters', {})),
        'node_path_template': str(policy / 'nodes/{node_id}.json'),
        'observation_path_template': str(policy / 'curate/observations/{node_id}.json'),
        'published_path_template': str(policy.parent / 'nodes/{node_id}'),
        'catalog_version': version,
        'catalog_path': str(store.version_dir(version) / 'catalog.json') if version and not hypothesis_mode else None,
        'when_to_read': 'Read full intent/measurements, source or logs before asserting execution, a counterexample, equivalence or contribution. Read other indexed nodes when a cited dependency or analogy needs checking.',
        'seed_scope': 'search seeds only', 'search_seeds': list(snapshot['settings']['search_seeds']),
        'cluster_path_template': str(policy / 'curate/clusters/{cluster_id}.json'),
        'contents': {'node': 'Original intent, activation analysis, score aggregate and Parent.',
                     'observation': 'Original Curate-time state; may predate later replicas.',
                     'published': 'Immutable implementation, search seed summaries, run logs and trajectories.'},
    }
    context['catalog'] = {'version': version, 'mechanisms': [], 'evidence': [], 'contribution_gaps': [],
        'composition_status': 'reviewed' if parent in (release or {}).get('retained_compositions', {}) else 'needs_review',
        'composition_note': 'An unknown composition is an evidence gap; an empty gap list does not establish all contributions.'}
    if hypothesis_mode:
        # Roles that read real names say so; a design role's view follows the campaign.
        view = 'real' if role not in anonymity.DESIGN_ROLES else ('labelled' if anonymity.enabled(policy) else None)
        context['catalog'] = catalog_query.pointer(policy, version, view=view)
        context['evidence_index']['when_to_read'] = (
            'Read the campaign hypothesis tree. Follow a claim\'s evidence, or any node ID here, with catalog.locate '
            'to its intent, source, results, Analyze report and logs before asserting execution, a counterexample, '
            'equivalence or contribution. Ask catalog.query for history this request does not carry.')
    elif release:
        active_families = maintenance.active(release['families'])
        active_mechanisms = maintenance.active(release['mechanisms'])
        context['catalog']['family_navigation'] = [{
            'family_id': fid, 'name': excerpt(family['name'], 120),
            'question_ids': family.get('question_ids', []),
            'principle': excerpt(family.get('principle'), 240),
            'boundary': excerpt(family.get('boundary', 'Legacy boundary awaiting explicit review.'), 240),
            'mechanism_ids': sorted(mid for mid, mechanism in active_mechanisms.items() if fid in mechanism.get('family_ids', []))}
            for fid, family in sorted(active_families.items())]
        context['catalog']['research_questions'] = {qid: excerpt(row.get('question'), 240)
            for qid, row in release.get('research_questions', {}).items()}
        if not focused:
            context['catalog']['coverage'] = release.get('coverage_summary', {})
        context['catalog']['detail_path'] = str(store.version_dir(release['version']) / 'catalog.json')
        context['catalog']['mechanisms'] = [mechanism_summary(active_mechanisms[mid]) for mid in sorted(mechanisms) if mid in active_mechanisms]
        # Claims as status and reading per layer; sources and full text stay at detail_path.
        context['catalog']['evidence'] = [{**excerpt({k: e[k] for k in ('node_id', 'parent_id', 'mechanism_ids',
            'direction', 'score', 'conditions', 'gaps', 'original_round', 'interpretation_status', 'interpretation_stale') if k in e}, 500),
            'claims': {layer: excerpt({k: claim[k] for k in ('status', 'baseline_type', 'observed', 'reason')
                                       if k in claim and (k != 'observed' or isinstance(claim[k], str))}, 300)
                       for layer, claim in e.get('claims', {}).items()}} for e in related[:related_limit]]
        context['catalog']['contribution_gaps'] = [contribution_status(release, mid, parent)
            for mid in release['retained_compositions'].get(parent, [])] if parent else []
        if parent and parent not in release.get('retained_compositions', {}):
            context['catalog']['contribution_gaps'].insert(0, {'kind': 'composition_review',
                'anchor_id': parent, 'needs_evidence': True, 'owner': 'curate',
                'reason': 'Inspect retained, modified and removed components before evaluating attribution coverage.',
                'source': str(policy.parent / 'nodes' / parent / 'optimize.py')})
    handoffs = (release or {}).get('handoffs', {})
    ordered_handoffs = sorted(handoffs.items(), key=lambda pair: (
        not bool(set(pair[1].get('source_node_ids', [])) & set(selected)),
        -(pair[1].get('source', {}).get('round') or 0), pair[0]))
    # Planning reads one finding record per ID, whatever shape history stored it in.
    context['handoff'] = {k: focused_finding(as_finding(k, v)) if focused or planning
                          else excerpt(as_finding(k, v), 1200)
                          for k, v in ordered_handoffs[:related_limit]}
    context['evidence_index']['handoff_ids'] = sorted(handoffs)
    if parent in nodes:
        context['parent_intent'] = nodes[parent].get('research_intent')
    if ticket.get('research_intent') and role != 'analyze':
        context['bound_intent'] = ticket['research_intent']
    # A single-phase ticket's direction was checked against the round's other
    # positions when the portfolio was admitted; its request never changes as they bind.
    serial_designs = bool((snapshot.get('active_plan') or {}).get('serial_designs'))
    if serial_designs and role in {'idea', 'improve'}:
        context['serial_designs'] = True
    if serial_designs and role == 'improve':
        context['round_designs'] = sibling_intents(snapshot, ticket, whole_round=True)
    elif role == 'improve' and snapshot.get('campaign_status') == multilineage.SEARCH:
        context['round_designs'] = sibling_intents(snapshot, ticket, whole_round=True)
        context['sibling_questions'] = {tid: peer['question'] for tid, peer in snapshot['tickets'].items()
                                        if tid != ticket.get('ticket_id')}
    else:
        context['pending_intents'] = [] if ticket.get('single_phase') else sibling_intents(snapshot, ticket)
    context['task_research'] = {k: ticket.get(k) for k in ('goal_id', 'approach_id', 'question',
        'mechanism_ids', 'source_node_ids', 'conditions', 'rationale', 'catalog_version', 'combination')}
    context['evaluation_conditions'] = {
        'stage': ticket.get('stage', snapshot['stage']),
        'profile_epoch': snapshot.get('profile_epoch'),
        'oracle_budget_per_task': snapshot['settings'].get('oracle_budget_per_task'),
        'task_ids': snapshot['settings'].get('task_ids'),
        'search_seeds': snapshot['settings']['search_seeds'],
        'note': 'Per-ticket stage_profile is authoritative; opening deep research explicitly chooses a profile then requires its baseline.'}
    if role == 'blueprint':
        lineage = snapshot.get('lineages', {}).get(lineage_id, {})
        # Finetune's own budget: what the lineage spent before it is not charged here.
        record = snapshot.get('finetune') or {}
        cap = campaign_setting(snapshot['settings'], 'finetune_max_children')
        wave = campaign_setting(snapshot['settings'], 'finetune_wave_size')
        spent = sum(lineage.get('layer_waves', {}).values())
        used = int(record.get('children_used', 0))
        context['planning_budget'] = {'child_cap': cap, 'wave_size': wave,
            'children_used': used, 'waves_used': spent,
            'remaining_children': cap - used, 'remaining_waves': cap // wave - spent}
        context['finetune'] = {'base_node': record.get('base_node'), 'current_anchor': lineage.get('anchor')}
    if role in {'idea', 'draft'}:
        context['bound_methods'] = []
        for method in raw.get('bound_methods', []):
            if serial_designs and method.get('lineage_id') == lineage_id:
                continue
            fields = ('method_name', 'method_thesis', 'method_tags', 'differentiation',
                      'first_design', 'first_improvement_direction', 'references')
            row = excerpt({k: method[k] for k in fields if k in method}, 400)
            if serial_designs and role == 'idea':
                row.update(lineage_id=method['lineage_id'], first_design=method.get('first_design'))
            context['bound_methods'].append(row)
        context['method_catalog'] = [{
            'lineage_id': lid, 'method_name': (l.get('method_proposal') or {}).get('method_name'),
            'root_node_id': l.get('root_node'), 'anchor_id': l.get('anchor')}
            for lid, l in snapshot.get('lineages', {}).items() if l.get('method_proposal')]
    if raw.get('mode') == 'historical_review' and release:
        context['classification_index'] = {
            'families': {k: excerpt(v, 300) for k, v in release['families'].items()},
            'mechanisms': {k: {f: excerpt(v.get(f), 240) for f in ('name', 'family_ids', 'source_nodes', 'status')}
                           | {'lifecycle':v.get('lifecycle','active'), 'replaced_by':v.get('replaced_by',[])}
                           for k, v in release['mechanisms'].items()},
            'statistics': release['statistics']}
    if snapshot.get('stage') == 'research_in_depth' and persistent is not None:
        state = persistent
        context['research_state'] = {k: excerpt(state[k], config['context_text_limit']) for k in ('account', 'blocker')}
        # Live goals and routes in full; a closed one as its summary, the full
        # record staying in the immutable revision at history_path.
        # A single-phase brief keeps only its own goal and approach whole.
        own = {ticket.get('goal_id'), ticket.get('approach_id')}
        for kind, fields in CLOSED_SUMMARY.items():
            context['research_state'][kind] = {
                ident: excerpt(obj, config['context_text_limit'])
                if obj['status'] not in CLOSED and (not focused or ident in own)
                else excerpt({f: obj[f] for f in fields if f in obj}, CLOSED_TEXT_LIMIT)
                for ident, obj in state[kind].items()
                # Another goal's routes are planning context, not this ticket's.
                if not focused or kind == 'goals' or obj.get('goal_id') == ticket.get('goal_id')}
        context['research_state']['experiments'] = {
            k: (v if not (focused or planning) else {f: v.get(f) for f in ('status', 'node_id', 'goal_revision')} |
                {f: (v.get('ticket') or {}).get(f) for f in ('goal_id', 'approach_id', 'parent_node_id')} |
                {'question': excerpt((v.get('ticket') or {}).get('question'), 300)})
            for k, v in state['experiments'].items()
            if (v['status'] == 'admitted' and (not focused or k == ticket.get('ticket_id')))
            or v.get('node_id') in selected}
        context['research_state']['recent_progress'] = excerpt(
            state['progress'][-config['context_related_nodes']:], config['context_text_limit'])
        history = research.version_path(canonical_hash(state))
        context['research_state']['history_path'] = str(history) if history.is_file() else None
        context['research_state']['history_note'] = (
            'Cite this immutable revision. CURRENT.json is a mutable navigation pointer, not evidence. '
            'Ended, answered and achieved goals and approaches appear here as summaries; their full '
            'records are in this revision, and new goals and approaches may be added without limit.')
        context['research_state']['review_due'] = research.review_due(state)
        if asked == 'search_policy':
            context['bottleneck_review_recommended'] = bottleneck_due(context['research_state'])
        context['research_state']['review_settings'] = {k: config[k] for k in ('progress_review_interval_actions', 'stagnation_review_actions',
            'max_goal_dependency_depth')}
    if role in anonymity.DESIGN_ROLES and anonymity.enabled(policy):
        _withhold_raw_stores(context, policy, snapshot, version)
    if hypothesis_mode:
        if role == 'curate' and snapshot['stage'] != 'confirmation':
            context['round_experiments'] = {}
            for tid, task in snapshot.get('tickets', {}).items():
                receipt_path = policy / 'recordings' / (tid + '.json')
                receipt = read_json(receipt_path, {})
                if receipt.get('outcome'):
                    context['round_experiments'][tid] = {
                        'node_id': task.get('node_id'), 'kind': task['kind'], 'receipt': str(receipt_path),
                        'hypothesis_implications': (receipt.get('analysis') or {}).get('hypothesis_implications', [])}
        for observation in context.get('new_observations', []):
            activation = (nodes.get(observation['node_id'], {}).get('activation_evidence') or {})
            observation['hypothesis_implications'] = activation.get('hypothesis_implications', [])
        context['hypotheses'] = hypotheses.context(policy, snapshot, ticket, lineage_id, role)
        if role == 'analyze' and snapshot['stage'] != 'confirmation':
            context['hypothesis_targets'] = hypotheses.targets(snapshot, ticket)
        context['catalog'].update(role='Index of implemented experiments and their evidence.',
            when_to_query='Trace source versions, registered designs and measurements. Use --tree-node for a hypothesis.')
        context['evidence_index']['when_to_read'] = 'Trace cited experiments using catalog.locate.'
        return context
    return context


#: What apply needs besides its brief's focus: the complete bound intent and the
#: constraints it must keep. Planning history stays indexed in evidence_index.
APPLY_KEYS = ('role', 'bound_intent', 'parent_intent', 'evidence_index', 'evaluation_conditions', 'task_research',
              'suggestion_batch_size', 'minimum_mean_effect', 'blueprint', 'active_layer', 'stage',
              'comparison_parent_id', 'continuation', 'literature_basis', 'search_policy_review',
              'recovery_intent', 'recovery_repair', 'inherited_literature', 'parent_changes', 'new_assets',
              'new_dependencies', 'lineage_asset_uses', 'cached_assets', 'require_literature_review',
              'allow_method_replacement', 'hypotheses')


def apply_context(context: Mapping[str, Any]) -> dict[str, Any]:
    """Narrow a planning context to implementation, never truncating the bound intent."""
    result = {key: copy.deepcopy(context[key]) for key in APPLY_KEYS if key in context}
    intent = context.get('bound_intent') or {}
    direct = ({context.get('comparison_parent_id')} | set(intent.get('used_evidence_node_ids', []))
              | set((intent.get('literature_review') or {}).get('source_node_ids', []))) - {None}
    nodes = (context.get('evidence_view') or {}).get('nodes', {})
    result['evidence_view'] = {'scope': 'apply', 'nodes': {nid: copy.deepcopy(node) for nid, node in nodes.items()
                                                          if nid in direct}, 'clusters': {}}
    result['catalog'] = {key: (context.get('catalog') or {})[key] for key in ('version', 'detail_path', 'query', 'locate')
                         if key in (context.get('catalog') or {})}
    result['history_note'] = ('Planning history, questions and research state are indexed in evidence_index; '
                              'read a referenced record when the implementation needs it.')
    return result


def compact_focus(focus: dict[str, Any], context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    result = copy.deepcopy(focus)
    for key in ('parent', 'anchor'):
        # Idempotent: an already compact entry is never summarized again.
        if result.get(key) and not {'detail_note', 'evidence_ref', 'same_as'} & set(result[key]):
            result[key] = node_summary(result[key])
    if focus.get('parent') and focus.get('anchor') and focus['parent']['node_id'] == focus['anchor']['node_id']:
        result['anchor'] = {'node_id': focus['anchor']['node_id'], 'same_as': 'focus.parent'}
    # The currently bound method is implementation input, not historical prose.
    # Keep it complete; historical bound_methods remain compact and indexed.
    result['method_proposal'] = copy.deepcopy(focus.get('method_proposal'))
    if context:
        for key in ('parent', 'anchor'):
            node = result.get(key) or {}
            nid = node.get('node_id')
            if nid in context.get('evidence_view', {}).get('nodes', {}):
                result[key] = {'node_id': nid, 'evidence_ref': f'context.evidence_view.nodes.{nid}'}
    if result.get('active_layer'):
        result['active_layer'] = excerpt(result['active_layer'], 1000)
    return result
