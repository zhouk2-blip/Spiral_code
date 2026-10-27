"""Read-only export of finalized node archives to a separate Git worktree.

No evaluator or campaign transition is reachable from this module. Source files
are copied or losslessly compressed, with reversible paths and content hashes.
"""

from __future__ import annotations

import ast
import difflib
import gzip
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from . import ProtocolError, TERMINAL_TICKET_STATES, canonical_hash, file_sha256, read_json, write_json
from .catalog import comparison
from src.evaluator import candidate_bundle

FORMAT_VERSION = 1
COMPRESS_AT = 1024 * 1024
PART_BYTES = 40 * 1024 * 1024
MAX_FILE_BYTES = 100 * 1024 * 1024
EXCLUDED_DIRS = {
    '.git',
    '.venv',
    'venv',
    '__pycache__',
    'wheelhouse',
    '.wheelhouse',
    '.cache',
    'cache',
    'downloads',
    '.candidate-cache',
    'staging',
    'tmp',
}
REQUIRED = ('optimize.py', 'requirements.lock', 'assembled.json', 'result.json', 'source.ref', 'source.sha')
GENERATED = {
    'README.md',
    'FILES.md',
    'publication.json',
    'source-map.json',
    'comparison.json',
    'parent.diff',
    'evidence',
    'publication-record.json',
    'restore_archives.py',
    'ticket-history',
}


def run_settings(run):
    return read_json(run / 'policy/settings.json') or read_json(run / 'policy/snapshot.json', {}).get(
        'settings', {}
    )


def fingerprint(path: Path) -> dict[str, int]:
    info = path.stat()
    return {
        'size': info.st_size,
        'mtime_ns': info.st_mtime_ns,
        'ctime_ns': info.st_ctime_ns,
        'inode': info.st_ino,
    }


def archive_files(node: Path) -> tuple[list[Path], list[str]]:
    files, excluded = [], []
    for base, dirs, names in os.walk(node, followlinks=False):
        directory = Path(base)
        for name in list(dirs):
            path = directory / name
            relative = path.relative_to(node).parts
            in_bundle = relative[0] == 'external' or (
                len(relative) >= 3 and relative[0] == 'attempts' and relative[2] == 'external'
            )
            if name in EXCLUDED_DIRS and (not in_bundle or name in candidate_bundle.IGNORED_DIRS):
                dirs.remove(name)
                excluded.append(str(path.relative_to(node)) + '/')
            elif path.is_symlink():
                raise ProtocolError(f'archive directory is a symlink: {path}')
        for name in names:
            path = directory / name
            if name.endswith(('.pyc', '.pyo')) or name == '.DS_Store':
                excluded.append(str(path.relative_to(node)))
                continue
            if path.is_symlink() or not path.is_file():
                raise ProtocolError(f'archive entry is not an ordinary file: {path}')
            files.append(path)
    return sorted(files), sorted(excluded)


