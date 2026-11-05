"""The research knowledge tree: transferable research memory that Curate maintains.

The tree records algorithmic and structural mechanisms and the insights
experiments taught about them. It lives outside every run, so another campaign or
scenario can read it and write back. A root is a family; how many levels lie below
it and which node is a specific mechanism are Curate's decisions, set by its
prompt. Code checks structure only.

Every change is an append-only patch with a sequence number. The current tree is
the fold of its patches, and a round pins the sequence it read, so replay needs no
copy of the tree. Nothing hashes source files: an insight cites its experiments by
campaign and node ID, and a finalized node archive does not change.

No text a reader carries to another scenario may name an Objective or an
experiment node: the optimizer never learns which Objective it is optimizing, and
an experiment ID means nothing outside its campaign. Experiment IDs belong in an
insight's ``support``.
"""
from __future__ import annotations

import copy
import fcntl
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from . import ProtocolError, canonical_hash, read_json, utc_now, write_json

NODE_ID = re.compile(r'^[fkm]-[0-9a-z][0-9a-z-]{0,63}$')
INSIGHT_ID = re.compile(r'^i-[0-9a-z][0-9a-z-]{0,63}$')
SCENARIO_ID = re.compile(r'^[a-z0-9][a-z0-9-]{2,63}$')
EXPERIMENT_NODE = re.compile(r'\bn-[0-9a-f]{12}\b')
NODE_FIELDS = ('name', 'principle', 'situations', 'recipe', 'related')
INSIGHT_FIELDS = ('node', 'statement', 'polarity', 'situation', 'conditions')
POLARITIES = ('supports', 'refutes', 'tradeoff', 'open')
SCENARIO_FIELDS = ('scenario_id', 'domain', 'summary', 'objective', 'budget', 'resources', 'prior_data', 'metric')
OPS = ('node.create', 'node.revise', 'node.move', 'node.merge', 'node.retire',
       'insight.add', 'insight.revise', 'insight.retract')
#: Field weights for keyword search: what a node addresses counts most.
SEARCH_WEIGHTS = {'name': 3, 'situations': 3, 'principle': 2, 'insights': 2, 'recipe': 1}


class KnowledgeConflict(ProtocolError):
    """A patch written after the writer's base sequence changed the same objects."""

    def __init__(self, message: str, seq: int):
        super().__init__(message)
        self.seq = seq


def empty() -> dict[str, Any]:
    return {'seq': 0, 'nodes': {}, 'insights': {}, 'aliases': {}}


def resolve(state: Mapping[str, Any], ident: str) -> str:
    """The live identity behind an ID, following merges."""
    seen = set()
    while ident in state['aliases']:
        if ident in seen:
            raise ProtocolError('knowledge alias cycle')
        seen.add(ident)
        ident = state['aliases'][ident]
    return ident


def _active_node(state, ident, label):
    ident = resolve(state, ident) if isinstance(ident, str) else ident
    node = state['nodes'].get(ident)
    if not node or node['status'] != 'active':
        raise ProtocolError(f'{label} names no active knowledge node')
    return ident


def _check_text(value, label, forbidden):
    """Transferable text names neither an Objective nor an experiment node.

    The refusal never repeats the forbidden term: the writer must not learn an
    Objective's name from an error.
    """
    for text in ([value] if isinstance(value, str) else value):
        if not isinstance(text, str):
            raise ProtocolError(f'{label} must be text')
        if EXPERIMENT_NODE.search(text):
            raise ProtocolError(f'{label} names an experiment node; cite experiments only in an insight\'s support')
        lowered = text.lower()
        if any(term in lowered for term in forbidden):
            raise ProtocolError(f'{label} names an Objective; describe the mechanism without any Objective identity')


def _required_text(value, label, forbidden):
    if not isinstance(value, str) or not value.strip():
        raise ProtocolError(f'{label} must be non-empty text')
    _check_text(value, label, forbidden)


