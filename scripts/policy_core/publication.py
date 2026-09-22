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

from . import ProtocolError, canonical_hash, read_json, write_json
from .catalog import comparison
from .evidence import compute_code_hash

FORMAT_VERSION = 1
COMPRESS_AT = 1024 * 1024
PART_BYTES = 40 * 1024 * 1024
EXCLUDED_DIRS = {'.git', '.venv', 'venv', '__pycache__', 'wheelhouse', '.wheelhouse',
                 '.cache', 'cache', 'downloads', '.candidate-cache', 'staging', 'tmp'}
REQUIRED = ('optimize.py', 'requirements.lock', 'assembled.json', 'result.json', 'source.ref', 'source.sha')
GENERATED = {'README.md', 'FILES.md', 'publication.json', 'source-map.json', 'comparison.json', 'parent.diff', 'evidence'}


def run_settings(run):
    return read_json(run / 'policy/settings.json') or read_json(run / 'policy/snapshot.json', {}).get('settings', {})


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def fingerprint(path: Path) -> dict[str, int]:
    info = path.stat()
    return {'size': info.st_size, 'mtime_ns': info.st_mtime_ns,
            'ctime_ns': info.st_ctime_ns, 'inode': info.st_ino}


def archive_files(node: Path) -> tuple[list[Path], list[str]]:
    files, excluded = [], []
    for base, dirs, names in os.walk(node, followlinks=False):
        directory = Path(base)
        for name in list(dirs):
            path = directory / name
            if name in EXCLUDED_DIRS:
                dirs.remove(name); excluded.append(str(path.relative_to(node)) + '/')
            elif path.is_symlink():
                raise ProtocolError(f'archive directory is a symlink: {path}')
        for name in names:
            path = directory / name
            if name.endswith(('.pyc', '.pyo')) or name == '.DS_Store':
                excluded.append(str(path.relative_to(node))); continue
            if path.is_symlink() or not path.is_file():
                raise ProtocolError(f'archive entry is not an ordinary file: {path}')
            files.append(path)
    return sorted(files), sorted(excluded)


def inventory(repo: Path, run_tags: list[str] | None = None) -> dict[str, Any]:
    runs = {}
    tags = run_tags or sorted(p.name for p in (repo / 'runs').iterdir()
                              if p.is_dir() and (p / 'policy/snapshot.json').is_file())
    for tag in tags:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', tag):
            raise ProtocolError('invalid run tag')
        run = repo / 'runs' / tag
        if not (run / 'policy/snapshot.json').is_file():
            raise ProtocolError(f'run has no campaign snapshot: {tag}')
        snapshot = read_json(run / 'policy/snapshot.json', {})
        rows, skipped = [], []
        active = [t for t in snapshot.get('tickets', {}).values()
                  if t.get('status') not in {'completed', 'failed', 'cancelled'}]
        for node in sorted((run / 'nodes').glob('n-*')):
            if not node.is_dir() or node.is_symlink():
                continue
            metadata = read_json(run / 'policy/nodes' / (node.name + '.json'))
            missing = [name for name in REQUIRED if not (node / name).is_file()]
            busy = [t['ticket_id'] for t in active if t.get('node_id') == node.name or
                    (t.get('kind') in {'replication', 'baseline'} and t.get('parent_node_id') == node.name)]
            if missing or metadata is None or busy:
                skipped.append({'node_id': node.name, 'reason': 'archive not finalized or currently changing',
                                'missing': missing, 'ledger_missing': metadata is None, 'active_tickets': busy})
                continue
            result = read_json(node / 'result.json')
            assembled = read_json(node / 'assembled.json')
            actual_hash = compute_code_hash((node / 'optimize.py').read_bytes(), (node / 'requirements.lock').read_bytes())
            if actual_hash != result.get('code_hash') or actual_hash != metadata.get('code_hash') or assembled.get('node_id') != node.name:
                skipped.append({'node_id': node.name, 'reason': 'archive source/lock identity disagrees with result or ledger'})
                continue
            files, excluded = archive_files(node)
            rows.append({'run_tag': tag, 'node_id': node.name, 'parent_id': metadata.get('parent_id'),
                'lineage_id': metadata.get('lineage_id'), 'status': metadata.get('execution_status'),
                'mechanism_result': metadata.get('mechanism_result'),
                'seeds': sorted(int(p.name[5:]) for p in node.glob('seed-*') if p.is_dir() and p.name[5:].isdigit()),
                'file_count': len(files), 'bytes': sum(p.stat().st_size for p in files), 'excluded': excluded,
                'missing_optional': [name for name in ('analysis.json', 'molecular.json', 'smoke') if not (node / name).exists()]})
        archived = {r['node_id'] for r in rows} | {r['node_id'] for r in skipped}
        for path in sorted((run / 'policy/nodes').glob('n-*.json')):
            if path.stem not in archived:
                skipped.append({'node_id': path.stem, 'reason': 'ledger node has no archived node directory'})
        for ticket in active:
            skipped.append({'ticket_id': ticket['ticket_id'], 'node_id': ticket.get('node_id'),
                            'reason': 'nonterminal ticket; no completed new archive to publish', 'status': ticket['status']})
        runs[tag] = {'nodes': rows, 'unpublished': skipped,
                     'campaign': {k: snapshot.get(k) for k in ('sequence', 'round', 'stage', 'campaign_status')}}
    return {'format_version': FORMAT_VERSION, 'runs': runs}


