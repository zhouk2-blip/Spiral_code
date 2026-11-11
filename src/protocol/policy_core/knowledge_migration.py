"""Move a published catalog into the research knowledge tree, one family at a time.

The catalog's active families become roots and its active mechanisms their
candidate children. Curate then screens each root in migration mode: it keeps
algorithmic and structural mechanisms, rewritten in transferable language with
the insights their experiments taught, and removes local tuning. A human reads
the screening report before anything is applied. Removed and retired identities
resolve through the run's own alias table, so a campaign's old references keep
working while the shared tree stays clean.

Nothing here writes a run or a tree except :func:`apply`, which the cutover
runbook calls after the review.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import ProtocolError, read_json, write_json
from . import knowledge_tree as kt

#: Legacy text a migration request carries, per field.
TEXT_LIMIT = 4000
VARIANT_LIMIT = 8
VARIANT_TEXT_LIMIT = 300
DECISIONS = ('kept', 'removed')


def objective_terms(repo: Path) -> list[str]:
    """Every Objective name the campaign optimizes or holds out; no tree text may contain one."""
    terms = set()
    for name in ('data/benchmark_tasks.json', 'data/heldout_tasks.json'):
        suite = read_json(Path(repo) / name) or {}
        terms.update(task['slug'] for task in suite.get('tasks', []))
    return sorted(terms)


def redact(text: Any, terms: Iterable[str]) -> str:
    """Legacy text with every Objective name replaced, before Curate reads it."""
    text = str(text or '')
    for term in sorted(terms, key=len, reverse=True):
        text = re.sub(re.escape(term), 'an Objective', text, flags=re.IGNORECASE)
    return text


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 3] + '...'


def _live(objects, ident):
    """The active identity a retired catalog object was replaced by, if any."""
    seen = set()
    while ident in objects and objects[ident].get('lifecycle') != 'active' and ident not in seen:
        seen.add(ident)
        replaced = objects[ident].get('replaced_by') or []
        if not replaced:
            return None
        ident = replaced[0]
    return ident if ident in objects and objects[ident].get('lifecycle') == 'active' else None


def legacy_structure(release: Mapping[str, Any]) -> dict[str, Any]:
    """Roots, candidate children and legacy aliases, before any screening."""
    families, mechanisms = release['families'], release['mechanisms']
    roots = sorted(ident for ident, family in families.items() if family.get('lifecycle') == 'active')
    children, aliases = {root: [] for root in roots}, {}
    for ident, mechanism in sorted(mechanisms.items()):
        if mechanism.get('lifecycle') != 'active':
            continue
        homes = [home for home in (_live(families, f) for f in mechanism.get('family_ids', [])) if home]
        if not homes:
            raise ProtocolError(f'catalog mechanism {ident} belongs to no active family')
        children[homes[0]].append({'id': ident, 'related': sorted(set(homes[1:]) - {homes[0]})})
    for objects in (families, mechanisms):
        for ident, item in objects.items():
            if item.get('lifecycle') != 'active':
                target = _live(objects, ident)
                if target:
                    aliases[ident] = target
    return {'roots': roots, 'children': children, 'aliases': aliases}


def _outcomes(release, mechanism_id):
    found = []
    for node_id, entry in sorted(release['entries'].items()):
        if mechanism_id not in entry.get('mechanism_ids', []):
            continue
        score = entry.get('score') or {}
        found.append({'node_id': node_id, 'direction': entry.get('direction'),
                      'mechanism_result': (entry.get('latest') or {}).get('mechanism_result'),
                      'paired_mean_delta': score.get('paired_mean_delta') if score.get('paired_complete') else None,
                      'headline': (entry.get('finding') or {}).get('headline')})
    return found


def requests(release: Mapping[str, Any], *, campaign: str, scenario_id: str,
             terms: Iterable[str]) -> list[dict[str, Any]]:
    """One bounded Curate migration request per root, legacy text redacted of Objective names."""
    terms = list(terms)
    structure = legacy_structure(release)
    found = []
    for root in structure['roots']:
        family = release['families'][root]

        def text(value):
            return _clip(redact(value, terms), TEXT_LIMIT)

        mechanisms = []
        for child in structure['children'][root]:
            mechanism = release['mechanisms'][child['id']]
            outcomes = _outcomes(release, child['id'])
            for outcome in outcomes:
                outcome['headline'] = text(outcome['headline']) if outcome['headline'] else None
            mechanisms.append({
                'mechanism_id': child['id'], 'related_roots': child['related'],
                **{key: text(mechanism.get(key)) for key in ('name', 'principle', 'intervention', 'boundary',
                                                             'conditions', 'constraints')},
                'variants': [{'node_id': variant.get('node_id'), 'direction': variant.get('direction'),
                              'description': _clip(redact(variant.get('description'), terms), VARIANT_TEXT_LIMIT)}
                             for variant in mechanism.get('variants', [])[:VARIANT_LIMIT]],
                'variant_count': len(mechanism.get('variants', [])),
                'outcomes': outcomes})
        found.append({'mode': 'migration', 'campaign': campaign, 'scenario_id': scenario_id,
                      'catalog_version': release['version'],
                      'root': {'family_id': root, **{key: text(family.get(key)) for key in ('name', 'principle', 'boundary')}},
                      'mechanisms': mechanisms})
    return found


def check_response(request: Mapping[str, Any], response: Mapping[str, Any]) -> dict[str, Any]:
    """Check one root's screening against its request; return the screening by mechanism.

    Every legacy mechanism is decided once. The root and every kept mechanism are
    created under their legacy IDs inside this root's subtree. A removed mechanism
    resolves to the root or a kept mechanism of the same root. Insights cite only
    the experiments this root's mechanisms recorded.
    """
    root = request['root']['family_id']
    legacy = {m['mechanism_id']: m for m in request['mechanisms']}
    screening = {}
    for item in response.get('screening', []):
        ident = item.get('mechanism_id')
        if ident not in legacy:
            raise ProtocolError(f'screening names {ident}, which is not a mechanism of root {root}')
        if ident in screening:
            raise ProtocolError(f'mechanism {ident} is screened twice')
        if item.get('decision') not in DECISIONS or not str(item.get('reason') or '').strip():
            raise ProtocolError(f'mechanism {ident} needs a decision (kept or removed) and a reason')
        screening[ident] = dict(item)
    if set(legacy) - set(screening):
        raise ProtocolError('screening omits ' + ', '.join(sorted(set(legacy) - set(screening))))
    patch = response.get('patch') or {}
    created = {}
    for op in patch.get('ops', []):
        if op.get('op') == 'node.create':
            created[op['node']['id']] = op['node'].get('parent')
        elif op.get('op') != 'insight.add':
            raise ProtocolError('a migration patch only creates nodes and adds insights')
    if created.get(root, 'missing') is not None:
        raise ProtocolError(f'the migration patch creates root {root} with no parent')

    def inside(ident, seen=()):
        parent = created.get(ident)
        return ident == root or (parent is not None and parent not in seen and inside(parent, (*seen, ident)))

    for ident, parent in created.items():
        if ident != root and not inside(ident):
            raise ProtocolError(f'node {ident} lies outside root {root}')
        if ident in legacy and screening[ident]['decision'] != 'kept':
            raise ProtocolError(f'removed mechanism {ident} may not be created')
    kept = {ident for ident, item in screening.items() if item['decision'] == 'kept'}
    if kept - set(created):
        raise ProtocolError('kept mechanisms are not created: ' + ', '.join(sorted(kept - set(created))))
    for ident, item in screening.items():
        if item['decision'] == 'removed' and item.get('alias_to', root) not in kept | {root}:
            raise ProtocolError(f'removed mechanism {ident} resolves to the root or a kept mechanism of this root')
    cited = {outcome['node_id'] for m in request['mechanisms'] for outcome in m['outcomes']}
    for op in patch.get('ops', []):
        if op.get('op') == 'insight.add':
            support = op['insight'].get('support') or {}
            if support.get('campaign') != request['campaign'] or set(support.get('node_ids', [])) - cited:
                raise ProtocolError(f"insight {op['insight'].get('id')} cites experiments outside root {root}")
    return screening


def report(pairs: Iterable[tuple[Mapping[str, Any], Mapping[str, Any]]]) -> str:
    """The screening a human reviews before the migration is applied."""
    lines = ['# Knowledge tree migration screening', '']
    totals = {decision: 0 for decision in DECISIONS}
    for request, response in pairs:
        screening = check_response(request, response)
        lines += [f"## {request['root']['name']} (`{request['root']['family_id']}`)", '',
                  '| Mechanism | Decision | Reason |', '|---|---|---|']
        legacy = {m['mechanism_id']: m['name'] for m in request['mechanisms']}
        for ident in sorted(screening):
            item = screening[ident]
            totals[item['decision']] += 1
            target = f" (resolves to `{item.get('alias_to', request['root']['family_id'])}`)" if item['decision'] == 'removed' else ''
            reason = item['reason'].replace('|', '/').replace('\n', ' ')
            lines.append(f"| `{ident}` {legacy[ident].replace('|', '/')} | {item['decision']}{target} | {reason} |")
        lines.append('')
    lines.insert(2, f"Kept {totals['kept']}, removed {totals['removed']}.\n")
    return '\n'.join(lines) + '\n'


def apply(tree: kt.KnowledgeTree, pairs: Iterable[tuple[Mapping[str, Any], Mapping[str, Any]]], *,
          alias_path: Path, release: Mapping[str, Any], terms: Iterable[str]) -> dict[str, Any]:
    """Append each reviewed root and write the run's alias table for every legacy identity."""
    pairs = list(pairs)
    terms = list(terms)
    aliases = dict(legacy_structure(release)['aliases'])
    applied = []
    for request, response in pairs:
        screening = check_response(request, response)
        known = [o['node_id'] for m in request['mechanisms'] for o in m['outcomes']]
        patch = {**response['patch'], 'base_seq': tree.latest(),
                 'author': {'role': 'curate', 'campaign': request['campaign'], 'mode': 'migration'},
                 'reason': response['patch'].get('reason') or f"Migrate catalog family {request['root']['family_id']}"}
        applied.append(tree.append(patch, forbidden_terms=terms, known_experiment_nodes=known))
        for ident, item in screening.items():
            if item['decision'] == 'removed':
                aliases[ident] = item.get('alias_to', request['root']['family_id'])
    # A mechanism the catalog filed under several families keeps the others as
    # related links, once every root exists.
    state = tree.view()
    links = []
    for request, _ in pairs:
        for mechanism in request['mechanisms']:
            ident = mechanism['mechanism_id']
            node = state['nodes'].get(ident)
            if not node or node['status'] != 'active':
                continue
            related = {root for root in mechanism['related_roots']
                       if state['nodes'].get(root, {}).get('status') == 'active'} - {ident}
            if related - set(node['related']):
                links.append({'op': 'node.revise', 'id': ident, 'fields': {'related': sorted(related | set(node['related']))}})
    if links:
        applied.append(tree.append({'base_seq': tree.latest(), 'ops': links,
                                    'author': {'role': 'migration', 'campaign': pairs[0][0]['campaign']},
                                    'reason': 'Keep the other catalog families of multi-family mechanisms as related links.'},
                                   forbidden_terms=terms))
    # A legacy alias to a removed mechanism follows it to where that mechanism went.
    for ident in list(aliases):
        seen, target = {ident}, aliases[ident]
        while target in aliases and target not in seen:
            seen.add(target)
            target = aliases[target]
        aliases[ident] = target
    write_json(Path(alias_path), {'catalog_version': release['version'], 'aliases': dict(sorted(aliases.items()))})
    return {'patches': applied, 'aliases': len(aliases)}


def load_pairs(directory: Path) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Requests and their answered responses from a migration working directory."""
    pairs = []
    for path in sorted((Path(directory) / 'requests').glob('*.json')):
        response = read_json(Path(directory) / 'responses' / path.name)
        if response is None:
            raise ProtocolError(f'migration request {path.name} has no response yet')
        pairs.append((read_json(path), response))
    return pairs


def prepare(release: Mapping[str, Any], directory: Path, *, campaign: str, scenario_id: str,
            terms: Iterable[str]) -> list[Path]:
    """Write one request file per root into a migration working directory."""
    written = []
    for request in requests(release, campaign=campaign, scenario_id=scenario_id, terms=terms):
        path = Path(directory) / 'requests' / f"{request['root']['family_id']}.json"
        write_json(path, request)
        written.append(path)
    (Path(directory) / 'responses').mkdir(parents=True, exist_ok=True)
    return written


def request_size(request: Mapping[str, Any]) -> int:
    return len(json.dumps(request, ensure_ascii=False))