def _node_fields(state, ident, fields, forbidden):
    """Check node fields; return them normalized."""
    result = {}
    for key, value in fields.items():
        if key not in NODE_FIELDS:
            raise ProtocolError(f'unknown knowledge node field {key}')
        if key in {'name', 'principle'}:
            _required_text(value, f'node {key}', forbidden)
        elif key == 'recipe':
            if not isinstance(value, str):
                raise ProtocolError('node recipe must be text')
            _check_text(value, 'node recipe', forbidden)
        elif key == 'situations':
            if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
                raise ProtocolError('node situations must be a list of non-empty text')
            _check_text(value, 'node situation', forbidden)
        else:
            if not isinstance(value, list):
                raise ProtocolError('node related must be a list of knowledge node IDs')
            value = sorted({_active_node(state, item, 'a related link') for item in value} - {ident})
        result[key] = value
    return result


def _subtree(state, ident):
    """``ident`` and every active node below it."""
    found, frontier = {ident}, [ident]
    while frontier:
        current = frontier.pop()
        for child, node in state['nodes'].items():
            if node['parent'] == current and child not in found:
                found.add(child)
                frontier.append(child)
    return found


def _insight_fields(state, fields, forbidden):
    result = {}
    for key, value in fields.items():
        if key not in INSIGHT_FIELDS:
            raise ProtocolError(f'unknown insight field {key}')
        if key == 'node':
            value = _active_node(state, value, 'an insight')
        elif key == 'polarity':
            if value not in POLARITIES:
                raise ProtocolError(f'insight polarity must be one of {", ".join(POLARITIES)}')
        elif key in {'statement', 'situation'}:
            _required_text(value, f'insight {key}', forbidden)
        else:
            if not isinstance(value, str):
                raise ProtocolError('insight conditions must be text')
            _check_text(value, 'insight conditions', forbidden)
        result[key] = value
    return result


def _support(value, known_experiment_nodes):
    if not isinstance(value, Mapping) or not isinstance(value.get('campaign'), str) or not value['campaign'].strip():
        raise ProtocolError('an insight support names its campaign')
    nodes = value.get('node_ids', [])
    if not isinstance(nodes, list) or any(not isinstance(n, str) or not EXPERIMENT_NODE.fullmatch(n) for n in nodes):
        raise ProtocolError('an insight support lists experiment node IDs')
    if known_experiment_nodes is not None and set(nodes) - set(known_experiment_nodes):
        raise ProtocolError('an insight support cites an unknown experiment node')
    round_number = value.get('round')
    if round_number is not None and (not isinstance(round_number, int) or isinstance(round_number, bool)):
        raise ProtocolError('an insight support round must be an integer')
    return {'campaign': value['campaign'], 'round': round_number, 'node_ids': sorted(set(nodes))}


def touched(patch: Mapping[str, Any]) -> set[str]:
    """The node and insight IDs a patch names directly; concurrent writers conflict on these."""
    found = set()
    for op in patch.get('ops', []):
        for key in ('id', 'into'):
            if isinstance(op.get(key), str):
                found.add(op[key])
        for key in ('node', 'insight'):
            if isinstance(op.get(key), Mapping) and isinstance(op[key].get('id'), str):
                found.add(op[key]['id'])
        if isinstance(op.get('insight'), Mapping) and isinstance(op['insight'].get('node'), str):
            found.add(op['insight']['node'])
    return found