def source_model(source: str) -> dict[str, Any]:
    """Static, inspectable symbols and calls; never execute candidate code."""
    tree = ast.parse(source)
    symbols, classes = {}, {}
    for item in tree.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols[item.name] = item
        elif isinstance(item, ast.ClassDef):
            classes[item.name] = item
            for child in item.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols[f'{item.name}.{child.name}'] = child
    edges = set(); records = {}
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
            target = ast.unparse(child.func); calls.add(target)
            if isinstance(child.func, ast.Attribute):
                bound = bindings.get(ast.unparse(child.func.value))
                if bound:
                    target = f'{bound}.{child.func.attr}'
            if target in classes:
                target += '.__init__'
            if target in symbols and target != name:
                edges.add((name, target))
        records[name] = {'line': item.lineno, 'end_line': item.end_lineno, 'calls': sorted(calls),
                         'docstring': ast.get_docstring(item), 'ast_hash': canonical_hash(ast.dump(item, include_attributes=False))}
    return {'module_docstring': ast.get_docstring(tree), 'symbols': records,
            'classes': {k: {'line': v.lineno, 'bases': [ast.unparse(b) for b in v.bases]} for k, v in classes.items()},
            'edges': sorted(edges)}


def changed_symbols(model, parent_model):
    previous = (parent_model or {}).get('symbols', {})
    return {'added': sorted(set(model['symbols']) - set(previous)),
            'modified': sorted(n for n in set(model['symbols']) & set(previous)
                               if model['symbols'][n]['ast_hash'] != previous[n]['ast_hash']),
            'removed': sorted(set(previous) - set(model['symbols']))}


def mermaid(model, changes):
    symbols = model['symbols']; edges = model['edges']
    lifecycle = {'main', 'run', 'prepare', 'suggest', 'observe', 'ingest', 'update', 'update_current_batch',
                 'propose', 'tell', 'ask', 'select', 'step', 'sample_sequences', 'fit', 'posterior'}
    selected = [n for n in symbols if n.rsplit('.', 1)[-1] in lifecycle]
    priority = lambda n: (bool(re.search(r'diagnostic|receipt|hash|log|audit', n)), len(n))
    selected = list(dict.fromkeys(selected + sorted(changes['added'] + changes['modified'], key=priority)))[:18]
    if not selected:
        selected = list(symbols)[:12]
    used_edges = [(a, b) for a, b in edges if a in selected and b in selected]
    # Compress call paths through helpers, explicitly marking indirect edges.
    graph = {}
    for a, b in edges:
        graph.setdefault(a, set()).add(b)
    indirect = set()
    for start in selected:
        pending = list(graph.get(start, set())); visited = set()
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
        lines.append(f'  {ids[a]} -. "经辅助函数" .-> {ids[b]}')
    lines.append('```')
    return '\n'.join(lines), selected


def _text(value):
    return str(value).replace('|', '\\|').replace('\n', ' ')


def _number(value):
    return f'{value:.6f}' if isinstance(value, (int, float)) else '未提供'


def report_text(value):
    # Chemical SMILES such as [NH+](C) are text, not Markdown hyperlinks.
    return str(value).replace('[', r'\[').replace(']', r'\]')