def inventory(repo: Path, run_tags: list[str] | None = None) -> dict[str, Any]:
    runs = {}
    tags = run_tags or sorted(
        p.name for p in (repo / 'runs').iterdir() if p.is_dir() and (p / 'policy/snapshot.json').is_file()
    )
    for tag in tags:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', tag):
            raise ProtocolError('invalid run tag')
        run = repo / 'runs' / tag
        if not (run / 'policy/snapshot.json').is_file():
            raise ProtocolError(f'run has no campaign snapshot: {tag}')
        snapshot = read_json(run / 'policy/snapshot.json', {})
        rows, skipped = [], []
        active = [
            t for t in snapshot.get('tickets', {}).values() if t.get('status') not in TERMINAL_TICKET_STATES
        ]
        for node in sorted((run / 'nodes').glob('n-*')):
            if not node.is_dir() or node.is_symlink():
                continue
            metadata = read_json(run / 'policy/nodes' / (node.name + '.json'))
            missing = [name for name in REQUIRED if not (node / name).is_file()]
            busy = [
                t['ticket_id']
                for t in active
                if t.get('node_id') == node.name
                or (t.get('kind') in {'replication', 'baseline'} and t.get('parent_node_id') == node.name)
            ]
            if missing or metadata is None or busy:
                skipped.append(
                    {
                        'node_id': node.name,
                        'reason': 'archive not finalized or currently changing',
                        'missing': missing,
                        'ledger_missing': metadata is None,
                        'active_tickets': busy,
                    }
                )
                continue
            result = read_json(node / 'result.json')
            assembled = read_json(node / 'assembled.json')
            actual_hash = candidate_bundle.code_hash(
                node / 'optimize.py', (node / 'requirements.lock').read_bytes()
            )
            if (
                actual_hash != result.get('code_hash')
                or actual_hash != metadata.get('code_hash')
                or assembled.get('node_id') != node.name
            ):
                skipped.append(
                    {
                        'node_id': node.name,
                        'reason': 'archive source/lock identity disagrees with result or ledger',
                    }
                )
                continue
            files, excluded = archive_files(node)
            rows.append(
                {
                    'run_tag': tag,
                    'node_id': node.name,
                    'parent_id': metadata.get('parent_id'),
                    'lineage_id': metadata.get('lineage_id'),
                    'status': metadata.get('execution_status'),
                    'mechanism_result': metadata.get('mechanism_result'),
                    'seeds': sorted(
                        int(p.name[5:]) for p in node.glob('seed-*') if p.is_dir() and p.name[5:].isdigit()
                    ),
                    'file_count': len(files),
                    'bytes': sum(p.stat().st_size for p in files),
                    'excluded': excluded,
                    'missing_optional': [
                        name
                        for name in ('analysis.json', 'molecular.json', 'smoke')
                        if not (node / name).exists()
                    ],
                }
            )
        archived = {r['node_id'] for r in rows} | {r['node_id'] for r in skipped}
        for path in sorted((run / 'policy/nodes').glob('n-*.json')):
            if path.stem not in archived:
                skipped.append({'node_id': path.stem, 'reason': 'ledger node has no archived node directory'})
        for ticket in active:
            skipped.append(
                {
                    'ticket_id': ticket['ticket_id'],
                    'node_id': ticket.get('node_id'),
                    'reason': 'nonterminal ticket; no completed new archive to publish',
                    'status': ticket['status'],
                }
            )
        runs[tag] = {
            'nodes': rows,
            'unpublished': skipped,
            'campaign': {k: snapshot.get(k) for k in ('sequence', 'round', 'stage', 'campaign_status')},
        }
    return {'format_version': FORMAT_VERSION, 'runs': runs}


def source_model(source: str) -> dict[str, Any]:
    """Static, inspectable symbols and calls; never execute candidate code."""
    tree = ast.parse(source)
    symbols, classes, bindings = {}, {}, {}
    for item in tree.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols[item.name] = item
        elif isinstance(item, ast.ClassDef):
            classes[item.name] = item
            for child in item.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols[f'{item.name}.{child.name}'] = child
        elif isinstance(item, (ast.Assign, ast.AnnAssign)) and item.value is not None:
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            for target in targets:
                bindings[ast.unparse(target)] = {
                    'line': item.lineno,
                    'value': ast.unparse(item.value),
                    'ast_hash': canonical_hash(ast.dump(item, include_attributes=False)),
                }
    module_bindings = bindings
    edges = set()
    records = {}
    for name, item in symbols.items():
        owner = name.rsplit('.', 1)[0] if '.' in name else None
        bindings = {'self': owner, 'cls': owner} if owner else {}
        for child in ast.walk(item):
            if isinstance(child, ast.Assign) and isinstance(child.value, ast.Call):
                constructor = ast.unparse(child.value.func)
                if constructor in classes:
                    for target in child.targets:
                        bindings[ast.unparse(target)] = constructor
        calls = set()
        for child in ast.walk(item):
            if not isinstance(child, ast.Call):
                continue
            target = ast.unparse(child.func)
            calls.add(target)
            if isinstance(child.func, ast.Attribute):
                bound = bindings.get(ast.unparse(child.func.value))
                if bound:
                    target = f'{bound}.{child.func.attr}'
            if target in classes:
                target += '.__init__'
            if target in symbols and target != name:
                edges.add((name, target))
        records[name] = {
            'line': item.lineno,
            'end_line': item.end_lineno,
            'calls': sorted(calls),
            'docstring': ast.get_docstring(item),
            'ast_hash': canonical_hash(ast.dump(item, include_attributes=False)),
        }
    return {
        'module_docstring': ast.get_docstring(tree),
        'symbols': records,
        'module_bindings': module_bindings,
        'classes': {
            k: {'line': v.lineno, 'bases': [ast.unparse(b) for b in v.bases]} for k, v in classes.items()
        },
        'edges': sorted(edges),
    }