def apply(state: Mapping[str, Any], patch: Mapping[str, Any], *, scenarios: Iterable[str] = (),
          forbidden_terms: Iterable[str] = (), known_experiment_nodes: Iterable[str] | None = None,
          in_place: bool = False) -> dict[str, Any]:
    """Return the state after one patch; refuse the whole patch on any invalid op.

    ``in_place`` folds an already validated patch without copying the state.
    """
    state = state if in_place else copy.deepcopy(dict(state))
    forbidden = {term.lower() for term in forbidden_terms if term}
    scenarios = set(scenarios)
    if not isinstance(patch.get('reason'), str) or not patch['reason'].strip():
        raise ProtocolError('a knowledge patch gives its reason')
    if any(term in patch['reason'].lower() for term in forbidden):
        raise ProtocolError('the patch reason names an Objective; describe the change without any Objective identity')
    author = patch.get('author')
    if not isinstance(author, Mapping) or not author.get('role') or not author.get('campaign'):
        raise ProtocolError('a knowledge patch names its author role and campaign')
    ops = patch.get('ops')
    if not isinstance(ops, list) or not ops:
        raise ProtocolError('a knowledge patch holds at least one op')
    seq = state['seq'] + 1
    for index, op in enumerate(ops, 1):
        kind = op.get('op') if isinstance(op, Mapping) else None
        if kind not in OPS:
            raise ProtocolError(f'knowledge op {index} is not one of {", ".join(OPS)}')
        try:
            _apply_op(state, kind, op, seq, scenarios, forbidden, known_experiment_nodes)
        except ProtocolError as exc:
            raise ProtocolError(f'knowledge op {index} ({kind}): {exc}') from exc
    state['seq'] = seq
    return state


def _apply_op(state, kind, op, seq, scenarios, forbidden, known_experiment_nodes):
    nodes, insights = state['nodes'], state['insights']
    if kind == 'node.create':
        spec = dict(op.get('node') or {})
        ident = spec.pop('id', None)
        if not isinstance(ident, str) or not NODE_ID.fullmatch(ident):
            raise ProtocolError('a new node needs an ID such as k-graph-crossover')
        if ident in nodes or ident in state['aliases']:
            raise ProtocolError(f'knowledge node {ident} already exists')
        parent = spec.pop('parent', None)
        if parent is not None:
            parent = _active_node(state, parent, 'the parent')
        missing = {'name', 'principle'} - set(spec)
        if missing:
            raise ProtocolError(f'a new node needs {", ".join(sorted(missing))}')
        fields = _node_fields(state, ident, {'situations': [], 'recipe': '', 'related': [], **spec}, forbidden)
        nodes[ident] = {'id': ident, 'parent': parent, **fields, 'status': 'active',
                        'revision': 1, 'updated_seq': seq}
    elif kind == 'node.revise':
        ident = _active_node(state, op.get('id'), 'the revised node')
        fields = op.get('fields')
        if not isinstance(fields, Mapping) or not fields:
            raise ProtocolError('a node revision changes at least one field')
        nodes[ident].update(_node_fields(state, ident, dict(fields), forbidden))
        nodes[ident].update(revision=nodes[ident]['revision'] + 1, updated_seq=seq)
    elif kind == 'node.move':
        ident = _active_node(state, op.get('id'), 'the moved node')
        parent = op.get('parent')
        if parent is not None:
            parent = _active_node(state, parent, 'the new parent')
            if parent in _subtree(state, ident):
                raise ProtocolError('a node cannot move below itself')
        nodes[ident].update(parent=parent, revision=nodes[ident]['revision'] + 1, updated_seq=seq)
    elif kind == 'node.merge':
        ident = _active_node(state, op.get('id'), 'the merged node')
        into = _active_node(state, op.get('into'), 'the merge target')
        if into in _subtree(state, ident):
            raise ProtocolError('a node merges into a node outside its own subtree')
        for node in nodes.values():
            if node['parent'] == ident:
                node.update(parent=into, updated_seq=seq)
            if ident in node['related']:
                node['related'] = sorted(set(node['related']) - {ident} | ({into} - {node['id']}))
        for insight in insights.values():
            if insight['node'] == ident:
                insight.update(node=into, updated_seq=seq)
        nodes[ident].update(status='retired', merged_into=into, updated_seq=seq)
        state['aliases'][ident] = into
    elif kind == 'node.retire':
        ident = _active_node(state, op.get('id'), 'the retired node')
        if any(node['parent'] == ident and node['status'] == 'active' for node in nodes.values()):
            raise ProtocolError('move or merge its children before retiring a node')
        if any(insight['node'] == ident and insight['status'] == 'active' for insight in insights.values()):
            raise ProtocolError('move or retract its insights before retiring a node; merge keeps them')
        nodes[ident].update(status='retired', updated_seq=seq)
        for node in nodes.values():
            if ident in node['related']:
                node['related'] = [item for item in node['related'] if item != ident]
    elif kind == 'insight.add':
        spec = dict(op.get('insight') or {})
        ident = spec.pop('id', None)
        if not isinstance(ident, str) or not INSIGHT_ID.fullmatch(ident):
            raise ProtocolError('a new insight needs an ID such as i-diverse-batch-selection')
        if ident in insights:
            raise ProtocolError(f'insight {ident} already exists')
        if spec.get('scenario') not in scenarios:
            raise ProtocolError('an insight names a registered scenario')
        missing = {'node', 'statement', 'polarity', 'situation'} - set(spec)
        if missing:
            raise ProtocolError(f'a new insight needs {", ".join(sorted(missing))}')
        support = _support(spec.pop('support', None), known_experiment_nodes)
        scenario = spec.pop('scenario')
        fields = _insight_fields(state, {'conditions': '', **spec}, forbidden)
        insights[ident] = {'id': ident, **fields, 'scenario': scenario, 'support': support,
                           'status': 'active', 'revision': 1, 'updated_seq': seq}
    elif kind == 'insight.revise':
        ident = op.get('id')
        if ident not in insights or insights[ident]['status'] != 'active':
            raise ProtocolError('the revised insight is not active')
        fields = op.get('fields')
        if not isinstance(fields, Mapping) or not fields:
            raise ProtocolError('an insight revision changes at least one field')
        insights[ident].update(_insight_fields(state, dict(fields), forbidden))
        if 'support' in op:
            previous = insights[ident]['support']
            added = _support(op['support'], known_experiment_nodes)
            if added['campaign'] != previous['campaign']:
                raise ProtocolError('another campaign adds its own insight rather than revising this one')
            insights[ident]['support'] = {**added, 'node_ids': sorted(set(previous['node_ids']) | set(added['node_ids']))}
        insights[ident].update(revision=insights[ident]['revision'] + 1, updated_seq=seq)
    else:
        ident = op.get('id')
        if ident not in insights or insights[ident]['status'] != 'active':
            raise ProtocolError('the retracted insight is not active')
        insights[ident].update(status='retracted', updated_seq=seq)


