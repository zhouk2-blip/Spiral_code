"""Research-agent dispatch, contracts, and validation.

Every research role reaches the campaign through one interface, so the protocol
validates Blueprint, Curate, and both of the Search Policy's decisions, its
experiment portfolio and its Anchor selection, the same way. Two adapters sit at this seam: a file handoff used in production,
where the orchestrator runs the subagent, and a deterministic fake used by
fixtures and tests.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Callable, Mapping

from . import agent_outputs, anonymity, hypotheses, literature
from .catalog import LAYERS, check_search_source
from .campaign import validate_anchor_decision
from .exploration import check_end_decision, refuse_retunes

from . import (
    ProtocolError,
    TERMINAL_TICKET_STATES,
    canonical_hash,
    read_json,
    output_example,
    reraise_as,
    utc_now,
    validate_payload,
    write_json,
)

ROLE_PAYLOADS: dict[str, str] = {
    "idea": "method_proposal",
    "draft": "research_intent",
    "improve": "research_intent",
    "debug": "research_intent",
    "analyze": "analysis_report",
    "blueprint": "layer_blueprint",
    "curate": "curate_report",
    "search_policy": "search_policy",
}

# Every agent payload is a closed schema, so a decision that restates a frozen
# evaluation rule is already rejected as an unknown field. No second guard.


class AgentContractError(ProtocolError):
    """Raised when an agent decision violates its contract or cites bad evidence."""


class PendingAgentDecision(ProtocolError):
    """Raised when a dispatched role has not yet returned its decision."""

    def __init__(self, role: str, request_path: Path, response_path: Path) -> None:
        super().__init__(
            f"role {role} has no decision yet; run the subagent against "
            f"{request_path} and write its JSON to {response_path}"
        )
        self.role = role
        self.request_path = request_path
        self.response_path = response_path


class FileAdapter:
    """Production adapter: a request document in, a decision document out."""

    name = "file"

    def __init__(self, root: Path) -> None:
        self.requests = Path(root) / "requests"
        self.responses = Path(root) / "responses"

    def locate(self, role: str, context: Mapping[str, Any]) -> tuple[Path, Path]:
        key = f"{role}-{canonical_hash(context)[:12]}"
        return self.requests / f"{key}.json", self.responses / f"{key}.json"

    def __call__(self, role: str, context: Mapping[str, Any]) -> dict[str, Any]:
        request_path, response_path = self.locate(role, context)
        if not request_path.is_file():
            kind = payload_kind(role, context)
            schema = agent_outputs.schema_name(role, kind)
            request = {"role": role, "payload_kind": kind, "output_schema": schema,
                       "context": dict(context), "response_path": str(response_path), "requested_at": utc_now()}
            if role == 'search_policy':
                request['output_example'] = output_example(schema, context)
            write_json(request_path, request)
        decision = read_json(response_path)
        if not isinstance(decision, dict):
            raise PendingAgentDecision(role, request_path, response_path)
        return decision


#: Curate request modes that answer with another payload than ``curate_report``.
CURATE_MODES = {'historical_review': 'catalog_review'}

#: The Search Policy's second duty. At a prescribed boundary it is asked, in this
#: mode, to select the Anchor from a frozen Eligible Shortlist, and answers with
#: an ``anchor_decision``. Arranging each experiment's Parent and change is its
#: ordinary request, answered with a ``search_policy`` portfolio. The two stay
#: separate decisions under separate contracts: a portfolio never moves the
#: Anchor, and an Anchor selection never plans an experiment.
ANCHOR_SELECTION = 'anchor_selection'
SEARCH_POLICY_MODES = {ANCHOR_SELECTION: 'anchor_decision', 'method_research': 'method_research',
                       'experiment_planning': 'search_policy', 'parent_selection': 'parent_selection'}


def payload_kind(role: str, context: Mapping[str, Any]) -> str:
    """Curate's historical_review mode answers with a catalog review; the Search Policy's anchor_selection mode with an Anchor decision; every
    other request with its role's payload."""
    if role == 'curate' and context.get('mode') in CURATE_MODES:
        return CURATE_MODES[context['mode']]
    if role == 'search_policy' and context.get('mode') in SEARCH_POLICY_MODES:
        return SEARCH_POLICY_MODES[context['mode']]
    return ROLE_PAYLOADS[role]