def changed_symbols(model, parent_model):
    previous = (parent_model or {}).get('symbols', {})
    previous_bindings = (parent_model or {}).get('module_bindings', {})
    bindings = model.get('module_bindings', {})
    return {
        'added': sorted(set(model['symbols']) - set(previous)),
        'modified': sorted(
            n
            for n in set(model['symbols']) & set(previous)
            if model['symbols'][n]['ast_hash'] != previous[n]['ast_hash']
        ),
        'removed': sorted(set(previous) - set(model['symbols'])),
        'module_changed': sorted(
            n
            for n, value in bindings.items()
            if value['ast_hash'] != previous_bindings.get(n, {}).get('ast_hash')
        ),
        'module_removed': sorted(set(previous_bindings) - set(bindings)),
    }


def mermaid(model, changes):
    symbols = model['symbols']
    edges = model['edges']
    lifecycle = {
        'main',
        'run',
        'prepare',
        'suggest',
        'observe',
        'ingest',
        'update',
        'update_current_batch',
        'propose',
        'tell',
        'ask',
        'select',
        'step',
        'sample_sequences',
        'fit',
        'posterior',
    }
    selected = [n for n in symbols if n.rsplit('.', 1)[-1] in lifecycle]
    priority = lambda n: (bool(re.search(r'diagnostic|receipt|hash|log|audit', n)), len(n))
    selected = list(dict.fromkeys(selected + sorted(changes['added'] + changes['modified'], key=priority)))[
        :18
    ]
    if not selected:
        selected = list(symbols)[:12]
    used_edges = [(a, b) for a, b in edges if a in selected and b in selected]
    # Compress call paths through helpers, explicitly marking indirect edges.
    graph = {}
    for a, b in edges:
        graph.setdefault(a, set()).add(b)
    indirect = set()
    for start in selected:
        pending = list(graph.get(start, set()))
        visited = set()
        while pending:
            target = pending.pop()
            if target in visited or target == start:
                continue
            visited.add(target)
            if target in selected:
                if (start, target) not in used_edges:
                    indirect.add((start, target))
            else:
                pending.extend(graph.get(target, set()))
    ids = {name: f'n{i}' for i, name in enumerate(selected)}
    lines = ['```mermaid', 'flowchart TD']
    for name in selected:
        lines.append(f'  {ids[name]}["{name} · L{symbols[name]["line"]}"]')
    for a, b in sorted(used_edges):
        lines.append(f'  {ids[a]} --> {ids[b]}')
    for a, b in sorted(indirect)[:20]:
        lines.append(f'  {ids[a]} -. "via helper calls" .-> {ids[b]}')
    lines.append('```')
    return '\n'.join(lines), selected