def _patch_text(patch):
    """The submitted content that identifies a patch, whatever sequence it lands at."""
    return {key: patch[key] for key in ('author', 'reason', 'ops') if key in patch}


class KnowledgeTree:
    """One knowledge tree directory: patches, scenarios and the views derived from them."""

    def __init__(self, root: Path):
        self.root = Path(root)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / 'LOCK').open('a') as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def patches(self, upto: int | None = None) -> list[dict[str, Any]]:
        found = [read_json(path) for path in sorted((self.root / 'patches').glob('*.json'))]
        return [patch for patch in found if upto is None or patch['seq'] <= upto]

    def latest(self) -> int:
        names = sorted((self.root / 'patches').glob('*.json'))
        return int(names[-1].name.split('-', 1)[0]) if names else 0

    def scenarios(self) -> dict[str, dict[str, Any]]:
        return {path.stem: read_json(path) for path in sorted((self.root / 'scenarios').glob('*.json'))}

    def view(self, seq: int | None = None) -> dict[str, Any]:
        """The tree as it stood after patch ``seq`` (the latest when omitted)."""
        latest = self.latest()
        if seq is not None and not 0 <= seq <= latest:
            raise ProtocolError(f'knowledge sequence {seq} does not exist')
        cached = read_json(self.root / 'tree.json')
        if cached and cached['seq'] == (latest if seq is None else seq):
            return cached
        state = empty()
        for patch in self.patches(seq):
            _replay(state, patch)
        return state

    def register_scenario(self, scenario: Mapping[str, Any], *, forbidden_terms: Iterable[str] = ()) -> dict[str, Any]:
        """Record a scenario once; a changed setting is a new scenario, never an edit."""
        ident = scenario.get('scenario_id')
        if not isinstance(ident, str) or not SCENARIO_ID.fullmatch(ident):
            raise ProtocolError('a scenario needs an ID such as mol-denovo-300')
        if set(scenario) != set(SCENARIO_FIELDS):
            raise ProtocolError(f'a scenario has exactly the fields {", ".join(SCENARIO_FIELDS)}')
        forbidden = {term.lower() for term in forbidden_terms if term}
        _check_text(canonical_text(scenario), 'the scenario', forbidden)
        with self._locked():
            path = self.root / 'scenarios' / f'{ident}.json'
            existing = read_json(path)
            if existing is not None and existing != dict(scenario):
                raise ProtocolError(f'scenario {ident} is already registered with different settings; '
                                    'a changed setting is a new scenario')
            if existing is None:
                write_json(path, dict(scenario))
        return dict(scenario)

    def append(self, patch: Mapping[str, Any], *, forbidden_terms: Iterable[str] = (),
               known_experiment_nodes: Iterable[str] | None = None) -> dict[str, Any]:
        """Validate one patch against the current tree and append it.

        Resubmitting an applied patch returns its sequence without applying it
        twice. A patch whose objects another patch changed after its
        ``base_seq`` is refused with :class:`KnowledgeConflict`; the writer
        rereads the tree and writes again.
        """
        identity = 'p-' + canonical_hash(_patch_text(patch))[:16]
        with self._locked():
            recorded = self.patches()
            for existing in recorded:
                if existing['patch_id'] == identity:
                    return {'seq': existing['seq'], 'patch_id': identity, 'already_applied': True}
            state = self.view()
            base = patch.get('base_seq')
            if not isinstance(base, int) or isinstance(base, bool) or not 0 <= base <= state['seq']:
                raise ProtocolError('a knowledge patch names the base_seq of the tree it read')
            clash = set().union(*(touched(p) for p in recorded if p['seq'] > base)) & touched(patch)
            if clash:
                raise KnowledgeConflict(f'knowledge objects {", ".join(sorted(clash))} changed after sequence {base}; '
                                        'reread the tree and write the patch again', state['seq'])
            scenarios = sorted(self.scenarios())
            state = apply(state, patch, scenarios=scenarios, forbidden_terms=forbidden_terms,
                          known_experiment_nodes=known_experiment_nodes)
            record = {**_patch_text(patch), 'patch_id': identity, 'seq': state['seq'], 'base_seq': base,
                      'scenarios': scenarios, 'at': utc_now()}
            write_json(self.root / 'patches' / f"{state['seq']:06d}-{identity}.json", record)
            write_json(self.root / 'tree.json', state)
            self._write_cards(state)
        return {'seq': state['seq'], 'patch_id': identity, 'already_applied': False}

    def _write_cards(self, state):
        directory = self.root / 'cards'
        directory.mkdir(parents=True, exist_ok=True)
        live = {ident for ident, node in state['nodes'].items() if node['status'] == 'active'}
        for path in directory.glob('*.md'):
            if path.stem not in live:
                path.unlink()
        for ident in live:
            target = directory / f'{ident}.md'
            text = card(state, ident)
            if not target.is_file() or target.read_text(encoding='utf-8') != text:
                target.write_text(text, encoding='utf-8')