def selecting_anchor(role: str, context: Mapping[str, Any]) -> bool:
    """Whether this request asks the Search Policy for an Anchor selection."""
    return role == 'search_policy' and context.get('mode') == ANCHOR_SELECTION


def request(
    role: str,
    context: Mapping[str, Any],
    adapter: Callable[[str, Mapping[str, Any]], Mapping[str, Any]],
    *,
    sources_root: Path | str | None = None,
) -> dict[str, Any]:
    """Dispatch one research role and return its validated structured decision."""
    if role not in ROLE_PAYLOADS:
        raise AgentContractError(f"unknown research role {role}")
    decision = adapter(role, context)
    try:
        return validate(role, decision, context, sources_root=sources_root)
    except ProtocolError as exc:
        # The refusal names the request it answers, so the role can correct its
        # response in place; the error keeps its own type.
        if isinstance(adapter, FileAdapter):
            exc.role = role
            exc.request_path, exc.response_path = adapter.locate(role, context)
        raise


def validate(
    role: str,
    decision: Mapping[str, Any],
    context: Mapping[str, Any],
    *,
    sources_root: Path | str | None = None,
) -> dict[str, Any]:
    """Validate one decision against its schema and the supplied evidence.

    ``sources_root`` is the run directory a citation is relative to. Supplied,
    every cited evidence file is checked where the role can still correct it.
    """
    kind = payload_kind(role, context)
    payload = validate_payload(kind, agent_outputs.bind(role, kind, decision), label=f"{role} decision")
    if sources_root is not None:
        _check_cited_sources(kind, payload, sources_root)
    if context.get('hypotheses'):
        _check_hypothesis_contract(role, kind, payload, context)
    if context.get('serial_designs') and role in {'idea', 'improve'} and kind in {'method_proposal', 'research_intent'}:
        _check_decision_contrast(role, payload, context)
    if kind in {'parent_selection', 'method_research'}:
        return payload
    if kind == 'anchor_decision':
        _check_anchor_decision(payload, context)
        return payload
    if kind != ROLE_PAYLOADS[role]:
        _check_historical_review(payload, context)
        return payload
    checker = {
        "improve": _check_intent,
        "draft": _check_intent,
        "debug": _check_intent,
        "analyze": _check_analysis,
        "blueprint": _check_blueprint,
        "curate": _check_curate,
        "search_policy": _check_search_policy,
    }.get(role)
    if checker is not None:
        checker(payload, context)
    return payload


def _check_decision_contrast(role, payload, context):
    """Require a same-input difference against a bound direction or a same-Parent peer."""
    if role == 'idea':
        eligible = {m['lineage_id'] for m in context['bound_methods']}
    else:
        peers = [p for p in context['round_designs'] if p['parent_node_id'] == context['comparison_parent_id']]
        eligible = {p['design_ref'] for p in peers}
        computation = payload['design_comparison']['candidate_computation'].split()
        for peer in peers:
            if computation == (peer.get('candidate_computation') or '').split():
                raise AgentContractError(f"same candidate computation already bound on this Parent: {peer['design_ref']}")
    contrast = payload.get('decision_contrast')
    if not eligible and contrast is None:
        return
    if not contrast or contrast['against'] not in eligible:
        raise AgentContractError('decision_contrast must cite a current comparable design; '
                                 f'available references: {sorted(eligible)}')
    prior, proposed = contrast['prior_output'], contrast['proposed_output']
    if isinstance(prior, str) != isinstance(proposed, str):
        raise AgentContractError('decision_contrast must compare two labels or two numeric values on the same scale')
    example = contrast['shared_input'].strip()
    if isinstance(prior, str):
        prior, proposed = prior.strip(), proposed.strip()
        if any(not label or label not in example for label in (prior, proposed)):
            raise AgentContractError('define both output labels in the shared input of decision_contrast')
        prior, proposed = prior.casefold(), proposed.casefold()
    elif any(isinstance(value, float) and not math.isfinite(value) for value in (prior, proposed)):
        raise AgentContractError('decision_contrast needs finite numeric state updates')
    if not example or prior == proposed:
        raise AgentContractError('decision_contrast needs one shared input with different decisions or state updates')