def _text(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def _number(value):
    return f'{value:.6f}' if isinstance(value, (int, float)) else 'not recorded'


def report_text(value):
    # Chemical SMILES such as [NH+](C) are text, not Markdown hyperlinks.
    return str(value).replace('[', r'\[').replace(']', r'\]')


def describe_node(repo, row, destination):
    run = repo / 'runs' / row['run_tag']
    nid = row['node_id']
    node = run / 'nodes' / nid
    metadata = read_json(run / 'policy/nodes' / (nid + '.json'))
    result = read_json(node / 'result.json')
    intent = result.get('research_intent') or metadata.get('research_intent', {})
    source = (node / 'optimize.py').read_text()
    model = source_model(source)
    parent_id = metadata.get('parent_id')
    parent_path = run / 'nodes' / str(parent_id) / 'optimize.py'
    parent_source = parent_path.read_text() if parent_path.is_file() else None
    changes = changed_symbols(model, source_model(parent_source) if parent_source is not None else None)
    diagram, displayed = mermaid(model, changes)
    write_json(
        destination / 'source-map.json',
        {
            **model,
            'changes_from_parent': changes,
            'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
            'parent_id': parent_id,
        },
    )
    if parent_source is not None:
        before = {
            p.relative_to(parent_path.parent).as_posix(): p
            for p in candidate_bundle.candidate_files(parent_path)
        }
        after = {
            p.relative_to(node).as_posix(): p for p in candidate_bundle.candidate_files(node / 'optimize.py')
        }
        patches = []
        for relative in sorted(set(before) | set(after)):
            old = before[relative].read_text(errors='replace') if relative in before else ''
            new = after[relative].read_text(errors='replace') if relative in after else ''
            patches.extend(
                difflib.unified_diff(
                    old.splitlines(True),
                    new.splitlines(True),
                    fromfile=f'{parent_id}/{relative}',
                    tofile=f'{nid}/{relative}',
                )
            )
        patch = ''.join(patches)
        (destination / 'parent.diff').write_text(patch)
    analysis = read_json(node / 'analysis.json') or result.get('analysis') or {}
    finding = analysis.get('finding_summary') or {}
    if isinstance(finding, str):
        finding = {'results': finding}
    replicas = {
        str(seed): read_json(run / 'policy/replicas' / nid / f'seed-{seed}.json', {}) for seed in row['seeds']
    }
    settings = run_settings(run)
    parent_replicas = {
        str(seed): read_json(run / 'policy/replicas' / str(parent_id) / f'seed-{seed}.json', {})
        for seed in settings.get('search_seeds', row['seeds'])
    }
    compared = comparison(
        metadata,
        replicas,
        parent_replicas,
        settings.get('search_seeds', row['seeds']),
        intent.get('expected_score_effect', {}).get('minimum_mean_effect'),
    )
    write_json(destination / 'comparison.json', compared)
    title = finding.get('headline') or intent.get('mechanism') or nid
    lines = [
        f'# {nid}',
        '',
        report_text(title),
        '',
        f'Run: [{row["run_tag"]}](../../README.md) · Lineage: `{row["lineage_id"]}` · '
        f'Archived execution status: `{row["status"]}` · Archived seeds: `{row["seeds"]}`',
        '',
        (
            f'Code Parent: [{parent_id}](../{parent_id}/README.md)'
            if parent_id
            else 'Code Parent: none (root implementation).'
        ),
        '',
        '## Method in the final source',
        '',
        'This page statically parses the archived [optimize.py](optimize.py) without executing candidate code. '
        'Source descriptions, implementation structure and experimental conclusions are presented separately. A static call relationship does not establish that a branch executed in an experiment.',
        '',
    ]
    if model['module_docstring']:
        lines += [
            'Module description from the source (original author text; the functions and differences below identify the actual variant):',
            '',
            '> ' + model['module_docstring'].replace('\n', '\n> '),
            '',
        ]
    classes = model['classes']
    if classes:
        lines += [
            'Components in the final implementation: '
            + ', '.join(f'[`{c}`](optimize.py#L{v["line"]})' for c, v in classes.items())
            + '.',
            '',
        ]
    lines += [
        'These call expressions come from the final function bodies and link to the implemented generation, modeling, selection and update steps.',
        '',
        '| Implementation step | Operations called by the final source (selection) |',
        '| --- | --- |',
    ]
    ignored = {'len', 'range', 'float', 'int', 'str', 'print', 'list', 'dict', 'set', 'sum', 'min', 'max'}
    for name in displayed:
        record = model['symbols'][name]
        calls = [
            c
            for c in record['calls']
            if c not in ignored and not re.search(r'log|hash|diagnostic|receipt', c)
        ]
        lines.append(
            f'| [`{name}`](optimize.py#L{record["line"]}) | '
            + ', '.join(f'`{_text(c)}`' for c in calls[:10])
            + ' |'
        )
    lines += [
        '',
        '## Source architecture',
        '',
        diagram,
        '',
        'Solid edges are statically resolved direct calls; dotted edges pass through helper functions. '
        'See [source-map.json](source-map.json) for all symbols, line numbers and edges. The graph does not infer the behavior of external libraries.',
        '',
        '## Changes from the Parent',
        '',
    ]
    if parent_source is None:
        lines += [
            (
                'A root implementation has no Parent diff.'
                if not parent_id
                else 'The Parent source is unavailable, so a reliable source diff cannot be generated.'
            ),
            '',
        ]
    else:
        lines += [
            'Function ASTs compare the final source while excluding comment-only and formatting-only changes. The complete line-by-line diff is in [parent.diff](parent.diff).',
            '',
        ]
        for kind, label in [('added', 'Added'), ('modified', 'Modified'), ('removed', 'Removed')]:
            lines.append(f'- {label}: ' + (', '.join(f'`{n}`' for n in changes[kind]) or 'none') + '.')
        candidates = sorted(
            changes['added'] + changes['modified'],
            key=lambda n: (
                bool(re.search(r'diagnostic|receipt|audit|hash|log', n)),
                model['symbols'][n]['end_line'] - model['symbols'][n]['line'],
            ),
        )
        lines += [
            '',
            'Changed implementation excerpts (source facts, not evidence of experimental benefit):',
            '',
        ]
        source_lines = source.splitlines()
        for name in candidates[:3]:
            rec = model['symbols'][name]
            start = rec['line'] - 1
            end = min(rec['end_line'], start + 22)
            lines += [
                f'[`{name}`](optimize.py#L{rec["line"]}): ',
                '',
                '```python',
                '\n'.join(source_lines[start:end]),
                '```',
                '',
            ]
    if changes['module_changed']:
        lines += [
            'Added or changed module-level assignments from the final source (follow the source link for long expressions):',
            '',
            '| Name | Final assignment expression |',
            '| --- | --- |',
        ]
        for name in changes['module_changed']:
            value = model['module_bindings'][name]
            expression = value['value'] if len(value['value']) <= 400 else value['value'][:400] + ' …'
            lines.append(f'| [`{_text(name)}`](optimize.py#L{value["line"]}) | `{_text(expression)}` |')
        lines.append('')
    if changes['module_removed']:
        lines += [
            'Removed module-level assignments: '
            + ', '.join(f'`{n}`' for n in changes['module_removed'])
            + '.',
            '',
        ]
    lines += [
        '## Registered expectations (not validated conclusions)',
        '',
        report_text(intent.get('mechanism', 'No registered mechanism was recorded.')),
        '',
        '**Expected score effect:** '
        + json.dumps(intent.get('expected_score_effect', {}), ensure_ascii=False),
        '',
        '**Preregistered falsifier:** ' + report_text(intent.get('falsifier', 'not recorded.')),
        '',
        '## Recorded evaluations',
        '',
        '| Seed | Execution status | Final macro score | Evaluation result | Trajectories and logs |',
        '| --- | --- | ---: | --- | --- |',
    ]
    for seed in row['seeds']:
        replica = replicas[str(seed)]
        summary = read_json(node / f'seed-{seed}/summary.json', {})
        lines.append(
            f'| {seed} | {_text(replica.get("execution_status",summary.get("status","not recorded")))} | '
            f'{_number(replica.get("macro_score",summary.get("val_score")))} | '
            f'[summary](seed-{seed}/summary.json) | [seed-{seed}](seed-{seed}/) |'
        )
    lines += [
        '',
        f'Complete Child panel: `{compared["child_complete"]}`; Complete Parent pairing: `{compared["paired_complete"]}`; '
        f'Compatible matched seeds: `{compared["matched_seeds"]}`; Paired mean difference: `{_number(compared["paired_mean_delta"])}`.',
        '',
        'Values are computed from the recorded replicas. Seeds with incompatible conditions are excluded from pairing. '
        'See [comparison.json](comparison.json). An incomplete panel does not establish complete contribution evidence.',
        '',
        '## Experimental conclusions and limitations',
        '',
        f'Original Analyze verdict: `{analysis.get("mechanism_result","not recorded")}`; '
        f'Falsifier status: `{analysis.get("falsifier_status","not recorded")}`. '
        'Both original values are retained. Interpret the affected evidence layer against the registered conditions and measurements.',
        '',
    ]
    for label, key in [('Observed results', 'results'), ('Interpretation and open questions', 'insights')]:
        if finding.get(key):
            lines += [f'**{label} (original analysis report):**', '', report_text(finding[key]), '']
    if not finding:
        lines += [
            'The original archive has no usable finding_summary. No new mechanism conclusion is invented here.',
            '',
        ]
        for measurement in analysis.get('observable_measurements', []):
            lines += [
                f'**Measurement in the original report: {measurement.get("name", "unnamed")}**',
                '',
                report_text(measurement.get('value', 'No observed value was recorded.')),
                '',
                '**Parent comparison for this measurement:** '
                + report_text(measurement.get('parent_value', 'not recorded.')),
                '',
            ]
    if analysis.get('applicability_conditions'):
        lines += ['**Applicability conditions in the original report:**', '']
        lines += ['- ' + report_text(c) for c in analysis['applicability_conditions']]
        lines.append('')
    lines += [
        'These passages quote the archived reports. Source presence, local activation, score changes and successful combinations are distinct forms of evidence. '
        'The separate [ledger snapshot](evidence/node.json) may include subsequent replication analyses.',
        '',
        '## Files and provenance',
        '',
        '- [optimize.py](optimize.py) · [requirements.lock](requirements.lock)',
        '- [assembled.json](assembled.json) · [result.json](result.json)',
        '- [source.ref](source.ref) · [source.sha](source.sha)',
        '- [Complete file manifest and original SHA-256 hashes](publication.json) · [File index](FILES.md)',
        '- [Final source symbol index](source-map.json) · [Comparison data](comparison.json)',
        '',
    ]
    for name in ('analysis.json', 'molecular.json', 'smoke'):
        lines.append(
            f'- [{name}]({name}{"/" if name=="smoke" else ""})'
            if (node / name).exists()
            else f'- `{name}`: absent from the original server archive; no replacement was fabricated or borrowed from another node.'
        )
    lines += [
        '',
        '`source.ref` / `source.sha` retain the original Git provenance recorded for the experiment. '
        'Historical `node/...` remote refs may no longer resolve after cleanup. This directory preserves the source bytes and content hashes. '
        'Future Children start from the framework branch and inherit archived source without depending on the old experiment branches.',
        '',
        'Large logs are stored losslessly as `.gz`, split when necessary. `publication.json` records every original filename, size and content hash. '
        'Restoration preserves every log line. From the experiments checkout, run:',
        '',
        '```bash',
        f'python3 restore_archives.py runs/{row["run_tag"]}/nodes/{nid} --output /tmp/{row["run_tag"]}-{nid}',
        '```',
        '',
    ]
    (destination / 'README.md').write_text('\n'.join(lines))


def copy_artifact(source: Path, root: Path, relative: str, *, compress_at=COMPRESS_AT, part_bytes=PART_BYTES):
    before = fingerprint(source)
    hasher = hashlib.sha256()
    compressed = before['size'] >= compress_at and source.suffix in {'.log', '.jsonl', '.txt'}
    stored_name = relative + '.gz' if compressed else relative
    target = root / stored_name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or list(target.parent.glob(target.name + '.part-*')):
        raise ProtocolError(f'published filename collision: {stored_name}')
    with source.open('rb') as src, target.open('wb') as dst:
        writer = (
            gzip.GzipFile(filename='', mode='wb', compresslevel=6, fileobj=dst, mtime=0)
            if compressed
            else dst
        )
        try:
            for block in iter(lambda: src.read(1024 * 1024), b''):
                hasher.update(block)
                writer.write(block)
        finally:
            if compressed:
                writer.close()
    if fingerprint(source) != before:
        raise ProtocolError(f'archive changed during export: {source}')
    stored = []
    # The compressed-part target is not a limit on directly readable reports.
    # Preserve raw artifacts below the existing publication file limit.
    if not compressed and target.stat().st_size >= MAX_FILE_BYTES:
        raise ProtocolError(f'large noncompressible artifact requires explicit storage support: {source}')
    if compressed and target.stat().st_size > part_bytes:
        with target.open('rb') as stream:
            for number, block in enumerate(iter(lambda: stream.read(part_bytes), b''), 1):
                part = root / (stored_name + f'.part-{number:04d}')
                part.write_bytes(block)
                stored.append(
                    {
                        'path': str(part.relative_to(root)),
                        'size': len(block),
                        'sha256': hashlib.sha256(block).hexdigest(),
                    }
                )
        target.unlink()
    else:
        stored.append({'path': stored_name, 'size': target.stat().st_size, 'sha256': file_sha256(target)})
    return {
        'path': relative,
        'size': before['size'],
        'sha256': hasher.hexdigest(),
        'encoding': 'gzip' if compressed else 'identity',
        'stored': stored,
    }, before


def build_node(repo: Path, row: dict, export: Path, cache: Path, *, refresh_docs=False) -> dict[str, Any]:
    run = repo / 'runs' / row['run_tag']
    source = run / 'nodes' / row['node_id']
    files, excluded = archive_files(source)
    extra = [run / 'policy/nodes' / (row['node_id'] + '.json')]
    extra += sorted((run / 'policy/replicas' / row['node_id']).glob('seed-*.json'))
    # Comparison and source diff depend on the Parent; its hashes invalidate
    # generated documentation even when this node itself did not change.
    parent = row.get('parent_id')
    dependencies = extra + ([run / 'nodes' / parent / 'optimize.py'] if parent else [])
    if parent:
        dependencies += sorted((run / 'policy/replicas' / parent).glob('seed-*.json'))
    settings_file = run / 'policy/settings.json'
    dependencies += [settings_file if settings_file.exists() else run / 'policy/snapshot.json']
    stamps = {str(p.relative_to(repo)): fingerprint(p) for p in files + dependencies if p.is_file()}
    generator = file_sha256(Path(__file__))
    state_file = cache / 'nodes' / row['run_tag'] / (row['node_id'] + '.json')
    previous = read_json(state_file, {})
    destination = export / 'runs' / row['run_tag'] / 'nodes' / row['node_id']
    if (
        previous.get('sources') == stamps
        and (destination / 'publication.json').is_file()
        and (destination / 'README.md').is_file()
    ):
        manifest = read_json(destination / 'publication.json')
        if all(
            (destination / s['path']).is_file() and (destination / s['path']).stat().st_size == s['size']
            for f in manifest['files']
            for s in f['stored']
        ):
            if refresh_docs or previous.get('generator') != generator:
                describe_node(repo, row, destination)
                write_json(state_file, {'sources': stamps, 'generator': generator})
                return {
                    **row,
                    'unchanged': False,
                    'stored_bytes': manifest['stored_bytes'],
                    'changed_bytes': 0,
                }
            return {**row, 'unchanged': True, 'stored_bytes': manifest['stored_bytes']}
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='node-', dir=cache) as tmp:
        target = Path(tmp)
        entries = []
        for path in files:
            relative = str(path.relative_to(source))
            # Publication documentation never replaces an original artifact.
            reserved = Path(relative).parts[0] in GENERATED or relative.startswith('original-artifacts/')
            stored_relative = 'original-artifacts/' + relative if reserved else relative
            item, _ = copy_artifact(path, target, stored_relative)
            item['path'] = relative
            entries.append(item)
        for path in extra:
            if path.is_file():
                relative = 'evidence/node.json' if path == extra[0] else 'evidence/replicas/' + path.name
                copy_artifact(path, target, relative)
        manifest = {
            'format_version': FORMAT_VERSION,
            'run_tag': row['run_tag'],
            'node_id': row['node_id'],
            'parent_id': parent,
            'source_directory': f'runs/{row["run_tag"]}/nodes/{row["node_id"]}',
            'files': entries,
            'excluded': excluded,
            'missing_optional': row['missing_optional'],
            'source_bytes': sum(e['size'] for e in entries),
            'stored_bytes': sum(s['size'] for e in entries for s in e['stored']),
            'source_ref': (source / 'source.ref').read_text().strip(),
            'source_sha': (source / 'source.sha').read_text().strip(),
            'note': 'Original archive bytes; gzip is lossless and reversible. README, source-map, comparison and evidence/ are additive publication material.',
        }
        describe_node(repo, row, target)
        write_json(target / 'publication.json', manifest)
        listing = [
            '# Archived files',
            '',
            '| Original path | Original bytes | Published file(s) |',
            '| --- | ---: | --- |',
        ]
        for entry in entries:
            links = ' · '.join(f'[{Path(s["path"]).name}]({s["path"]})' for s in entry['stored'])
            listing.append(f'| `{entry["path"]}` | {entry["size"]:,} | {links} |')
        (target / 'FILES.md').write_text('\n'.join(listing) + '\n')
        for relative, before in stamps.items():
            if fingerprint(repo / relative) != before:
                raise ProtocolError('archive or comparison changed during export: ' + relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            backup = cache / ('previous-' + row['run_tag'] + '-' + row['node_id'])
            if backup.exists():
                shutil.rmtree(backup)
            os.replace(destination, backup)
        os.replace(target, destination)
        write_json(state_file, {'sources': stamps, 'generator': generator})
    return {**row, 'unchanged': False, 'stored_bytes': manifest['stored_bytes']}


def write_indexes(export: Path, report: dict, repository_url: str):
    overview = [
        '# SPIRAL archived experiments',
        '',
        f'Research framework: [{repository_url}/tree/agent/root]({repository_url}/tree/agent/root).',
        '',
        'This branch contains actual server node archives. It does not contain execution environments, '
        'download caches, wheelhouses or staging directories. Failed and incomplete evaluations remain visible '
        'when their node was finalized; absent reports are marked as absent.',
        '',
        'Large logs are losslessly gzip-compressed and, when necessary, split. '
        'Each node supplies original paths, sizes and SHA-256 hashes in `publication.json`. '
        '[restore_archives.py](restore_archives.py) reconstructs and verifies the original archive files.',
        '',
        '| Run | Archived nodes | Unpublished entries |',
        '| --- | ---: | ---: |',
    ]
    for tag, run in sorted(report['runs'].items()):
        root = export / 'runs' / tag
        root.mkdir(parents=True, exist_ok=True)
        nodes = run['nodes']
        write_json(root / 'index.json', run)
        overview.append(f'| [{tag}](runs/{tag}/README.md) | {len(nodes)} | {len(run["unpublished"])} |')
        lines = [
            f'# {tag}',
            '',
            '[All runs](../../README.md) · [Machine-readable index](index.json)',
            '',
            f'{len(nodes)} archived nodes. Campaign snapshot: `{json.dumps(run["campaign"],sort_keys=True)}`.',
            '',
            '| Node | Lineage | Parent | Execution | Seeds | Missing optional artifacts |',
            '| --- | --- | --- | --- | --- | --- |',
        ]
        for row in sorted(nodes, key=lambda x: (x.get('lineage_id') or '', x['node_id'])):
            parent = row.get('parent_id')
            parent_link = f'[{parent}](nodes/{parent}/README.md)' if parent else 'root'
            lines.append(
                f'| [{row["node_id"]}](nodes/{row["node_id"]}/README.md) | {row["lineage_id"]} | '
                f'{parent_link} | {row["status"]} | {row["seeds"]} | {", ".join(row["missing_optional"]) or "—"} |'
            )
        if run.get('branch_publications'):
            lines += [
                '',
                '## Complete experiment branches',
                '',
                'Each link opens the complete archive at the branch root. Several tickets may evaluate the same Algorithm Node. '
                'Replication and baseline entries are additional evaluations, not additional algorithm improvements.',
                '',
                '| Ticket branch | Algorithm Node | Experiment kind | Publication commit | Historical record limitations |',
                '| --- | --- | --- | --- | --- |',
            ]
            for entry in run['branch_publications']:
                sha = entry.get('publication_commit')
                commit_link = f'[{sha[:12]}]({repository_url}/commit/{sha})' if sha else 'pending'
                lines.append(
                    f'| [{entry["ticket_id"]}]({repository_url}/tree/{entry["branch"]}) | '
                    f'[{entry["node_id"]}](nodes/{entry["node_id"]}/README.md) | {entry["kind"]} | {commit_link} | '
                    + ('See branch README' if entry['limitations'] else 'none identified')
                    + ' |'
                )
        lines += ['', '## Not published', '']
        lines += [
            f'- `{x.get("node_id") or x.get("ticket_id")}`: {x["reason"]}.' for x in run['unpublished']
        ] or ['None.']
        (root / 'README.md').write_text('\n'.join(lines) + '\n')
    (export / 'README.md').write_text('\n'.join(overview) + '\n')
    write_json(export / 'index.json', report)