def _replay(state, patch):
    """Fold a recorded patch in place: it was validated when appended, against the scenarios then known."""
    apply(state, patch, scenarios=patch.get('scenarios', ()), in_place=True)


def canonical_text(value: Any) -> list[str]:
    """Every string inside a JSON value."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [text for item in value.values() for text in canonical_text(item)]
    if isinstance(value, list):
        return [text for item in value for text in canonical_text(item)]
    return []


def path(state: Mapping[str, Any], ident: str) -> list[str]:
    """Node IDs from the root down to ``ident``."""
    chain, current = [], resolve(state, ident)
    while current is not None and current not in chain:
        chain.append(current)
        current = state['nodes'][current]['parent']
    return list(reversed(chain))


def children(state: Mapping[str, Any], ident: str | None) -> list[str]:
    return sorted(child for child, node in state['nodes'].items()
                  if node['parent'] == ident and node['status'] == 'active')


def node_insights(state: Mapping[str, Any], ident: str) -> list[dict[str, Any]]:
    return [insight for _, insight in sorted(state['insights'].items())
            if insight['node'] == ident and insight['status'] == 'active']


def card(state: Mapping[str, Any], ident: str) -> str:
    """One node as a reader opens it: where it sits, what it is and what was learned."""
    ident = resolve(state, ident)
    node = state['nodes'][ident]
    lines = [f"# {node['name']} (`{ident}`)", '',
             'Path: ' + ' > '.join(state['nodes'][step]['name'] for step in path(state, ident)), '',
             f"Principle: {node['principle']}"]
    if node['situations']:
        lines += ['', 'Situations it addresses:'] + [f'- {item}' for item in node['situations']]
    if node['recipe']:
        lines += ['', f"Best known recipe: {node['recipe']}"]
    below = children(state, ident)
    if below:
        lines += ['', 'Children:'] + [f"- `{child}` {state['nodes'][child]['name']}" for child in below]
    if node['related']:
        lines += ['', 'Related: ' + ', '.join(f'`{item}`' for item in node['related'])]
    found = node_insights(state, ident)
    lines += ['', '## Insights', '']
    for insight in found:
        support = insight['support']
        lines.append(f"- [{insight['polarity']}] {insight['statement']} (`{insight['id']}`)")
        lines.append(f"  Situation: {insight['situation']}")
        if insight['conditions']:
            lines.append(f"  Conditions: {insight['conditions']}")
        lines.append(f"  Scenario `{insight['scenario']}`; support {support['campaign']}"
                     + (f" round {support['round']}" if support['round'] is not None else '')
                     + (': ' + ', '.join(support['node_ids']) if support['node_ids'] else ''))
    if not found:
        lines.append('None yet.')
    return '\n'.join(lines) + '\n'


def outline(state: Mapping[str, Any], limit: int = 160) -> str:
    """The whole tree, one active node per line, indented by depth."""
    lines = []

    def walk(parent, depth):
        for ident in children(state, parent):
            node = state['nodes'][ident]
            principle = node['principle'] if len(node['principle']) <= limit else node['principle'][:limit - 3] + '...'
            count = len(node_insights(state, ident))
            lines.append(f"{'  ' * depth}- `{ident}` {node['name']}: {principle} [{count} insight{'s' * (count != 1)}]")
            walk(ident, depth + 1)

    walk(None, 0)
    return '\n'.join(lines) + ('\n' if lines else '')


def _tokens(text: str) -> set[str]:
    return {word for word in re.findall(r'\w+', text.lower()) if len(word) > 2}


def search(state: Mapping[str, Any], query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Active nodes ranked by keyword overlap with a described research situation."""
    wanted = _tokens(query)
    results = []
    for ident, node in state['nodes'].items():
        if node['status'] != 'active':
            continue
        insights = node_insights(state, ident)
        fields = {'name': node['name'], 'situations': ' '.join(node['situations']), 'principle': node['principle'],
                  'recipe': node['recipe'],
                  'insights': ' '.join(f"{i['statement']} {i['situation']} {i['conditions']}" for i in insights)}
        score = sum(weight for key, weight in SEARCH_WEIGHTS.items()
                    for word in wanted if word in _tokens(fields[key]))
        if score:
            matching = sorted(insights, key=lambda i: -len(wanted & _tokens(f"{i['statement']} {i['situation']}")))
            results.append({'id': ident, 'name': node['name'],
                            'path': [state['nodes'][step]['name'] for step in path(state, ident)],
                            'principle': node['principle'], 'situations': node['situations'],
                            'recipe': node['recipe'], 'score': score,
                            'insights': [{key: i[key] for key in ('id', 'polarity', 'statement', 'situation', 'scenario')}
                                         for i in matching[:3]]})
    results.sort(key=lambda item: (-item['score'], item['id']))
    return results[:limit]