def _check_hypothesis_contract(role, kind, payload, context):
    tree = context['hypotheses']
    if kind == 'method_proposal':
        hypotheses.require_keys(payload, ('references', 'initial_hypothesis', 'source_evidence',
                                          'transfer_rationale', 'first_design'), 'Idea')
        if not any(s.get('url') and s['kind'] in ('paper', 'repository', 'documentation')
                   for s in payload['references']):
            raise AgentContractError('Idea needs a traceable primary reference')
    elif kind == 'research_intent' and not context.get('recovery_intent'):
        if 'catalog_selection' in payload:
            raise AgentContractError('register hypothesis IDs and evidence in the scientific design')
        hypotheses.require_keys(payload, ('hypothesis_ids', 'design_comparison'), 'design')
        if set(payload['used_evidence_node_ids']) - _known_nodes(context):
            raise AgentContractError('design cites unknown experiment evidence')
    elif kind == 'method_research':
        if 'account' in payload:
            if tree.get('review_due') and tree.get('account_revision'):
                if (canonical_hash(payload['account']) == tree['account_revision']
                        or not payload['account']['source_node_ids']):
                    raise AgentContractError('method review must update the account with cited experiment evidence')
            if not payload['account']['claims'] and len(tree['frontier']) == 1:
                raise AgentContractError('initial method research needs a candidate hypothesis')
        elif tree.get('review_due') or payload['reuse_revision'] != tree.get('account_revision'):
            raise AgentContractError('method review requires a substantive account')
    elif kind == 'search_policy' and context.get('mode') == 'experiment_planning':
        if payload.get('method_account_revision') != tree['account_revision']:
            raise AgentContractError('portfolio must cite the bound method-account revision')
        if context.get('single_mechanism'):
            with reraise_as(AgentContractError):
                refuse_retunes(payload['portfolio'], single_mechanism=True)
        for position in payload['portfolio']:
            hypotheses.require_keys(position, ('question', 'rationale', 'hypothesis_ids', 'parent_capabilities',
                                               'outcome_decisions', 'goal_id', 'approach_id'), 'experiment planning')
            ids = position['hypothesis_ids']
            if len(set(ids)) != len(ids) or set(ids) - tree['frontier'].keys():
                raise AgentContractError('portfolio cites duplicate or unknown hypothesis targets')
            if not set(ids) & set(tree['targets']) or 'root' in ids:
                raise AgentContractError('portfolio must address its selected method')
    elif kind == 'curate_report':
        hypotheses.validate_summaries(payload, context)
        if payload.get('cluster_updates') or payload.get('catalog_review'):
            raise AgentContractError('record scientific syntheses in hypothesis_summaries')


def context_for(role: str, **fields: Any) -> dict[str, Any]:
    """Assemble one agent context: its role and the given fields.

    The context carries no wall-clock time. Its content hash is the request
    identity, so re-dispatching the same unanswered question finds the same
    request and the same response file instead of opening a new one.
    """
    return {"role": role, **fields}


# --------------------------------------------------------------------------
# Per-role contract checks
# --------------------------------------------------------------------------


#: The five fields the protocol schema leaves free. An agent may use any key
#: inside a prediction, an observation or a measured value, ``sources`` among
#: them, for something that is not a path at all.
_FREE_FIELDS = frozenset({'observed', 'prediction', 'value', 'parent_value', 'threshold'})

#: Where a decision cites evidence files relative to the run. Elsewhere
#: ``sources`` names something else entirely: a research goal cites node IDs and
#: a literature review cites URLs.
_EVIDENCE_SUBTREES: dict[str, tuple[str | None, ...]] = {
    'catalog_review': (None,),
    'curate_report': ('catalog_review',),
    'analysis_report': ('evidence_interpretation',),
}


def cited_sources(record: Any) -> set[str]:
    """Every evidence path a record cites where the schema declares one."""
    found: set[str] = set()
    if isinstance(record, Mapping):
        for key, value in record.items():
            if key in _FREE_FIELDS:
                continue
            if key == 'sources' and isinstance(value, list):
                found.update(item for item in value if isinstance(item, str))
            elif key == 'source_hashes' and isinstance(value, Mapping):
                found.update(str(item) for item in value)
            else:
                found |= cited_sources(value)
    elif isinstance(record, list):
        for item in record:
            found |= cited_sources(item)
    return found