def describe_node(repo, row, destination, manifest):
    run = repo / 'runs' / row['run_tag']; nid = row['node_id']; node = run / 'nodes' / nid
    metadata = read_json(run / 'policy/nodes' / (nid + '.json'))
    result = read_json(node / 'result.json'); intent = result.get('research_intent') or metadata.get('research_intent', {})
    source = (node / 'optimize.py').read_text(); model = source_model(source)
    parent_id = metadata.get('parent_id'); parent_path = run / 'nodes' / str(parent_id) / 'optimize.py'
    parent_source = parent_path.read_text() if parent_path.is_file() else None
    changes = changed_symbols(model, source_model(parent_source) if parent_source is not None else None)
    diagram, displayed = mermaid(model, changes)
    write_json(destination / 'source-map.json', {**model, 'changes_from_parent': changes,
               'source_sha256': hashlib.sha256(source.encode()).hexdigest(), 'parent_id': parent_id})
    if parent_source is not None:
        patch = ''.join(difflib.unified_diff(parent_source.splitlines(True), source.splitlines(True),
                        fromfile=f'{parent_id}/optimize.py', tofile=f'{nid}/optimize.py'))
        (destination / 'parent.diff').write_text(patch)
    analysis = read_json(node / 'analysis.json') or result.get('analysis') or {}
    finding = analysis.get('finding_summary') or {}
    if isinstance(finding, str):
        finding = {'results': finding}
    replicas = {str(seed): read_json(run / 'policy/replicas' / nid / f'seed-{seed}.json', {}) for seed in row['seeds']}
    settings = run_settings(run)
    parent_replicas = {str(seed): read_json(run / 'policy/replicas' / str(parent_id) / f'seed-{seed}.json', {})
                       for seed in settings.get('search_seeds', row['seeds'])}
    compared = comparison(metadata, replicas, parent_replicas, settings.get('search_seeds', row['seeds']),
                          intent.get('expected_score_effect', {}).get('minimum_mean_effect'))
    write_json(destination / 'comparison.json', compared)
    title = finding.get('headline') or intent.get('mechanism') or nid
    lines = [f'# {nid}', '', report_text(title), '',
        f'Run: [{row["run_tag"]}](../../README.md) · Lineage: `{row["lineage_id"]}` · '
        f'归档执行状态: `{row["status"]}` · 实际 seed: `{row["seeds"]}`', '',
        f'代码 Parent: [{parent_id}](../{parent_id}/README.md)' if parent_id else '代码 Parent: 无（root 实现）。', '',
        '## 最终源码中的方法', '',
        '本页静态解析归档的 [optimize.py](optimize.py)，不执行候选代码。'
        '源码自述、实现结构与实验结论分别展示；静态调用关系不代表某条分支在实验中一定执行。', '']
    if model['module_docstring']:
        lines += ['源码的模块说明（保留作者原文，具体变体以下方函数与差异为准）：', '',
                  '> ' + model['module_docstring'].replace('\n', '\n> '), '']
    classes = model['classes']
    if classes:
        lines += ['最终实现的主要组件：' + '、'.join(f'[`{c}`](optimize.py#L{v["line"]})' for c,v in classes.items()) + '。', '']
    lines += ['下表取自最终函数体中的调用表达式，可直接定位实际的生成、建模、选择和更新步骤。', '',
              '| 实现步骤 | 最终源码调用的操作（节选） |', '| --- | --- |']
    ignored = {'len', 'range', 'float', 'int', 'str', 'print', 'list', 'dict', 'set', 'sum', 'min', 'max'}
    for name in displayed:
        record = model['symbols'][name]
        calls = [c for c in record['calls'] if c not in ignored and not re.search(r'log|hash|diagnostic|receipt',c)]
        lines.append(f'| [`{name}`](optimize.py#L{record["line"]}) | ' + ', '.join(f'`{_text(c)}`' for c in calls[:10]) + ' |')
    lines += ['', '## 源码架构', '', diagram, '',
              '实线为源码中可解析的直接调用，虚线为经辅助函数到达的调用。'
              '完整符号、行号和调用边见 [source-map.json](source-map.json)；外部库行为不从该图推断。', '',
              '## 相对 Parent 的实际改动', '']
    if parent_source is None:
        lines += ['Root 没有 Parent 差异。' if not parent_id else 'Parent 源码未归档，无法生成可靠代码差异。', '']
    else:
        lines += ['按函数 AST 比较最终源码，排除仅注释或格式变化。完整逐行差异见 [parent.diff](parent.diff)。', '']
        for kind, label in [('added','新增'),('modified','修改'),('removed','移除')]:
            lines.append(f'- {label}：' + (', '.join(f'`{n}`' for n in changes[kind]) or '无') + '。')
        candidates = sorted(changes['added'] + changes['modified'],
            key=lambda n: (bool(re.search(r'diagnostic|receipt|audit|hash|log',n)),
                           model['symbols'][n]['end_line'] - model['symbols'][n]['line']))
        lines += ['', '最终实现中的改动片段（仅源码事实；不据此认定效果）：', '']
        source_lines = source.splitlines()
        for name in candidates[:3]:
            rec = model['symbols'][name]; start = rec['line']-1; end = min(rec['end_line'], start+22)
            lines += [f'[`{name}`](optimize.py#L{rec["line"]})：', '', '```python',
                      '\n'.join(source_lines[start:end]), '```', '']
    lines += ['## 登记预期（不是已验证结论）', '', report_text(intent.get('mechanism','未提供登记机制。')), '',
              '**预期分数效果：** ' + json.dumps(intent.get('expected_score_effect', {}),ensure_ascii=False), '',
              '**预先登记的反例条件：** ' + report_text(intent.get('falsifier','未提供。')), '',
              '## 实际评估', '', '| Seed | 执行状态 | 最终宏平均 | 评估结果 | 轨迹与日志 |', '| --- | --- | ---: | --- | --- |']
    for seed in row['seeds']:
        replica = replicas[str(seed)]
        summary = read_json(node/f'seed-{seed}/summary.json', {})
        lines.append(f'| {seed} | {_text(replica.get("execution_status",summary.get("status","未提供")))} | '
                     f'{_number(replica.get("macro_score",summary.get("val_score")))} | '
                     f'[summary](seed-{seed}/summary.json) | [seed-{seed}](seed-{seed}/) |')
    lines += ['', f'完整 Child 面板：`{compared["child_complete"]}`；完整 Parent 配对：`{compared["paired_complete"]}`；'
              f'有效匹配 seed：`{compared["matched_seeds"]}`；配对均值差：`{_number(compared["paired_mean_delta"])}`。', '',
              '数值由原始 replica 记录计算，条件不匹配的 seed 不进入配对。'
              '结果详见 [comparison.json](comparison.json)。不完整面板不被写成完整贡献证明。', '',
              '## 实验结论与限制', '',
              f'原始 Analyze verdict：`{analysis.get("mechanism_result","未提供")}`；'
              f'falsifier 状态：`{analysis.get("falsifier_status","未提供")}`。'
              '两者保留原值；触发的具体层次应结合登记条件和测量理解。', '']
    for label,key in [('观察到的结果','results'),('解释与未决问题','insights')]:
        if finding.get(key):
            lines += [f'**{label}（原分析报告）：**', '', report_text(finding[key]), '']
    if not finding:
        lines += ['原归档没有可用的 finding_summary；本页不补造机制结论。', '']
        for measurement in analysis.get('observable_measurements', []):
            lines += [f'**原报告的测量：{measurement.get("name", "未命名")}**', '',
                      report_text(measurement.get('value', '未提供观察值。')), '',
                      '**该测量的 Parent 对照：** ' + report_text(measurement.get('parent_value', '未提供。')), '']
    if analysis.get('applicability_conditions'):
        lines += ['**原报告限定的适用条件：**', '']
        lines += ['- ' + report_text(c) for c in analysis['applicability_conditions']]
        lines.append('')
    lines += ['这些段落引用归档报告，不把源码存在、局部激活、分数变化或组合成功互相等同。'
              '最新 ledger 摘要另存 [evidence/node.json](evidence/node.json)，可能包含后续 replication 分析。', '',
              '## 文件与溯源', '',
              '- [optimize.py](optimize.py) · [requirements.lock](requirements.lock)',
              '- [assembled.json](assembled.json) · [result.json](result.json)',
              '- [source.ref](source.ref) · [source.sha](source.sha)',
              '- [完整文件及原始 SHA-256 清单](publication.json) · [文件浏览索引](FILES.md)',
              '- [最终源码符号索引](source-map.json) · [比较数据](comparison.json)', '']
    for name in ('analysis.json','molecular.json','smoke'):
        lines.append(f'- [{name}]({name}{"/" if name=="smoke" else ""})' if (node/name).exists()
                     else f'- `{name}`：服务器原归档未提供，未伪造或从其他节点补齐。')
    lines += ['', '`source.ref` / `source.sha` 是实验当时的原始 Git 溯源值，'
              '旧 `node/...` 远端分支清理后可能不再可解析。源码本体和内容哈希由本目录保存；'
              '后续 Child 从框架分支建立 worktree 并继承归档源码，不依赖旧实验分支。', '',
              '大日志以 `.gz`（必要时分卷）无损保存。所有原文件名、大小与内容哈希均在 `publication.json`；'
              '解压不会丢弃任何日志行。还原命令：', '', '```bash',
              f'python3 restore_archives.py runs/{row["run_tag"]}/nodes/{nid} --output /tmp/{row["run_tag"]}-{nid}', '```', '']
    (destination/'README.md').write_text('\n'.join(lines))


