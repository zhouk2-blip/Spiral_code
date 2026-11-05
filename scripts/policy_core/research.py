"""Persistent Research in Depth goals, approaches and oracle accounting.

The selected lineage and global constraints belong to the campaign. Search
Policy can revise local routes, not those authorities. State transitions are
validated before a content-addressed revision is made visible.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from . import ProtocolError, canonical_hash, finite_float, read_json, utc_now, write_json
from . import anonymity
from .catalog import DEFAULTS, CatalogStore, resolve_reference


def evidence_revision(entry: Mapping[str, Any]) -> str:
    """Scientific content, independent of catalog names and publication time."""
    contribution = entry.get('contribution')
    if contribution:
        contribution = {k: v for k, v in contribution.items()
                        if k not in {'resolved_target_mechanism_ids', 'target_identity_unresolved'}}
    return canonical_hash({
        'receipts': entry.get('evidence_revision', entry.get('source_hash')),
        'claims': entry.get('claims'), 'score': entry.get('score'),
        'contribution': contribution, 'conditions': entry.get('conditions'),
    })


#: Evidence-backed reasons to end a direction. One refuted intervention, a low
#: score or a technical failure is not one: it ends a prediction, not a route.
STOP_CATEGORIES = {'hard_constraint_unsatisfiable', 'core_mechanism_refuted', 'goal_completed', 'no_supported_adjustment'}
#: A goal is completed by answering or achieving it, never by ending it.
GOAL_STOP_CATEGORIES = STOP_CATEGORIES - {'goal_completed'}
#: Layers where a counterexample contradicts a mechanism, as opposed to its score or its execution.
SCIENTIFIC_LAYERS = ('direct_behavior', 'downstream_behavior', 'contribution')


def scientific_refutation(entry: Mapping[str, Any]) -> bool:
    """The mechanism ran and the evidence contradicts it, not merely a lower score."""
    claims = entry.get('claims') or {}
    if (claims.get('execution') or {}).get('status') == 'counterexample':
        return False  # the mechanism never ran: a technical failure, not a refutation
    return ((entry.get('latest') or {}).get('mechanism_result') == 'refuted'
            or any((claims.get(layer) or {}).get('status') == 'counterexample' for layer in SCIENTIFIC_LAYERS))


class ResearchStore:
    def __init__(self, policy: Path, lineage_id: str, config: Mapping[str, Any] | None = None):
        self.policy = Path(policy)
        self.root = Path(policy) / 'research' / lineage_id
        self.lineage_id = lineage_id
        self.config = {**DEFAULTS, **dict(config or {})}

    def load(self) -> dict[str, Any]:
        pointer = read_json(self.root / 'CURRENT.json')
        if pointer:
            state = read_json(self.root / 'versions' / (pointer['version'] + '.json'))
            if not state or canonical_hash(state) != pointer['version']:
                raise ProtocolError('research revision is incomplete or corrupted')
            return state
        return {'schema_version': 1, 'lineage_id': self.lineage_id, 'goals': {}, 'approaches': {},
                'experiments': {}, 'history': [], 'progress': [], 'blocker': None,
                'account': {'admitted_actions': 0, 'completed_actions': 0, 'oracle_reserved': 0,
                            'oracle_spent': 0, 'last_review_action': 0, 'last_progress_action': 0}}

    def save(self, state: Mapping[str, Any]) -> str:
        version = canonical_hash(state)
        path = self.root / 'versions' / (version + '.json')
        if not path.exists():
            write_json(path, state)
        write_json(self.root / 'CURRENT.json', {'version': version})
        return version

    def review_due(self, state: Mapping[str, Any] | None = None) -> list[str]:
        state = state or self.load()
        account = state['account']; reasons = []
        if account['completed_actions'] - account['last_review_action'] >= self.config['progress_review_interval_actions']:
            reasons.append('scheduled progress review')
        if account['completed_actions'] - max(account['last_progress_action'], account['last_review_action']) >= self.config['stagnation_review_actions']:
            reasons.append('no new supported learning or performance progress')
        return reasons

    def update(self, changes: Mapping[str, Any], evidence: Mapping[str, Any], catalog_version: str,
               *, persist: bool = True, findings: Mapping[str, Any] | None = None,
               labels: Mapping[str, str] | None = None) -> dict[str, Any]:
        state = self.load()
        change_id = canonical_hash({'changes': changes, 'catalog': catalog_version})
        if any(event.get('change_id') == change_id for event in state['history']):
            return state
        goals, routes = state['goals'], state['approaches']
        if self.review_due(state) and not changes.get('review'):
            raise ProtocolError('a due progress review must record a decision and reason')
        revised = set()
        for supplied in [*changes.get('goals', []), *changes.get('approaches', [])]:
            # A research object built on a Curate finding cites that finding's stable ID.
            if findings is not None and set(supplied.get('finding_ids', [])) - set(findings):
                raise ProtocolError('research object cites an unknown Curate finding')
        for supplied in changes.get('goals', []):
            g = copy.deepcopy(supplied); gid = g['goal_id']
            for key in ('question', 'global_relation', 'sources', 'criteria', 'scope'):
                if not g.get(key):
                    raise ProtocolError(f'goal requires {key}')
            if g.get('kind') not in {'question', 'performance'}:
                raise ProtocolError('goal kind must distinguish a question from performance')
            if set(g['sources']) - set(evidence):
                raise ProtocolError('goal cites unknown evidence')
            if g['kind'] == 'performance' and not any(c.get('kind') == 'score' for c in g['criteria']):
                raise ProtocolError('performance goal requires a measurable score criterion')
            if any(c.get('kind') not in {'evidence', 'score'} or not c.get('criterion_id') or not c.get('description') for c in g['criteria']):
                raise ProtocolError('goal criteria must be explicit')
            if any(c['kind'] == 'evidence' and c.get('evidence_layer') not in
                   {'execution', 'direct_behavior', 'downstream_behavior', 'score', 'contribution'} for c in g['criteria']):
                raise ProtocolError('register the evidence layer each scientific criterion must answer')
            for criterion in g['criteria']:
                if criterion.get('evidence_layer') == 'contribution':
                    if (not criterion.get('mechanism_ids') or criterion.get('contribution_scope') not in {'component','joint'}
                            or not criterion.get('conditions')):
                        raise ProtocolError('contribution criterion requires explicit mechanisms, component/joint scope and conditions')
                    if criterion['contribution_scope'] == 'component' and len(criterion['mechanism_ids']) != 1:
                        raise ProtocolError('an individual component criterion must target one mechanism')
            old = goals.get(gid)
            if gid in routes:
                raise ProtocolError('goal and approach IDs must be distinct')
            revision = old['revision'] if old else 1
            if old and labels and all(anonymity.same(g[k], old[k], labels) for k in ('criteria', 'scope', 'question', 'kind')):
                # Search Policy restated the goal from its labelled request: keep the frozen text.
                g = {**g, **{k: old[k] for k in ('criteria', 'scope', 'question', 'kind')}}
            if old and any(g[k] != old[k] for k in ('criteria', 'scope', 'question', 'kind')):
                if not changes.get('reason'):
                    raise ProtocolError('goal criteria revision requires a reason')
                revision += 1; revised.add(gid)
                state['history'].append({'event': 'criteria_revised', 'goal_id': gid,
                                         'previous': copy.deepcopy(old), 'reason': changes['reason']})
            goals[gid] = {**(old or {}), **g, 'revision': revision,
                          'status': 'open' if not old or gid in revised else old['status'],
                          'account_id': self.lineage_id, 'depends_on': g.get('depends_on', [])}
        for supplied in changes.get('approaches', []):
            a = copy.deepcopy(supplied); aid = a['approach_id']
            if aid in goals:
                raise ProtocolError('goal and approach IDs must be distinct')
            if a.get('goal_id') not in goals:
                raise ProtocolError('approach has no goal')
            for key in ('idea', 'next_discriminator', 'reason'):
                if not a.get(key):
                    raise ProtocolError(f'approach requires {key}')
            if (set(a.get('sources', [])) | set(a.get('support_node_ids', [])) |
                set(a.get('counterexample_node_ids', []))) - set(evidence):
                raise ProtocolError('approach cites unknown evidence')
            old = routes.get(aid, {})
            if old and old['goal_id'] != a['goal_id']:
                raise ProtocolError('approach goal identity cannot be reassigned')
            routes[aid] = {**old, **a, 'status': old.get('status', 'active'),
                           'account_id': self.lineage_id, 'depends_on': a.get('depends_on', [])}
        self._dependencies(goals, routes)
        for aid, route in routes.items():
            for other in route.get('reuses_approach_ids', []) + route.get('combines_approach_ids', []):
                if other == aid or other not in routes:
                    raise ProtocolError('result reuse requires another known approach')
        completing = []
        for transition in changes.get('transitions', []):
            ident = transition['id']; obj = goals.get(ident) or routes.get(ident)
            if obj is None or not transition.get('reason'):
                raise ProtocolError('transition requires a known target and reason')
            status = transition['status']
            if status not in {'active', 'open', 'suspended', 'blocked', 'ended', 'answered', 'achieved'}:
                raise ProtocolError('unknown research status')
            if (ident in goals and status == 'active') or (ident in routes and status == 'open'):
                raise ProtocolError('goals reopen as open; approaches resume as active')
            if ident in goals and status in {'answered', 'achieved'}:
                if ident in revised:
                    raise ProtocolError('revising criteria cannot simultaneously complete the original goal')
                expected = 'answered' if obj['kind'] == 'question' else 'achieved'
                if status != expected:
                    raise ProtocolError('answering a question is distinct from performance achievement')
                self._completion(obj, transition, evidence, catalog_version)
            elif ident in routes and status in {'answered', 'achieved'}:
                raise ProtocolError('end an approach with a reason; assess the goal separately')
            if status == 'ended':
                basis = transition.get('stop_basis') or {}
                self._stop_basis(ident, ident in goals, basis, evidence)
                if basis['category'] == 'goal_completed':
                    completing.append((ident, obj['goal_id']))
                obj['stop_basis'] = copy.deepcopy(basis)
            obj['status'] = status
            obj['status_reason'] = transition['reason']
            if transition.get('assessment'):
                obj['assessment'] = copy.deepcopy(transition['assessment'])
                obj['assessment_sources'] = {nid: evidence_revision(evidence[nid])
                    for row in transition['assessment'].get('criteria', []) for nid in row.get('source_nodes', [])}
        for ident, gid in completing:
            if goals[gid]['status'] not in {'answered', 'achieved'}:
                raise ProtocolError(f'approach {ident} ends as goal_completed, but goal {gid} is not answered or '
                                    'achieved; answer or achieve the goal with its assessment first')
        # A progress claim must cite a new source revision and an explicit outcome.
        seen = {p['evidence_key'] for p in state['progress']}
        seen_tokens = {token for p in state['progress'] for token in p.get('evidence_tokens', [])}
        for progress in changes.get('progress', []):
            refs = progress.get('source_nodes', [])
            if not refs or set(refs) - set(evidence) or not progress.get('finding'):
                raise ProtocolError('progress needs a finding and known source nodes')
            if progress.get('kind') not in {'performance', 'counterexample', 'condition', 'measurement', 'control'}:
                raise ProtocolError('unsupported progress kind')
            if progress.get('kind') != 'performance' and any(evidence[n].get('interpretation_stale') for n in refs):
                raise ProtocolError('stale interpretations cannot establish new learning progress')
            if progress.get('kind') == 'performance' and not any(
                evidence[n].get('score', {}).get('paired_complete') and
                (finite_float(evidence[n]['score'].get('paired_mean_delta')) or 0) > 0 for n in refs):
                raise ProtocolError('performance progress needs a positive complete paired result')
            if progress.get('kind') == 'counterexample' and not any(
                c.get('status') in {'counterexample', 'mixed'}
                for n in refs for c in evidence[n].get('claims', {}).values()):
                raise ProtocolError('counterexample progress needs an interpreted counterexample')
            if progress.get('kind') in {'condition', 'measurement', 'control'} and not any(
                c.get('status') in {'supported', 'counterexample', 'mixed'}
                for n in refs for layer, c in evidence[n].get('claims', {}).items() if layer != 'score'):
                raise ProtocolError('learning progress needs interpreted behavioral evidence')
            tokens = {canonical_hash({'node_id': nid, 'revision': evidence_revision(evidence[nid])}) for nid in refs}
            key = canonical_hash(sorted(tokens))
            if key not in seen and tokens - seen_tokens:
                state['progress'].append({**progress, 'evidence_key': key, 'evidence_tokens': sorted(tokens),
                                          'catalog_version': catalog_version})
                state['account']['last_progress_action'] = state['account']['completed_actions']
                seen.add(key)
                seen_tokens.update(tokens)
        review = changes.get('review')
        if review:
            if review.get('decision') not in {'continue', 'validate', 'alternative', 'prerequisite', 'combine', 'suspend', 'redirect', 'blocked'} or not review.get('reason'):
                raise ProtocolError('progress review requires a decision and reason')
            state['account']['last_review_action'] = state['account']['completed_actions']
            state['blocker'] = review['reason'] if review['decision'] == 'blocked' else None
        state['evidence_index'] = {nid: {'source_hash': e.get('source_hash'), 'research_revision': evidence_revision(e),
            'parent_id': e.get('parent_id'), 'mechanism_ids': e.get('mechanism_ids', []),
            'contribution_identity_ambiguous': (e.get('contribution') or {}).get('target_identity_unresolved', False)}
            for nid, e in evidence.items()}
        state['catalog_version'] = catalog_version
        state['history'].append({'event': 'policy_update', 'change_id': change_id,
                                 'catalog_version': catalog_version, 'changes': copy.deepcopy(changes), 'at': utc_now()})
        if persist:
            self.save(state)
        return state

    @staticmethod
    def _stop_basis(ident, is_goal, basis, evidence):
        """Ending a direction needs evidence of the direction's own scope.

        A refuted intervention, a low score or one Child's falsifier ends that
        prediction, not the approach or goal it was planned under.
        """
        allowed = GOAL_STOP_CATEGORIES if is_goal else STOP_CATEGORIES
        cited = basis.get('evidence_node_ids') or []
        if (basis.get('category') not in allowed or not cited or set(cited) - set(evidence)
                or not str(basis.get('scope') or '').strip()):
            raise ProtocolError(
                f'ending {ident} needs a stop_basis citing known evidence: a category ('
                + ', '.join(sorted(allowed)) + ') and a scope explaining why that evidence covers the whole '
                'direction, not only the interventions tested; a low score, a technical failure or one '
                "intervention's falsifier does not end it. Suspend or block a route that is waiting")
        if basis['category'] == 'core_mechanism_refuted' and not any(
                scientific_refutation(evidence[nid]) for nid in cited):
            raise ProtocolError(
                f'ending {ident} as core_mechanism_refuted needs a cited node where the mechanism ran and the '
                'evidence contradicts it (a refuted result, or a counterexample at a behavior or contribution '
                'layer); a score shortfall or a technical failure is a different outcome')

    def _dependencies(self, goals, routes):
        objects = {**goals, **routes}
        def walk(ident, ancestors):
            if ident in ancestors:
                raise ProtocolError('research dependency cycle')
            if len(ancestors) >= self.config['max_goal_dependency_depth']:
                raise ProtocolError('research prerequisite depth limit')
            for edge in objects[ident].get('depends_on', []):
                target = edge.get('id')
                if target not in objects or not edge.get('obstacle') or not edge.get('decision_effect'):
                    raise ProtocolError('dependency must name the obstacle and how its result changes the next decision')
                if edge.get('relation','requires') == 'reference':
                    continue
                acceptance = edge.get('acceptance') or {}
                if target not in goals or not acceptance.get('criterion_id') or not acceptance.get('conclusions'):
                    raise ProtocolError('required prerequisite must name a goal criterion and acceptable evidence outcomes')
                if acceptance['criterion_id'] not in {c['criterion_id'] for c in goals[target]['criteria']}:
                    raise ProtocolError('required prerequisite names an unknown criterion')
                walk(target, ancestors + [ident])
        for ident in objects:
            walk(ident, [])

    def _completion(self, goal, transition, evidence, catalog_version=None):
        assessment = transition.get('assessment', {})
        if assessment.get('criteria_revision') != goal['revision']:
            raise ProtocolError('completion must assess the current criteria revision')
        rows = {row['criterion_id']: row for row in assessment.get('criteria', [])}
        for criterion in goal['criteria']:
            row = rows.get(criterion['criterion_id'], {})
            refs = row.get('source_nodes', [])
            if not refs or set(refs) - set(evidence) or not row.get('reason'):
                raise ProtocolError('each criterion needs direct evidence, not child-goal completion')
            if criterion['kind'] == 'score':
                threshold = finite_float(criterion.get('minimum_delta'))
                if threshold is None or not criterion.get('parent_id'):
                    raise ProtocolError('performance criterion needs a threshold and Parent')
                if not any(evidence[nid].get('score', {}).get('paired_complete') and
                           evidence[nid].get('parent_id') == criterion['parent_id'] and
                           finite_float(evidence[nid]['score'].get('paired_mean_delta')) is not None and
                           evidence[nid]['score']['paired_mean_delta'] >= threshold for nid in refs):
                    raise ProtocolError('recorded matched scores do not meet the performance criterion')
            elif row.get('conclusion') not in {'supported', 'counterexample', 'bounded_answer'}:
                raise ProtocolError('scientific answer requires an explicit evidence conclusion')
            else:
                layer = row.get('evidence_layer')
                if layer not in {'execution', 'direct_behavior', 'downstream_behavior', 'contribution', 'score'}:
                    raise ProtocolError('scientific answer must identify its evidence layer')
                if layer != criterion['evidence_layer']:
                    raise ProtocolError('completion evidence layer differs from the registered criterion')
                if any(evidence[n].get('interpretation_stale') for n in refs):
                    raise ProtocolError('stale interpretations must be reviewed before answering a current research question')
                acceptable = ({'supported', 'counterexample', 'mixed'} if row['conclusion'] == 'bounded_answer'
                              else {row['conclusion'], 'mixed'})
                if not any(evidence[n].get('claims', {}).get(layer, {}).get('status') in acceptable for n in refs):
                    raise ProtocolError('the cited evidence does not support the claimed scientific answer')
                if layer == 'contribution':
                    targets = set(criterion.get('mechanism_ids', []))
                    catalog_path = self.policy / 'catalog/versions' / str(catalog_version) / 'catalog.json'
                    if catalog_path.is_file():
                        release = CatalogStore(self.policy).load(catalog_version)
                        resolved = [resolve_reference(release, ref) for ref in targets]
                        if any(len(group) != 1 for group in resolved):
                            raise ProtocolError('registered contribution identity is missing or split; revise its scope explicitly')
                        targets = {mid for group in resolved for mid in group}
                    if not targets or criterion.get('contribution_scope') not in {'component','joint'} or not criterion.get('conditions'):
                        raise ProtocolError('contribution criterion requires explicit mechanisms, scope and conditions')
                    for nid in refs:
                        contribution = evidence[nid].get('contribution') or {}
                        if contribution.get('target_identity_unresolved'):
                            raise ProtocolError('split contribution identity requires semantic review before completion')
                        measured_targets = set(contribution.get('resolved_target_mechanism_ids', contribution.get('target_mechanism_ids', [])))
                        joint = contribution.get('conclusion') == 'interaction' or len(measured_targets) > 1
                        if joint and (criterion.get('contribution_scope') != 'joint' or targets != measured_targets):
                            raise ProtocolError('joint contribution cannot answer a component criterion')
                        if targets and targets != measured_targets:
                            raise ProtocolError('contribution evidence does not target the registered mechanisms')
                        if contribution.get('conclusion') == 'unresolved':
                            raise ProtocolError('unresolved contribution cannot answer the registered criterion')
            for nid in refs:
                entry = evidence[nid]
                if criterion.get('parent_id') and entry.get('parent_id') != criterion['parent_id']:
                    raise ProtocolError('criterion evidence uses a different Parent')
                if criterion.get('conditions') and not set(criterion['conditions']) <= set(entry.get('conditions', [])):
                    raise ProtocolError('criterion applicability conditions are not established')

    def admit(self, tickets: list[Mapping[str, Any]], *, oracle_per_ticket: int,
              state: dict[str, Any] | None = None, persist: bool = True) -> dict[str, Any]:
        state = copy.deepcopy(state or self.load())
        if oracle_per_ticket < 0:
            raise ProtocolError('negative oracle reservation')
        if len({t['ticket_id'] for t in tickets}) != len(tickets):
            raise ProtocolError('duplicate research ticket identity')
        for ticket in tickets:
            old = state['experiments'].get(ticket['ticket_id'])
            if old and canonical_hash(old['ticket']) != canonical_hash(ticket):
                raise ProtocolError('an admitted research ticket is immutable')
        new = [t for t in tickets if t['ticket_id'] not in state['experiments']]
        account = state['account']
        if new and self.review_due(state):
            raise ProtocolError('research review required: ' + '; '.join(self.review_due(state)))
        for ticket in new:
            if ticket.get('kind') == 'baseline':
                state['experiments'][ticket['ticket_id']] = {
                    'ticket': copy.deepcopy(dict(ticket)), 'status': 'admitted',
                    'reserved_oracle': oracle_per_ticket, 'node_id': None, 'goal_revision': None,
                    'purpose': 'mandatory profile comparison baseline; no scientific goal completion'}
                continue
            goal = state['goals'].get(ticket.get('goal_id'))
            approach = state['approaches'].get(ticket.get('approach_id'))
            if not goal or not approach or approach['goal_id'] != goal['goal_id']:
                raise ProtocolError('ticket must identify a persistent goal and its approach')
            if goal['status'] != 'open' or approach['status'] != 'active':
                raise ProtocolError('ticket targets an inactive goal or approach')
            self._admissible_dependencies(state, goal)
            self._admissible_dependencies(state, approach)
            for key in ('question', 'catalog_version', 'rationale', 'source_node_ids', 'conditions', 'mechanism_ids'):
                if not ticket.get(key):
                    raise ProtocolError(f'research ticket requires {key}')
            if ticket['catalog_version'] != state.get('catalog_version'):
                raise ProtocolError('ticket must use the reviewed, frozen catalog version')
            if set(ticket['source_node_ids']) - set(state.get('evidence_index', {})):
                raise ProtocolError('ticket cites unknown research evidence')
            combination = ticket.get('combination')
            if combination and (len(combination.get('source_node_ids', [])) < 2 or
                                any(not combination.get(k) for k in ('compatibility', 'known_interactions', 'predicted_behavior', 'validation'))):
                raise ProtocolError('combination requires sources, compatibility, interactions and a validation plan')
            if combination and set(combination['source_node_ids']) - set(state.get('evidence_index', {})):
                raise ProtocolError('combination cites unknown source evidence')
            for other in new:
                if other is ticket:
                    break
                if (other.get('parent_node_id') == ticket.get('parent_node_id') and
                    set(other.get('mechanism_ids', [])) == set(ticket['mechanism_ids']) and
                    not ticket.get('parallel_rationale')):
                    raise ProtocolError('parallel work on the same mechanisms requires a complementary experiment rationale')
            state['experiments'][ticket['ticket_id']] = {
                'ticket': copy.deepcopy(dict(ticket)), 'status': 'admitted', 'reserved_oracle': oracle_per_ticket,
                'node_id': None, 'goal_revision': goal['revision']}
        account['admitted_actions'] += len(new)
        account['oracle_reserved'] += len(new) * oracle_per_ticket
        if persist:
            self.save(state)
        return state

    def _admissible_dependencies(self, state, obj, seen=()):
        """An answered prerequisite may have the wrong answer for this route."""
        for edge in obj.get('depends_on', []):
            if edge.get('relation', 'requires') == 'reference':
                continue
            target = state['goals'].get(edge['id'])
            if not target or target['goal_id'] in seen:
                raise ProtocolError('invalid required prerequisite')
            assessment = target.get('assessment', {})
            acceptance = edge.get('acceptance') or {}
            row = next((r for r in assessment.get('criteria', [])
                        if r['criterion_id'] == acceptance.get('criterion_id')), {})
            if (target['status'] not in {'answered','achieved'} or
                    assessment.get('criteria_revision') != target['revision'] or
                    row.get('conclusion') not in acceptance.get('conclusions', [])):
                raise ProtocolError('required prerequisite outcome is not satisfied for this approach')
            if not row.get('source_nodes') or any(
                    target.get('assessment_sources', {}).get(nid) != state.get('evidence_index', {}).get(nid, {}).get('research_revision')
                    for nid in row['source_nodes']):
                raise ProtocolError('required prerequisite evidence changed or lacks a verified assessment')
            if row.get('evidence_layer') == 'contribution' and any(
                    state['evidence_index'][nid].get('contribution_identity_ambiguous') for nid in row['source_nodes']):
                raise ProtocolError('required prerequisite contribution identity needs review after a split')
            self._admissible_dependencies(state, target, (*seen,target['goal_id']))

    def absorb(self, tickets: Mapping[str, Any], nodes: Mapping[str, Any],
               replicas: Mapping[str, Any] | None = None) -> dict[str, Any]:
        state = self.load()
        for tid, experiment in state['experiments'].items():
            ticket = tickets.get(tid, {})
            if experiment['status'] != 'admitted' or ticket.get('status') not in {'completed', 'failed', 'cancelled'}:
                continue
            node = nodes.get(ticket.get('node_id'), {})
            # Missing receipts cannot refund consumed capacity after a failure.
            spent = int(node.get('oracle_usage') if node.get('oracle_usage') is not None else
                        (0 if ticket.get('status') == 'cancelled' and (ticket.get('slot') is None or not ticket.get('execution_started'))
                         else experiment['reserved_oracle']))
            by_seed = (replicas or {}).get(ticket.get('node_id'), {})
            receipt_seeds = [by_seed.get(str(seed)) for seed in ticket.get('seeds', [])]
            exact_receipts = bool(receipt_seeds) and all(
                r and r['oracle_receipt'].get('total_calls') is not None and
                r.get('accepted_ticket_id', tid) == tid for r in receipt_seeds)
            if exact_receipts:
                spent = sum(r['oracle_receipt']['total_calls'] for r in receipt_seeds)
            elif any(r and r['oracle_receipt'].get('total_calls') is None for r in receipt_seeds):
                spent = max(spent, experiment['reserved_oracle'])
            # A replication pays for this ticket's seeds, never the node's entire accumulated panel.
            if ticket.get('kind') in {'replication', 'baseline'} and not exact_receipts:
                spent = min(spent, experiment['reserved_oracle'])
            experiment.update(status=ticket['status'], node_id=ticket.get('node_id'), oracle_spent=spent,
                              spend_basis='ticket_seed_receipts' if exact_receipts else 'node_receipts_or_conservative_reservation',
                              outcome={'mechanism_result': node.get('mechanism_result'),
                                       'anchor_eligibility': node.get('anchor_eligibility')})
            if ticket.get('status') != 'cancelled' or ticket.get('execution_started'):
                # A ticket cancelled before execution tested nothing, so it neither
                # counts toward a scheduled review nor toward stagnation.
                state['account']['completed_actions'] += 1
            state['account']['oracle_reserved'] -= experiment['reserved_oracle']
            state['account']['oracle_spent'] += spent
        for objects, key in ((state['goals'], 'goal_id'), (state['approaches'], 'approach_id')):
            for ident, obj in objects.items():
                experiments = [e for e in state['experiments'].values() if e['ticket'].get(key) == ident]
                obj['investment'] = {'actions': len(experiments),
                    'oracle_spent': sum(e.get('oracle_spent', 0) for e in experiments),
                    'oracle_reserved': sum(e['reserved_oracle'] for e in experiments if e['status'] == 'admitted')}
                obj['attempted_nodes'] = [e['node_id'] for e in experiments if e.get('node_id')]
        self.save(state)
        return state