def _check_cited_sources(kind: str, payload: Mapping[str, Any], root: Path | str) -> None:
    """Refuse a citation the catalog could not read, while its role can still fix it.

    ``CatalogStore.build`` requires a file inside the run of every scientific
    source it carries into a release: a directory and a path outside the run are
    nothing anyone can hash or read back. Checked here, the role that wrote the
    citation is the one asked to correct it. Checked only at build time, the same
    mistake reaches a round close that has already frozen the answer, and no
    correction can be bound to the round any more.
    """
    root = Path(root).resolve()
    records = [payload if key is None else payload.get(key)
               for key in _EVIDENCE_SUBTREES.get(kind, ())]
    search_seeds = read_json(root / 'policy/snapshot.json', {}).get('settings', {}).get('search_seeds')
    # An Analyze report is bound before the recording that publishes its own
    # node: the node record, the candidate archive and the replicas all appear
    # at ``record``, after this check. Its own evidence is therefore taken on
    # trust and checked at build time; everything else it cites, a Parent, a
    # sibling or the catalog, is already published.
    own = str(payload.get('node_id') or '') if kind == 'analysis_report' else ''
    for source in sorted(cited_sources(records)):
        relative = source.split('#', 1)[0]
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise AgentContractError(f'cited source {source} is not a file inside the run')
        if search_seeds is not None:
            with reraise_as(AgentContractError):
                check_search_source(path, root / 'policy', search_seeds)
        # Only file existence is deferred for this node; its seed scope and
        # run boundary must already be valid before the response is recorded.
        if own and (relative == f'policy/nodes/{own}.json'
                    or relative.startswith((f'nodes/{own}/', f'policy/replicas/{own}/'))):
            continue
        if not path.is_file():
            raise AgentContractError(
                f'cited source {source} is not a file inside the run; cite each evidence file '
                'itself, never a directory and nothing outside the run')


def _known_nodes(context: Mapping[str, Any]) -> set[str]:
    return set((context.get("evidence_view") or {}).get("nodes") or {}) | set(
        (context.get("evidence_index") or {}).get("known_node_ids", []))


def _known_clusters(context: Mapping[str, Any]) -> set[str]:
    return set((context.get("evidence_view") or {}).get("clusters") or {}) | set(
        (context.get("evidence_index") or {}).get("known_cluster_ids", []))


def _words(text: str) -> list[str]:
    """A signature's words, so case and punctuation do not make a new mechanism."""
    return re.findall(r'[a-z0-9]+', text.lower())