def copy_artifact(source: Path, root: Path, relative: str, *, compress_at=COMPRESS_AT, part_bytes=PART_BYTES):
    before = fingerprint(source); hasher = hashlib.sha256()
    compressed = before['size'] >= compress_at and source.suffix in {'.log','.jsonl','.txt'}
    stored_name = relative + '.gz' if compressed else relative
    target = root / stored_name; target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() or list(target.parent.glob(target.name + '.part-*')):
        raise ProtocolError(f'published filename collision: {stored_name}')
    with source.open('rb') as src, target.open('wb') as dst:
        writer = gzip.GzipFile(filename='',mode='wb',compresslevel=6,fileobj=dst,mtime=0) if compressed else dst
        try:
            for block in iter(lambda: src.read(1024*1024),b''):
                hasher.update(block); writer.write(block)
        finally:
            if compressed: writer.close()
    if fingerprint(source) != before:
        raise ProtocolError(f'archive changed during export: {source}')
    stored = []
    if target.stat().st_size > part_bytes:
        if not compressed:
            raise ProtocolError(f'large noncompressible artifact requires explicit storage support: {source}')
        with target.open('rb') as stream:
            for number, block in enumerate(iter(lambda: stream.read(part_bytes), b''),1):
                part = root / (stored_name + f'.part-{number:04d}'); part.write_bytes(block)
                stored.append({'path':str(part.relative_to(root)),'size':len(block),'sha256':hashlib.sha256(block).hexdigest()})
        target.unlink()
    else:
        stored.append({'path':stored_name,'size':target.stat().st_size,'sha256':digest(target)})
    return {'path':relative,'size':before['size'],'sha256':hasher.hexdigest(),
            'encoding':'gzip' if compressed else 'identity','stored':stored}, before


