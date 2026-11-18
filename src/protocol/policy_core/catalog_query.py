"""The catalog as a background experiment index: queried on demand, never loaded whole.

A campaign's knowledge lives in the research knowledge tree, which Curate
maintains: mechanisms, insights and counterexamples, each insight naming the
campaign, round and experiment nodes that support it. A research role reads the
tree first and follows a support straight to the experiment with ``locate``.

The catalog answers what the tree does not: the full history, experiments the
tree does not hold, and whether a change was already tried on a Parent and under
which conditions. ``query`` returns compact rows for exactly what was asked, so
no request has to carry the catalog and no agent has to open ``catalog.json``.

Both commands only read and locate. What a row means, and whether two
experiments are the same attempt, stays the reader's judgement.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import ProtocolError, read_json
from . import anonymity, knowledge_campaign
from . import knowledge_tree as kt
from .catalog import LAYERS, CatalogStore, excerpt, resolve_reference

#: Rows one query returns unless asked for more.
DEFAULT_LIMIT = 20
#: Evidence files of one node that hold the real Objective names. A labelled
#: reader gets an anonymized copy of each, never the original.
RAW_RECORDS = ('record', 'observation', 'curation')


def command(run_tag: str, action: str, *, version: str | None = None, view: str | None = None) -> str:
    """The command line a request names for one catalog query entry.

    ``view`` is what the reader may see: None leaves it to the campaign (labelled
    when it anonymizes its Objectives), ``real`` is for Analyze and the other
    roles that read real names, ``labelled`` forces labels.
    """
    base = f'python3 src/protocol/research_catalog.py --run-tag {run_tag} {action}'
    suffix = f' --view {view}' if view else ''
    if action == 'locate':
        return base + ' NODE_ID' + suffix
    return (base + (f' --version {version}' if version else '')
            + ' [--parent NODE] [--tree-node ID | --not-in-tree] [--mechanism REF] [--text "words"]'
              ' [--lineage L] [--stage S] [--rounds A-B] [--direction D] [--result R] [--limit N]'
            + suffix)


def pointer(policy: Path, version: str | None, *, view: str | None = None) -> dict[str, Any]:
    """What a request carries of the catalog when the campaign has a knowledge tree: how to ask it."""
    run_tag = Path(policy).parent.name
    return {
        'version': version,
        'role': ('Background experiment index. It records every experiment of this campaign, its Parent, '
                 'conditions, results and where its evidence lives. It is not loaded into this request, and it '
                 'classifies nothing: mechanisms, insights and counterexamples are in `knowledge`.'),
        'when_to_query': ('After the knowledge tree. Query it for the full history, for experiments the tree does '
                          'not hold (`--not-in-tree`), or to judge whether a change was already tried on a Parent '
                          'and under which conditions (`--parent`, `--mechanism`, `--text`). Never open '
                          'catalog.json whole.'),
        'query': command(run_tag, 'query', version=version, view=view),
        'locate': command(run_tag, 'locate', view=view),
        'locate_note': ('`locate` resolves any experiment node ID, including the ones an insight names as its '
                        'support. A support from another campaign is located with that campaign as --run-tag.'),
    }


def _tokens(text: Any) -> set[str]:
    return {word for word in re.findall(r'\w+', str(text or '').lower()) if len(word) > 2}


def _rounds(spec: str | None) -> tuple[int, int] | None:
    if not spec:
        return None
    match = re.fullmatch(r'(\d+)(?:-(\d+))?', spec.strip())
    if not match:
        raise ProtocolError('--rounds takes one round or a range, such as 12 or 12-20')
    first = int(match[1])
    return first, int(match[2]) if match[2] else first


def tree_positions(policy: Path, entries: Mapping[str, Any]) -> dict[str, dict[str, list[str]]] | None:
    """What the knowledge tree says about each experiment of this campaign, or None without a tree.

    ``nodes`` are the tree nodes an experiment belongs under: the ones its
    mechanisms map to and the ones its curation wrote. ``insights`` are the
    active insights that name it as support. An experiment is held by the tree
    only when an insight cites it; sitting under a node is not being recorded.
    """
    if 'hypothesis_tree' in read_json(Path(policy) / 'snapshot.json', {}):
        return {nid: {'nodes': entry['hypothesis_ids'], 'insights': []}
                for nid, entry in entries.items() if entry.get('hypothesis_ids')}
    if not knowledge_campaign.enabled(policy):
        return None
    state = knowledge_campaign.tree(policy).view()
    campaign = Path(policy).parent.name
    found: dict[str, dict[str, set[str]]] = {}
    for tree_node, experiments in knowledge_campaign.coverage(policy, state, entries).items():
        for node_id in experiments:
            found.setdefault(node_id, {'nodes': set(), 'insights': set()})['nodes'].add(tree_node)
    for ident, insight in state['insights'].items():
        support = insight.get('support') or {}
        if insight.get('status') != 'active' or support.get('campaign') != campaign:
            continue
        for node_id in support.get('node_ids', []):
            position = found.setdefault(node_id, {'nodes': set(), 'insights': set()})
            position['insights'].add(ident)
            position['nodes'].add(kt.resolve(state, insight['node']))
    return {node_id: {key: sorted(values) for key, values in position.items()}
            for node_id, position in found.items()}


def _row(release: Mapping[str, Any], entry: Mapping[str, Any],
         positions: Mapping[str, Mapping[str, list[str]]] | None) -> dict[str, Any]:
    mechanisms = release.get('mechanisms') or {}
    first = mechanisms.get((entry.get('mechanism_ids') or [None])[0]) or {}
    score = entry.get('score') or {}
    latest = entry.get('latest') or {}
    profiles = [{key: profile.get(key) for key in ('batch', 'budget', 'task_timeout_seconds', 'environment_lock_hash')}
                for profile in (entry.get('profiles') or {}).values()]
    distinct = [profile for index, profile in enumerate(profiles) if profile not in profiles[:index]]
    finding = entry.get('finding')
    row = {
        'node_id': entry['node_id'], 'parent_id': entry.get('parent_id'), 'lineage_id': entry.get('lineage_id'),
        'stage': entry.get('stage'), 'round': entry.get('original_round'), 'direction': entry.get('direction'),
        'mechanism': excerpt(first.get('name') or (entry.get('original') or {}).get('signature'), 220),
        'signature': (entry.get('original') or {}).get('signature'),
        'mechanism_ids': list(entry.get('mechanism_ids') or []),
        'result': {key: latest.get(key) for key in ('mechanism_result', 'execution_status', 'anchor_eligibility')},
        'score': {key: score.get(key) for key in ('child_mean', 'parent_mean', 'paired_mean_delta',
                                                  'paired_complete', 'matched_seeds')},
        'claims': {layer: ((entry.get('claims') or {}).get(layer) or {}).get('status') for layer in LAYERS},
        'conditions': excerpt(list(entry.get('conditions') or [])[:6], 200),
        'profile': distinct[0] if len(distinct) == 1 else distinct,
        'finding': excerpt(finding.get('headline') if isinstance(finding, Mapping) else finding, 260),
        'gaps': list(entry.get('gaps') or []),
    }
    if 'hypothesis_ids' in entry:
        row['hypothesis_ids'] = entry['hypothesis_ids']
        row['in_tree'] = bool(row['hypothesis_ids'])
    elif positions is not None:
        position = positions.get(entry['node_id']) or {}
        row['knowledge_nodes'] = position.get('nodes', [])
        row['insights'] = position.get('insights', [])
        # Held by the tree only when an insight names this experiment as support.
        row['in_tree'] = bool(row['insights'])
    return row


def _searchable(release: Mapping[str, Any], entry: Mapping[str, Any]) -> set[str]:
    mechanisms = release.get('mechanisms') or {}
    parts: list[Any] = [(entry.get('original') or {}).get('signature'), entry.get('finding'),
                        entry.get('conditions'), entry.get('registered_observables')]
    for mechanism_id in entry.get('mechanism_ids') or []:
        mechanism = mechanisms.get(mechanism_id) or {}
        parts += [mechanism.get('name'), mechanism.get('principle'), mechanism.get('aliases'),
                  [variant.get('description') for variant in mechanism.get('variants', [])
                   if variant.get('node_id') == entry['node_id']]]
    return _tokens(parts)


def query(policy: Path, *, version: str | None = None, nodes: Iterable[str] = (), parent: str | None = None,
          lineage: str | None = None, stage: str | None = None, rounds: str | None = None,
          direction: str | None = None, result: str | None = None, mechanism: str | None = None,
          tree_node: str | None = None, not_in_tree: bool = False, text: str | None = None,
          limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """Compact rows for the experiments that match every given filter, most recent first."""
    policy = Path(policy)
    store = CatalogStore(policy)
    release = store.load(version) if version else store.current()
    if not release:
        raise ProtocolError('this campaign has no published catalog to query')
    entries = release['entries']
    positions = tree_positions(policy, entries)
    wanted_nodes = set(nodes)
    span = _rounds(rounds)
    mechanism_ids = None
    if mechanism:
        # A tree node resolves through the migration aliases and the accepted
        # curations, a catalog identity or a registered signature through the catalog.
        mechanism_ids = set(resolve_reference(release, mechanism))
    under = None
    if tree_node or not_in_tree:
        if positions is None:
            raise ProtocolError('--tree-node and --not-in-tree need a campaign joined to a knowledge tree')
    hypotheses = read_json(policy / 'snapshot.json', {}).get('hypothesis_tree')
    if tree_node and hypotheses:
        from .hypotheses import ancestors
        if tree_node not in hypotheses['nodes']:
            raise ProtocolError('unknown hypothesis id')
        under = {i for i in hypotheses['nodes'] if tree_node in ancestors(hypotheses['nodes'], i)}
    elif tree_node:
        state = knowledge_campaign.tree(policy).view()
        ident = kt.resolve(state, knowledge_campaign.aliases(policy).get(tree_node, tree_node))
        if ident not in state['nodes']:
            raise ProtocolError(f'{tree_node} is not a node of this knowledge tree')
        under = kt._subtree(state, ident)
    words = _tokens(text)
    matched = []
    for node_id, entry in entries.items():
        if wanted_nodes and node_id not in wanted_nodes:
            continue
        if parent and entry.get('parent_id') != parent:
            continue
        if lineage and entry.get('lineage_id') != lineage:
            continue
        if stage and entry.get('stage') != stage:
            continue
        if span and not (entry.get('original_round') is not None and span[0] <= entry['original_round'] <= span[1]):
            continue
        if direction and entry.get('direction') != direction:
            continue
        if result and (entry.get('latest') or {}).get('mechanism_result') != result:
            continue
        position = (positions or {}).get(node_id) or {}
        held = position.get('nodes', [])
        if mechanism:
            in_catalog = mechanism_ids and mechanism_ids.intersection(entry.get('mechanism_ids') or [])
            if not in_catalog and mechanism not in held:
                continue
        if under is not None and not under.intersection(held):
            continue
        if not_in_tree and (held if hypotheses else position.get('insights')):
            continue
        overlap = len(words & _searchable(release, entry)) if words else 0
        if words and not overlap:
            continue
        matched.append((overlap, entry.get('original_round') or 0, node_id))
    matched.sort(key=lambda item: (-item[0], -item[1], item[2]))
    shown = matched[:max(1, int(limit))]
    return {
        'campaign': policy.parent.name, 'version': release['version'],
        'evidence_cutoff': release.get('evidence_cutoff'),
        'matched': len(matched), 'shown': len(shown),
        # With --text, rows are ranked by how many of the words they share; any shared word matches.
        'rows': [{**_row(release, entries[node_id], positions), **({'words_matched': overlap} if words else {})}
                 for overlap, _round, node_id in shown],
        'note': ('Rows locate and describe; they conclude nothing. Compare `parent_id`, `conditions` and '
                 '`profile` before treating two experiments as the same attempt, and open an experiment with '
                 '`locate NODE_ID` before citing it.'),
    }


def locate(policy: Path, node_id: str) -> dict[str, Any]:
    """Where one experiment's evidence lives: its record, code, results, Analyze report and logs.

    It needs the experiment's ledger record and no catalog, so a support from
    another campaign on this server resolves the same way. Only Search Seeds are
    listed; confirmation evidence is never located.
    """
    policy = Path(policy)
    run = policy.parent
    record = policy / 'nodes' / f'{node_id}.json'
    node = read_json(record)
    if not isinstance(node, Mapping):
        raise ProtocolError(f'{run.name} has no recorded experiment {node_id}')
    snapshot = read_json(policy / 'snapshot.json') or {}
    search = list((snapshot.get('settings') or {}).get('search_seeds') or [])
    directory = run / 'nodes' / node_id
    intent = node.get('research_intent') or {}
    activation = node.get('activation_evidence') or {}

    def existing(path: Path) -> str | None:
        return str(path) if path.exists() else None

    seeds = []
    for seed in search:
        replica = read_json(policy / 'replicas' / node_id / f'seed-{seed}.json', {})
        seed_dir = run / replica['artifact_ref'] if replica.get('artifact_ref') else directory / f'seed-{seed}'
        if (not seed_dir.resolve().is_relative_to(directory.resolve())
                or seed_dir.name != f'seed-{seed}'):
            raise ProtocolError('accepted seed artifact reference differs from its node or seed')
        if seed_dir.is_dir():
            seeds.append({'seed': seed, 'summary': existing(seed_dir / 'summary.json'),
                          'log': existing(seed_dir / 'run.log'),
                          'trajectories': [str(path) for path in sorted((seed_dir / 'trajectories').glob('*.jsonl'))],
                          'replica': existing(policy / 'replicas' / node_id / f'seed-{seed}.json')})
    curation = None
    if 'hypothesis_tree' not in snapshot:
        curation = next((path for path in sorted((policy / 'knowledge' / 'curate').glob('*.json'))
                         if (read_json(path) or {}).get('node_id') == node_id), None)
    parent_id = node.get('parent_id')
    ids = set(intent.get('hypothesis_ids', []))
    attempts = {}
    for ident, row in (snapshot.get('hypothesis_tree') or {}).get('nodes', {}).items():
        if node_id in row.get('historical_node_ids', []):
            ids.add(ident)
        for design_id, edge in row['experiments'].items():
            for tid, attempt in edge.get('attempts', {}).items():
                if attempt['node_id'] == node_id:
                    ids.add(ident)
                    attempts[tid] = {**attempt, 'design_id': design_id,
                                     'receipt': existing(policy / 'recordings' / (tid + '.json'))}
    return {
        'campaign': run.name, 'node_id': node_id, 'parent_id': parent_id,
        'lineage_id': node.get('lineage_id'), 'stage': node.get('stage'), 'role': node.get('role'),
        'hypothesis_ids': sorted(ids), 'attempts': attempts,
        'intent': excerpt({key: intent[key] for key in ('mechanism', 'mechanism_signature', 'implementation_change',
                                                        'observed_bottleneck', 'falsifier') if key in intent}, 600),
        'result': {'mechanism_result': node.get('mechanism_result'), 'execution_status': node.get('execution_status'),
                   'anchor_eligibility': node.get('anchor_eligibility'),
                   'aggregate_score': {key: (node.get('aggregate_score') or {}).get(key)
                                       for key in ('complete', 'macro_mean', 'macro_std', 'seed_scores')},
                   'finding': excerpt(activation.get('finding_summary'), 900)},
        'paths': {
            'record': str(record),
            'observation': existing(policy / 'curate' / 'observations' / f'{node_id}.json'),
            'curation': str(curation) if curation else None,
            'analysis': existing(directory / 'analysis.json'),
            'source': existing(directory / 'optimize.py'),
            'candidate_directory': existing(directory),
            'requirements_lock': existing(directory / 'requirements.lock'),
        },
        'seeds': seeds,
        'parent': {'node_id': parent_id, 'source': existing(run / 'nodes' / str(parent_id) / 'optimize.py')}
                  if parent_id else None,
        'contents': {
            'record': 'The pre-registered Research Intent and the Analyze report (activation_evidence), with scores.',
            'curation': "Curate's decision for this experiment: the knowledge-tree patch it wrote, or why it skipped.",
            'analysis': "Analyze's own report file, when the archive kept one.",
            'source': 'The exact implementation evaluated.',
            'seeds': 'Per Search Seed: the evaluator summary, the run log and one trajectory file per Objective.',
        },
    }


def labelled(result: Any, policy: Path) -> Any:
    """A query or location as a design role reads it: views instead of raw stores, every name labelled."""
    policy = Path(policy)
    run = policy.parent
    snapshot = read_json(policy / 'snapshot.json') or {}
    mapping = anonymity.for_campaign(policy, snapshot)
    if isinstance(result, Mapping) and isinstance(result.get('paths'), Mapping):
        paths = dict(result['paths'])
        for key in RAW_RECORDS:
            # The ledger record names the Objectives; serve its anonymized copy.
            if paths.get(key):
                relative = Path(paths[key]).resolve().relative_to(run.resolve())
                paths[key] = str(run / anonymity.file_view(run, str(relative), mapping))
        seeds = [{**seed, 'replica': None} for seed in result.get('seeds', [])]
        attempts = {}
        for tid, attempt in result.get('attempts', {}).items():
            attempts[tid] = dict(attempt)
            if attempt.get('receipt'):
                relative = Path(attempt['receipt']).resolve().relative_to(run.resolve())
                attempts[tid]['receipt'] = str(run / anonymity.file_view(run, str(relative), mapping))
        result = {**result, 'paths': paths, 'seeds': seeds, 'attempts': attempts}
    return anonymity.present(result, run, mapping)


def view_for(policy: Path, requested: str) -> bool:
    """Whether to label this output: asked for, or the campaign anonymizes its Objectives."""
    if requested == 'labelled':
        return True
    if requested == 'real':
        return False
    return anonymity.enabled(policy)