def _check_intent(payload: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    if context.get('recovery_intent'):
        if dict(payload) != context['recovery_intent']:
            raise AgentContractError('recovery must reuse the exact bound Research Intent and mechanism_signature')
        return
    stage = context.get('stage') or (context.get('evaluation_conditions') or {}).get('stage')
    replacement = (payload.get('method_change') or {}).get('scope') == 'method_replacement'
    if replacement:
        if context.get('allow_method_replacement') is False and stage == 'research_in_depth' and context.get('role') == 'improve':
            raise AgentContractError('Improve tests one mechanism at a time; register a component change')
        if stage != 'research_in_depth' or context.get('role') != 'improve':
            raise AgentContractError('method replacement is available only in Research in Depth')
        parent = context.get('comparison_parent_id')
        if parent and parent not in payload['used_evidence_node_ids']:
            raise AgentContractError('method replacement must cite its actual code Parent and bottleneck evidence')
    review = payload.get('literature_review')
    if literature.review_required(payload, context) and not review:
        raise AgentContractError('Research-in-Depth improve requires a literature_review before intent binding')
    with reraise_as(AgentContractError):
        if review:
            literature.check_review(review, context, _known_nodes(context))
        labels = anonymity.labels((context.get('evaluation_conditions') or {}).get('task_ids') or [])
        if context.get('continuation') and not anonymity.same(payload.get('continuation'), context['continuation'], labels):
            raise AgentContractError('intent must preserve the frozen continuation')
    signature = str(payload.get("mechanism_signature") or "").strip()
    if not signature:
        raise AgentContractError(
            "a Research Intent must name the one mechanism family it belongs to in "
            "mechanism_signature"
        )
    change = (context.get('continuation') or {}).get('mechanism_change') or {}
    inherited = str((context.get('parent_intent') or {}).get('mechanism_signature') or '')
    if (not context.get('hypotheses') and change.get('relation') == 'different_mechanism'
            and _words(inherited) and _words(inherited) == _words(signature)):
        raise AgentContractError(
            "the frozen continuation registers a different mechanism, but this intent repeats its Parent's "
            "mechanism_signature; implement the registered mechanism or return a plan obstacle"
        )
    known = _known_nodes(context)
    if known:
        invented = sorted(set(payload["used_evidence_node_ids"]) - known)
        if invented:
            raise AgentContractError(f"Research Intent cites unknown evidence nodes {invented}")
    expected = context.get("suggestion_batch_size")
    if expected is not None and int(payload["oracle_suggestion_batch_size"]) != int(expected):
        raise AgentContractError(
            "the oracle suggestion batch size is fixed by the frozen stage profile; "
            f"the intent declared {payload['oracle_suggestion_batch_size']} instead of {expected}"
        )
    minimum = context.get("minimum_mean_effect")
    if minimum is not None and float(payload["expected_score_effect"]["minimum_mean_effect"]) < float(minimum):
        raise AgentContractError(
            "the minimum meaningful score effect is supplied by frozen stage policy after "
            f"noise calibration and is {minimum}"
        )
    cluster = payload.get("revisited_cluster")
    if cluster:
        clusters = _known_clusters(context)
        if clusters and cluster not in clusters:
            raise AgentContractError(f"Research Intent revisits unknown Mechanism Cluster {cluster}")
        if not (payload.get("revisit_rationale") or "").strip():
            raise AgentContractError(
                "revisiting a settled Mechanism Cluster requires a rationale explaining why "
                "the earlier result does not settle the new case"
            )
    blueprint = context.get("blueprint")
    active_layer = context.get("active_layer")
    if blueprint and active_layer:
        _check_layer_scope(payload, blueprint, str(active_layer))
    for pending in context.get("round_designs", context.get("pending_intents", [])):
        if pending.get("status") in TERMINAL_TICKET_STATES:
            continue
        same_parent = pending.get("parent_node_id") == context.get("comparison_parent_id")
        same_signature = pending.get("signature") == signature
        same_targets = bool(payload.get("mechanism_ids")) and set(payload["mechanism_ids"]) == set(pending.get("mechanism_ids") or [])
        compared = (payload.get('decision_contrast') or {}).get('against')
        if (same_parent and (same_signature or same_targets) and not payload.get('parallel_rationale')
                and not (compared and compared == pending.get('design_ref'))):
            raise AgentContractError("overlapping pending intent requires parallel_rationale explaining distinct intervention or deliberate replication")


def _check_layer_scope(
    intent: Mapping[str, Any], blueprint: Mapping[str, Any], active_layer: str
) -> None:
    """Reject a silent multi-Layer change in an ordinary component wave."""
    by_layer = {
        str(layer["layer_id"]): {str(name) for name in layer.get("activation_observables", [])}
        for layer in blueprint.get("workflow_layers", [])
    }
    if active_layer not in by_layer:
        return
    allowed = by_layer[active_layer]
    for observable in intent["activation_observables"]:
        name = str(observable["name"])
        if name in allowed:
            continue
        elsewhere = sorted(layer for layer, names in by_layer.items() if name in names)
        if elsewhere:
            raise AgentContractError(
                f"observable {name} belongs to layer {elsewhere[0]}, not the active layer "
                f"{active_layer}; a cross-Layer change needs a Blueprint revision or the "
                "Integration Layer"
            )
        raise AgentContractError(
            f"observable {name} is declared by no Layer of this Blueprint; an activation "
            f"observable for layer {active_layer} must appear in its declared observables, "
            "or the Blueprint needs a revision"
        )


def _check_analysis(payload: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    targets = context.get('hypothesis_targets')
    if targets is not None:
        ids = [row['hypothesis_id'] for row in payload.get('hypothesis_implications', [])]
        known = context.get('known_hypotheses') or (context.get('hypotheses') or {}).get('frontier', {})
        if (len(ids) != len(set(ids)) or set(targets) - set(ids)
                or set(ids) - set(known) or 'root' in ids):
            raise AgentContractError('Analyze must assess each registered hypothesis once')
    failure = payload.get('execution_failure')
    if failure:
        if not failure['mechanism_executed'] and payload['mechanism_result'] != 'inconclusive':
            raise AgentContractError('a mechanism that never executed because of a technical failure is '
                                     'inconclusive, not refuted or confirmed')
        logs = context.get('execution_logs')
        if logs is not None and set(failure['log_refs']) - set(logs):
            raise AgentContractError('execution_failure must cite actual execution logs it was given')
    if context.get('require_layered_evidence'):
        interpretation = payload.get('evidence_interpretation') or {}
        if set(LAYERS) - set(interpretation.get('claims', {})):
            raise AgentContractError('catalog-enabled Analyze requires all five evidence layers')
        if 'falsifier_layers' not in interpretation:
            raise AgentContractError('map the registered falsifier to its evidence layers')
        # A contribution target is bound here and archived with the node, and the
        # catalog resolves it when the round closes. Accept only references sure
        # to resolve then: an identity this context already names, or this node's
        # registered signature, which the build aliases to whatever identity the
        # node is given. A well-formed id this context does not name may never be
        # minted (a reuse intent mints none), so it is refused like free text.
        contribution = interpretation.get('contribution') or {}
        research_intent = context.get('research_intent') or {}
        known = {str(item.get('mechanism_id')) for item in (context.get('catalog') or {}).get('mechanisms', [])}
        known.update(str(mid) for mid in research_intent.get('mechanism_ids') or [])
        signature = research_intent.get('mechanism_signature')
        if signature:
            known.add(str(signature))
        for reference in contribution.get('target_mechanism_ids', []):
            if str(reference) not in known:
                raise AgentContractError(
                    f'contribution target {str(reference)[:80]!r} is not a mechanism identity this '
                    'request names; use an id from research_intent.mechanism_ids or '
                    'context.catalog.mechanisms, or this node\'s mechanism_signature '
                    f'({str(signature)[:80]!r}) for a mechanism that has no identity yet, and '
                    'leave mechanisms this node only retained to contribution.composition')
    expected = context.get("node_id")
    if expected is not None:
        if payload["node_id"] != expected:
            raise AgentContractError(
                f"analysis names node {payload['node_id']}, but this ticket produced {expected}"
            )
    else:
        known = _known_nodes(context)
        if known and payload["node_id"] not in known:
            raise AgentContractError(f"analysis names unknown Algorithm Node {payload['node_id']}")
    intent = context.get("research_intent")
    if not intent:
        return
    declared = {str(item["name"]) for item in intent["activation_observables"]}
    measured = {str(item["name"]) for item in payload["observable_measurements"]}
    missing = sorted(declared - measured)
    if missing:
        raise AgentContractError(
            f"analysis did not measure the pre-registered activation observables {missing}"
        )


def _check_blueprint(payload: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    lineage_id = context.get("lineage_id")
    if lineage_id and payload["lineage_id"] != lineage_id:
        raise AgentContractError(
            f"blueprint is for lineage {payload['lineage_id']}, not {lineage_id}"
        )
    floor = int(context.get("blueprint_floor") or 0)
    if int(payload["blueprint_version"]) <= floor:
        raise AgentContractError(
            f"this lineage already holds Blueprint version {floor} from an earlier stage; "
            f"the Finetune Blueprint starts at version {floor + 1}"
        )
    current = context.get("blueprint_version")
    if current is not None and int(payload["blueprint_version"]) <= int(current):
        raise AgentContractError(
            f"blueprint revision must advance past version {current}; a historical version "
            "is never rewritten"
        )
    if current is not None and not (payload.get("revision_reason") or "").strip():
        raise AgentContractError("a Blueprint revision must record why the workflow changed")


def _check_historical_review(payload: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    """A scoped review answers against the catalog version it was frozen on."""
    if payload.get('base_version') not in (None, context.get('catalog_version')):
        raise AgentContractError('historical review cites another catalog version')
    known = _known_nodes(context)
    if known and {revision['node_id'] for revision in payload.get('revisions', [])} - known:
        raise AgentContractError('historical review revises unknown nodes')


def _check_curate(payload: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    review = payload.get('catalog_review') or {}
    for source in review.get('source_hashes', {}):
        if re.search(r'(?:^|/)policy/research/[^/]+/CURRENT\.json$', Path(source).as_posix()):
            raise AgentContractError(
                'Curate source_hashes must cite an immutable research revision, not CURRENT.json')
    forbidden = {"selected_anchor", "anchor", "promote", "layer_status", "score"}
    intruders = sorted(forbidden & set(payload))
    if intruders:
        raise AgentContractError(
            f"Curate may not carry selection fields {intruders}; it records evidence and "
            "cannot select an Anchor, close a Layer, or modify a score"
        )
    offered = {str(item["node_id"]) for item in (context.get("new_observations") or [])}
    managed = bool((context.get('catalog') or {}).get('version'))
    if not context.get('hypotheses') and not managed and 'cluster_updates' not in payload:
        raise AgentContractError('without a catalog, Mechanism Clusters remain the knowledge record; return cluster_updates')
    interpreted = {str(item['node_id']) for item in (context.get('new_observations') or []) if item.get('analysis_interpreted')}
    replaced = sorted(set(review.get('interpretations') or {}) & interpreted)
    if replaced:
        raise AgentContractError(f'nodes {replaced} already carry an Analyze interpretation; cite it, or change a '
                                 'claim through catalog_review.revisions with the evidence and reason')
    if {revision['node_id'] for revision in review.get('revisions', [])} - (_known_nodes(context) | offered):
        raise AgentContractError('Curate revises unknown nodes')
    if offered and managed and not context.get('hypotheses'):
        receipts = (review.get('coverage') or {}).get('nodes', {})
        if offered - set(receipts):
            raise AgentContractError('catalog-enabled Curate must record processing coverage for every new node')
    known = _known_nodes(context) | offered
    for kind in ('lessons', 'open_questions', 'removable_mechanisms', 'findings'):
        for item in payload.get(kind, []):
            if isinstance(item, dict) and set(item.get('source_node_ids', [])) - known:
                raise AgentContractError('Curate handoff cites unknown source nodes')
    if not offered:
        return
    claimed = [node for update in payload.get("cluster_updates", []) for node in update["node_ids"]]
    if len(claimed) != len(set(claimed)):
        raise AgentContractError("one observation cannot belong to two Mechanism Clusters")
    unknown = sorted(set(claimed) - offered)
    if unknown:
        raise AgentContractError(f"Curate claims observations {unknown} from another round")


def _check_search_policy(payload: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    known = _known_nodes(context)
    obstacles = {item['ticket_id'] for item in context.get('plan_obstacles') or []}
    disposed = [item['ticket_id'] for item in payload.get('obstacle_dispositions') or []]
    if set(disposed) - obstacles or len(disposed) != len(set(disposed)):
        raise AgentContractError('obstacle_dispositions must name each returned plan obstacle once')
    if obstacles - set(disposed):
        raise AgentContractError(f'dispose of every returned plan obstacle first: {sorted(obstacles - set(disposed))}')
    if payload.get('window_end'):
        if payload['portfolio']:
            raise AgentContractError('window_end requires an empty portfolio at a batch boundary')
        check_end_decision(payload['window_end'], {'nodes': dict.fromkeys(known, {})})
    elif context.get('exploration_window') and not payload['portfolio']:
        raise AgentContractError('empty portfolio requires window_end, not just a blocker')
    with reraise_as(AgentContractError):
        literature.check_bottleneck_review(payload, known)
    invented = sorted(set(payload["cited_evidence_node_ids"]) - known)
    if invented:
        raise AgentContractError(f"Agent Search Policy cites unknown nodes {invented}")
    findings = _known_clusters(context) | set((context.get('evidence_index') or {}).get('handoff_ids', []))
    unknown = sorted(set(payload.get("curate_findings_used") or []) - findings)
    if unknown:
        raise AgentContractError(f"Agent Search Policy cites unknown Curate findings {unknown}")
    if not context.get("active_round_injection") and payload["injection_disposition"]["status"] not in {
        "none_active",
        "not_used",
    }:
        raise AgentContractError(
            "no Round Injection is active, so its disposition cannot be used or partially_used"
        )


def _check_anchor_decision(payload: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    shortlist = context.get("eligible_shortlist") or {}
    candidates = set(shortlist.get("candidates") or [])
    if shortlist.get('window_selection'):
        with reraise_as(AgentContractError):
            validate_anchor_decision(payload, shortlist, {
                'nodes': dict.fromkeys(_known_nodes(context), {}),
                'clusters': dict.fromkeys(_known_clusters(context), {}),
            })
    if payload["action"] == "select_anchor" and payload["selected_anchor"] not in candidates:
        raise AgentContractError(
            f"selected node {payload['selected_anchor']} is outside the Eligible Shortlist"
        )
    if not context.get("active_round_injection") and payload["injection_disposition"]["status"] == "used":
        raise AgentContractError("no Round Injection is active to use")