def build_node(repo: Path, row: dict, export: Path, cache: Path, *, refresh_docs=False) -> dict[str, Any]:
    run = repo/'runs'/row['run_tag']; source = run/'nodes'/row['node_id']
    files, excluded = archive_files(source)
    extra = [run/'policy/nodes'/(row['node_id']+'.json')]
    extra += sorted((run/'policy/replicas'/row['node_id']).glob('seed-*.json'))
    # Comparison and source diff depend on the Parent; its hashes invalidate
    # generated documentation even when this node itself did not change.
    parent = row.get('parent_id')
    dependencies = extra + ([run/'nodes'/parent/'optimize.py'] if parent else [])
    if parent:
        dependencies += sorted((run/'policy/replicas'/parent).glob('seed-*.json'))
    settings_file = run/'policy/settings.json'
    dependencies += [settings_file if settings_file.exists() else run/'policy/snapshot.json']
    stamps = {str(p.relative_to(repo)):fingerprint(p) for p in files+dependencies if p.is_file()}
    generator = digest(Path(__file__))
    state_file = cache/'nodes'/row['run_tag']/(row['node_id']+'.json')
    previous = read_json(state_file,{})
    destination = export/'runs'/row['run_tag']/'nodes'/row['node_id']
    if (previous.get('sources') == stamps and
            (destination/'publication.json').is_file() and (destination/'README.md').is_file()):
        manifest=read_json(destination/'publication.json')
        if all((destination/s['path']).is_file() and (destination/s['path']).stat().st_size==s['size']
               for f in manifest['files'] for s in f['stored']):
            if refresh_docs or previous.get('generator') != generator:
                describe_node(repo,row,destination,manifest)
                write_json(state_file,{'sources':stamps,'generator':generator})
                return {**row,'unchanged':False,'stored_bytes':manifest['stored_bytes'],'changed_bytes':0}
            return {**row,'unchanged':True,'stored_bytes':manifest['stored_bytes']}
    cache.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='node-',dir=cache) as tmp:
        target = Path(tmp); entries=[]
        for path in files:
            relative = str(path.relative_to(source))
            # Publication documentation never replaces an original artifact.
            reserved = Path(relative).parts[0] in GENERATED or relative.startswith('original-artifacts/')
            stored_relative = 'original-artifacts/' + relative if reserved else relative
            item,_ = copy_artifact(path,target,stored_relative)
            item['path'] = relative
            entries.append(item)
        for path in extra:
            if path.is_file():
                relative='evidence/node.json' if path==extra[0] else 'evidence/replicas/'+path.name
                copy_artifact(path,target,relative)
        manifest={'format_version':FORMAT_VERSION,'run_tag':row['run_tag'],'node_id':row['node_id'],
            'parent_id':parent,'source_directory':f'runs/{row["run_tag"]}/nodes/{row["node_id"]}',
            'files':entries,'excluded':excluded,'missing_optional':row['missing_optional'],
            'source_bytes':sum(e['size'] for e in entries),'stored_bytes':sum(s['size'] for e in entries for s in e['stored']),
            'source_ref':(source/'source.ref').read_text().strip(),'source_sha':(source/'source.sha').read_text().strip(),
            'note':'Original archive bytes; gzip is lossless and reversible. README, source-map, comparison and evidence/ are additive publication material.'}
        describe_node(repo,row,target,manifest)
        write_json(target/'publication.json',manifest)
        listing=['# Archived files','', '| Original path | Original bytes | Published file(s) |','| --- | ---: | --- |']
        for entry in entries:
            links=' · '.join(f'[{Path(s["path"]).name}]({s["path"]})' for s in entry['stored'])
            listing.append(f'| `{entry["path"]}` | {entry["size"]:,} | {links} |')
        (target/'FILES.md').write_text('\n'.join(listing)+'\n')
        for relative,before in stamps.items():
            if fingerprint(repo/relative)!=before:
                raise ProtocolError('archive or comparison changed during export: '+relative)
        destination.parent.mkdir(parents=True,exist_ok=True)
        if destination.exists():
            backup=cache/('previous-'+row['run_tag']+'-'+row['node_id'])
            if backup.exists():shutil.rmtree(backup)
            os.replace(destination,backup)
        os.replace(target,destination)
        write_json(state_file,{'sources':stamps,'generator':generator})
    return {**row,'unchanged':False,'stored_bytes':manifest['stored_bytes']}


def write_indexes(export: Path, report: dict, repository_url: str):
    overview=['# SPIRAL archived experiments','',
        f'Research framework: [{repository_url}/tree/agent/root]({repository_url}/tree/agent/root).', '',
        'This branch contains actual server node archives. It does not contain execution environments, '
        'download caches, wheelhouses or staging directories. Failed and incomplete evaluations remain visible '
        'when their node was finalized; absent reports are marked as absent.', '',
        'Large logs are losslessly gzip-compressed and, when necessary, split. '
        'Each node supplies original paths, sizes and SHA-256 hashes in `publication.json`. '
        '[restore_archives.py](restore_archives.py) reconstructs and verifies the original archive files.', '',
        '| Run | Archived nodes | Unpublished entries |','| --- | ---: | ---: |']
    for tag, run in sorted(report['runs'].items()):
        root=export/'runs'/tag;root.mkdir(parents=True,exist_ok=True)
        nodes=run['nodes'];write_json(root/'index.json',run)
        overview.append(f'| [{tag}](runs/{tag}/README.md) | {len(nodes)} | {len(run["unpublished"])} |')
        lines=[f'# {tag}', '', '[All runs](../../README.md) · [Machine-readable index](index.json)', '',
               f'{len(nodes)} archived nodes. Campaign snapshot: `{run["campaign"]}`.', '',
               '| Node | Lineage | Parent | Execution | Seeds | Missing optional artifacts |',
               '| --- | --- | --- | --- | --- | --- |']
        for row in sorted(nodes,key=lambda x:(x.get('lineage_id') or '',x['node_id'])):
            parent=row.get('parent_id');parent_link=f'[{parent}](nodes/{parent}/README.md)' if parent else 'root'
            lines.append(f'| [{row["node_id"]}](nodes/{row["node_id"]}/README.md) | {row["lineage_id"]} | '
                         f'{parent_link} | {row["status"]} | {row["seeds"]} | {", ".join(row["missing_optional"]) or "—"} |')
        lines+=['','## Not published','']
        lines += [f'- `{x.get("node_id") or x.get("ticket_id")}`: {x["reason"]}.' for x in run['unpublished']] or ['None.']
        (root/'README.md').write_text('\n'.join(lines)+'\n')
    (export/'README.md').write_text('\n'.join(overview)+'\n')
    write_json(export/'index.json',report)
