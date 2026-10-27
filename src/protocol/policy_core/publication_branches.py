"""Verified ticket identities and complete, flat experiment-branch exports.

The server ledger and archives establish identity. Git refs are publication
destinations, never the source of an experiment result or a Child's code.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
import os
import shutil
import tempfile
from urllib.parse import quote

from . import ProtocolError, file_sha256, read_json, write_json
from . import publication
from .evidence import compute_code_hash
from src.evaluator import candidate_bundle


def _git(repo, *args, data=None, check=True):
    result = subprocess.run(
        ['git', '-C', str(repo), *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if check and result.returncode:
        raise ProtocolError(f'git {args[0]}: {result.stderr.decode(errors="replace").strip()}')
    return result.stdout.decode().strip() if check else result


def branch_name(run_tag, ticket_id):
    for value in (run_tag, ticket_id):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', value) or '..' in value or value.endswith('.'):
            raise ProtocolError('unsafe publication identity: ' + value)
    return f'node/{run_tag}/{ticket_id}'


def branch_url(repository_url, branch):
    return repository_url.rstrip('/') + '/tree/' + quote(branch, safe='/')


def _source_ticket(ref, tag, nid):
    for prefix in (f'node/{tag}/', f'refs/heads/node/{tag}/', f'refs/archive/{tag}/{nid}/'):
        if ref.startswith(prefix):
            tid = ref[len(prefix) :]
            branch_name(tag, tid)
            return tid
    raise ProtocolError('source.ref does not identify a ticket in this run: ' + ref)


def inventory(repo, archive_inventory):
    """Deduplicate recorded events, retaining every ticket and its evidence.

    A source.ref can name the original implementation while result.json names a
    subsequent replication. Those are two records, not an identity conflict.
    A ticket recorded against two different nodes *is* a conflict.
    """
    output = {'format_version': 1, 'runs': {}}
    for tag, run_info in archive_inventory['runs'].items():
        run = repo / 'runs' / tag
        rows = {r['node_id']: r for r in run_info['nodes']}
        tickets, evidence = {}, defaultdict(list)
        identities, records = defaultdict(set), defaultdict(list)
        source_tickets, source_provenance, gaps = {}, {}, {}
        unresolved = list(run_info['unpublished'])
        for path in sorted((run / 'policy/plans').glob('*.json')):
            for ticket in read_json(path, {}).get('tickets', []):
                tid = ticket['ticket_id']
                tickets[tid] = ticket
                evidence[tid].append(
                    {
                        'path': str(path.relative_to(repo)),
                        'sha256': file_sha256(path),
                        'record': 'tickets/' + tid,
                    }
                )
        snapshot = read_json(run / 'policy/snapshot.json', {})
        for tid, ticket in snapshot.get('tickets', {}).items():
            tickets[tid] = {**tickets.get(tid, {}), **ticket}
        events_path = run / 'policy/events.jsonl'
        if events_path.is_file():
            for line_number, line in enumerate(events_path.read_text().splitlines(), 1):
                event = json.loads(line)
                if event.get('event') != 'ticket_recorded':
                    continue
                detail = event['detail']
                tid = detail['ticket_id']
                nid = detail['node_id']
                identities[tid].add(nid)
                records[tid].append(event)
                evidence[tid].append(
                    {
                        'path': str(events_path.relative_to(repo)),
                        'line': line_number,
                        'record_sha256': hashlib.sha256(line.encode()).hexdigest(),
                    }
                )
        for nid in rows:
            node = run / 'nodes' / nid
            result = read_json(node / 'result.json')
            ref = (node / 'source.ref').read_text().strip()
            sha = (node / 'source.sha').read_text().strip()
            try:
                source_tid = _source_ticket(ref, tag, nid)
                identities[source_tid].add(nid)
                source_tickets[nid] = source_tid
                evidence[source_tid].append(
                    {
                        'path': str((node / 'source.ref').relative_to(repo)),
                        'sha256': file_sha256(node / 'source.ref'),
                    }
                )
                # Verify the historical Git object when available, without
                # requiring the mutable remote branch still to point at it.
                if not re.fullmatch(r'[0-9a-f]{40,64}', sha):
                    raise ProtocolError('invalid historical source SHA')
                obj = _git(repo, 'show', sha + ':optimize.py', check=False)
                source_check = 'historical Git object unavailable; archive/result/ledger hash verified'
                if obj.returncode == 0:
                    if (
                        compute_code_hash(
                            obj.stdout,
                            (node / 'requirements.lock').read_bytes(),
                            candidate_bundle.extension_identity(node / 'optimize.py'),
                        )
                        != result['code_hash']
                    ):
                        raise ProtocolError('historical Git source disagrees with evaluated archive hash')
                    for item in candidate_bundle.manifest(node / 'optimize.py')['files']:
                        historical = _git(repo, 'show', sha + ':' + item['path'], check=False)
                        if (
                            historical.returncode
                            or hashlib.sha256(historical.stdout).hexdigest() != item['sha256']
                        ):
                            raise ProtocolError(
                                'historical Git bundle disagrees with archive: ' + item['path']
                            )
                    source_check = 'historical Git source and evaluated archive hash verified'
                source_provenance[nid] = {
                    'source_ref': ref,
                    'source_sha': sha,
                    'source_sha256': file_sha256(node / 'optimize.py'),
                    'code_hash': result['code_hash'],
                    'verification': source_check,
                }
            except ProtocolError as exc:
                gaps[nid] = str(exc)
            for result_path in [node / 'result.json', *sorted((node / 'attempts').glob('*/result.json'))]:
                saved = read_json(result_path)
                tid = saved.get('ticket_id')
                if not tid:
                    continue
                if saved.get('code_hash') != result['code_hash']:
                    gaps[nid] = 'archived attempt has a different code hash: ' + str(
                        result_path.relative_to(repo)
                    )
                    continue
                assembled = read_json(result_path.parent / 'assembled.json', {})
                if assembled.get('node_id', nid) != nid or assembled.get('ticket_id', tid) != tid:
                    gaps[nid] = 'archived attempt assembled identity disagrees with its result'
                    continue
                identities[tid].add(nid)
                evidence[tid].append(
                    {'path': str(result_path.relative_to(repo)), 'sha256': file_sha256(result_path)}
                )
                archived = {
                    'ticket_id': tid,
                    'parent_node_id': saved.get('parent_node_id'),
                    'seeds': saved.get('seeds', []),
                    'kind': 'draft' if saved.get('role') == 'root' else saved.get('role'),
                    'stage': saved.get('stage'),
                    'profile_epoch': saved.get('profile_epoch'),
                }
                tickets[tid] = {
                    **{k: v for k, v in archived.items() if v is not None},
                    **tickets.get(tid, {}),
                }
        entries = []
        for tid, nids in sorted(identities.items()):
            if len(nids) != 1:
                unresolved.append(
                    {
                        'ticket_id': tid,
                        'node_ids': sorted(nids),
                        'reason': 'conflicting recorded node identities',
                    }
                )
                continue
            nid = next(iter(nids))
            if nid not in rows or nid in gaps:
                unresolved.append(
                    {
                        'ticket_id': tid,
                        'node_id': nid,
                        'reason': gaps.get(
                            nid, 'recorded ticket has no finalized, exportable server archive'
                        ),
                    }
                )
                continue
            ticket = tickets.get(tid, {})
            if ticket.get('status') in {'running', 'reserved', 'cancelled'}:
                unresolved.append({'ticket_id': tid, 'node_id': nid, 'reason': 'ticket is not finalized'})
                continue
            if ticket.get('node_id') and ticket['node_id'] != nid:
                unresolved.append(
                    {
                        'ticket_id': tid,
                        'node_id': nid,
                        'reason': 'ticket snapshot contradicts recorded identity',
                    }
                )
                continue
            kind = ticket.get('kind')
            if not kind:
                match = re.fullmatch(
                    r'r\d+-\d+-(draft|improve|ablation|recovery|replication|baseline)-.+', tid
                )
                kind = match[1] if match else 'unknown'
            node = run / 'nodes' / nid
            own_results = [
                p
                for p in [node / 'result.json', *sorted((node / 'attempts').glob('*/result.json'))]
                if read_json(p, {}).get('ticket_id') == tid
            ]
            own_path = str(own_results[-1].relative_to(node)) if own_results else None
            limitations = []
            if not own_path:
                limitations.append(
                    'No separate result.json survives for this ticket. The branch includes the current node archive and recorded ticket history; cumulative results must not be attributed exclusively to this ticket.'
                )
            if not ticket.get('seeds'):
                limitations.append(
                    'The ticket-specific seed panel is not recoverable from the available ticket records.'
                )
            entries.append(
                {
                    'run_tag': tag,
                    'ticket_id': tid,
                    'node_id': nid,
                    'branch': branch_name(tag, tid),
                    'kind': kind,
                    'code_parent_id': rows[nid].get('parent_id'),
                    'ticket_parent_id': ticket.get('parent_node_id'),
                    'requested_seeds': ticket.get('seeds'),
                    'source_ticket_id': source_tickets[nid],
                    'source_provenance': source_provenance[nid],
                    'ticket_result_path': own_path,
                    'limitations': limitations,
                    'ticket': ticket,
                    'recorded_events': records[tid],
                    'identity_evidence': evidence[tid],
                }
            )
        covered = {r['node_id'] for r in entries}
        for nid in sorted(set(rows) - covered):
            unresolved.append({'node_id': nid, 'reason': gaps.get(nid, 'no unambiguous ticket mapping')})
        output['runs'][tag] = {
            'entries': entries,
            'unresolved': unresolved,
            'archive_nodes': len(rows),
            'mapped_nodes': len(covered),
            'branches': len(entries),
        }
    return output


def canonical_branches(mapping):
    result = {}
    for tag, run in mapping['runs'].items():
        for entry in run['entries']:
            if entry['ticket_id'] == entry['source_ticket_id']:
                result[(tag, entry['node_id'])] = entry['branch']
    return result


def build_ticket_histories(repo, export, work, mapping, selected_nodes=None):
    """Preserve surviving ticket reports even when a root report was replaced.

    These are additive policy-response artifacts, kept separate from the raw
    node archive and its result.json. Only exact, already mapped ticket IDs
    select responses; scientific conclusions are not regenerated.
    """
    grouped = defaultdict(list)
    for tag, run in mapping['runs'].items():
        for entry in run['entries']:
            grouped[(tag, entry['node_id'])].append(entry)
    paths = []
    for (tag, nid), entries in sorted(grouped.items()):
        if selected_nodes is not None and (tag, nid) not in selected_nodes:
            continue
        node = export / 'runs' / tag / 'nodes' / nid
        if not (node / 'publication.json').exists():
            continue
        sources = {}
        skipped = []
        for entry in entries:
            tid = entry['ticket_id']
            responses = repo / 'runs' / tag / 'policy/responses'
            candidates = [responses / (tid + '-analyze.json'), responses / (tid + '-molecular.json')]
            if entry['kind'] in {'replication', 'baseline'}:
                for pattern in (tid + '-analyze.audit.*', tid + '-audit.*', tid + '-molecular.audit.*'):
                    candidates.extend(sorted(responses.glob(pattern)))
            for source in sorted(set(candidates)):
                if not source.is_file():
                    continue
                if source.is_symlink():
                    raise ProtocolError('ticket history source is a symlink: ' + str(source))
                if source.name in {tid + '-analyze.json', tid + '-molecular.json'}:
                    report = read_json(source, {})
                    if report.get('node_id') and report['node_id'] != nid:
                        skipped.append(
                            {
                                'ticket_id': tid,
                                'source': str(source.relative_to(repo)),
                                'reason': 'response node_id contradicts recorded ticket identity',
                            }
                        )
                        continue
                sources[str(source.relative_to(repo))] = {
                    'ticket_id': tid,
                    'stamp': publication.fingerprint(source),
                }
        if not sources and not skipped:
            continue
        target = node / 'ticket-history'
        cache = work / 'cache/ticket-history' / tag / (nid + '.json')
        old = read_json(cache, {})
        if (
            old.get('sources') == sources
            and old.get('skipped') == skipped
            and (target / 'index.json').exists()
        ):
            paths.append(str(target.relative_to(export)))
            continue
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='ticket-history-', dir=work) as temporary:
            prepared = Path(temporary) / 'history'
            prepared.mkdir()
            files = []
            for relative, record in sorted(sources.items()):
                source = repo / relative
                tid = record['ticket_id']
                name = source.name.removeprefix(tid + '-')
                file, _ = publication.copy_artifact(source, prepared, tid + '/' + name)
                files.append({**file, 'ticket_id': tid, 'server_path': relative})
            index = {
                'format_version': 1,
                'run_tag': tag,
                'node_id': nid,
                'files': files,
                'skipped': skipped,
                'note': 'Original ticket-specific response artifacts. The raw node result and original provenance are not replaced.',
            }
            write_json(prepared / 'index.json', index)
            lines = [
                '# Ticket-specific reports and supplementary evaluations',
                '',
                'These original policy responses are mapped by exact recorded ticket identity. '
                'They supplement the node archive, whose root report may belong to a different or later ticket. '
                'A surviving Analyze response is not a reconstructed result.json. '
                'Original server paths and SHA-256 hashes are in [index.json](index.json).',
                '',
                '| Ticket | Original artifact | Published file(s) |',
                '| --- | --- | --- |',
            ]
            for file in files:
                links = ' · '.join(f'[{Path(s["path"]).name}]({s["path"]})' for s in file['stored'])
                lines.append(f'| `{file["ticket_id"]}` | `{file["server_path"]}` | {links} |')
            if skipped:
                lines += ['', '## Unresolved report identities', '']
                lines += [f'- `{s["source"]}`: {s["reason"]}.' for s in skipped]
            (prepared / 'README.md').write_text('\n'.join(lines) + '\n')
            for relative, record in sources.items():
                if publication.fingerprint(repo / relative) != record['stamp']:
                    raise ProtocolError('ticket history changed during export: ' + relative)
            if target.exists():
                shutil.rmtree(target)
            os.replace(prepared, target)
            write_json(cache, {'sources': sources, 'skipped': skipped})
        paths.append(str(target.relative_to(export)))
    return paths


def branch_documents(export, entry, mapping, repository_url, restore_source):
    """Small additive overlay on the already verified, compressed node tree."""
    tag = entry['run_tag']
    nid = entry['node_id']
    node = export / 'runs' / tag / 'nodes' / nid
    manifest = read_json(node / 'publication.json')
    if manifest['node_id'] != nid or manifest['run_tag'] != tag:
        raise ProtocolError('export identity does not match publication ticket')
    canonical = canonical_branches(mapping)
    aggregate = branch_url(repository_url, 'experiments') + f'/runs/{quote(tag)}/README.md'
    parent = entry['code_parent_id']
    text = (node / 'README.md').read_text()
    text = text.replace(f'# {nid}\n', f'# {entry["ticket_id"]}\n\nAlgorithm Node: `{nid}`.\n', 1)
    text = text.replace('(../../README.md)', '(' + aggregate + ')')
    if parent:
        parent_branch = canonical.get((tag, parent))
        parent_url = (
            branch_url(repository_url, parent_branch)
            if parent_branch
            else (branch_url(repository_url, 'experiments') + f'/runs/{tag}/nodes/{parent}')
        )
        text = text.replace(f'(../{parent}/README.md)', '(' + parent_url + ')')
    text = text.replace(
        'Historical `node/...` remote refs may no longer resolve after cleanup.',
        'A historical `node/...` name now identifies a results publication; its current head is not the original source commit.',
    )
    text = text.replace('From the experiments checkout, run:', 'From this experiment branch checkout, run:')
    text = text.replace(
        f'python3 restore_archives.py runs/{tag}/nodes/{nid}', 'python3 restore_archives.py .'
    )
    nature = {
        'replication': 'Additional evaluation of the same Algorithm Node; no new algorithm improvement is claimed.',
        'baseline': 'Baseline evaluation of the same Algorithm Node under the recorded evaluation conditions.',
        'recovery': 'Recovery or repair experiment. Success of execution is distinct from a scientific improvement.',
        'draft': 'Initial implementation experiment.',
        'improve': 'Algorithm intervention experiment; benefit is determined by the recorded results.',
        'ablation': 'Removal or intervention experiment; contribution is assessed against the recorded control.',
    }
    scores = []
    for seed_path in sorted((node / 'evidence/replicas').glob('seed-*.json')):
        replica = read_json(seed_path, {})
        if replica.get('execution_status') == 'ok' and isinstance(replica.get('macro_score'), (int, float)):
            scores.append(replica['macro_score'])
    # Older exports use evidence/seed-N.json; archived summaries are always a
    # final fallback, never numbers from a different node.
    if not scores:
        for seed_path in sorted(node.glob('seed-*/summary.json')):
            summary = read_json(seed_path, {})
            if summary.get('status') == 'ok' and isinstance(summary.get('val_score'), (int, float)):
                scores.append(summary['val_score'])
    mean = (
        f'{sum(scores)/len(scores):.6f} ({len(scores)} successful archived seeds)'
        if scores
        else 'unavailable'
    )
    heading = [
        '## Experiment identity and score',
        '',
        f'- Publication branch: `{entry["branch"]}`.',
        f'- Experiment kind: **{entry["kind"]}**. {nature.get(entry["kind"], "Kind not recovered; consult the original records.")}',
        f'- Available node evaluation mean: **{mean}**. Failed or absent seeds are not counted as successful.',
        f'- Ticket seed panel: `{entry["requested_seeds"]}`. The per-seed table below describes the available node archive.',
        f'- Original source ticket: `{entry["source_ticket_id"]}`; evaluated code hash: `{entry["source_provenance"]["code_hash"]}`.',
        '- [Ticket identity, recorded events and mapping evidence](publication-record.json).',
        f'- [Run summary]({aggregate}) · [Full node archive in the aggregate]({branch_url(repository_url, "experiments")}/runs/{tag}/nodes/{nid}).',
        '',
    ]
    if entry['ticket_result_path']:
        heading += [
            f'The archived result for this ticket is [{entry["ticket_result_path"]}]({entry["ticket_result_path"]}).',
            '',
        ]
    history = read_json(node / 'ticket-history/index.json', {})
    if history:
        heading += [
            '[Surviving ticket-specific Analyze/Molecular reports and supplementary evaluations](ticket-history/README.md) '
            'are preserved separately from the root archive reports.',
            '',
        ]
        for file in history.get('files', []):
            if file['ticket_id'] == entry['ticket_id'] and file['path'].endswith(
                ('/analyze.json', '/molecular.json')
            ):
                heading += [
                    '- This ticket: '
                    + ' · '.join(
                        f'[{Path(s["path"]).name}](ticket-history/{s["path"]})' for s in file['stored']
                    )
                    + '.'
                ]
        heading.append('')
        archived_ticket = read_json(node / 'result.json', {}).get('ticket_id')
        if archived_ticket != entry['ticket_id']:
            heading += [
                f'**Report scope:** root `result.json` and its archived analysis belong to `{archived_ticket}`. '
                'Use the ticket-specific response links above for this branch ticket; the root reports and node-wide scores below are not exclusively its results.',
                '',
            ]
    heading += [f'**Record limitation:** {item}' for item in entry['limitations']]
    heading += [
        '',
        'Multiple tickets can refer to this same implementation. All surviving seed files and attempts are included; '
        'the current archive and later ledger analyses do not reconstruct an overwritten earlier report.',
        '',
        'The result publication commit is the branch HEAD (`git rev-parse HEAD`) and is recorded separately in '
        'the aggregate [publication receipts]('
        + branch_url(repository_url, 'experiments')
        + '/branch-publications.json). '
        '`source.sha` continues to identify the original source commit.',
        '',
    ]
    text = text.replace(
        '## Method in the final source', '\n'.join(heading) + '\n## Method in the final source', 1
    )
    manifest = {
        **manifest,
        'publication_branch': entry['branch'],
        'ticket_id': entry['ticket_id'],
        'publication_commit_receipt': 'experiments:branch-publications.json',
        'layout': 'experiment-branch-root',
    }
    return {
        'README.md': text.encode(),
        'publication.json': (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode(),
        'publication-record.json': (json.dumps(entry, indent=2, sort_keys=True) + '\n').encode(),
        'restore_archives.py': restore_source.read_bytes(),
    }


def prepare_branch(export, work, entry, mapping, repository_url, restore_source):
    """Git trees share archive blobs; no checkout, recopy, or recompression."""
    prefix = f'runs/{entry["run_tag"]}/nodes/{entry["node_id"]}'
    archive_tree = _git(export, 'rev-parse', 'HEAD:' + prefix)
    tree_entries = {}
    for line in _git(export, 'ls-tree', archive_tree).splitlines():
        mode_type_oid, path = line.split('\t', 1)
        tree_entries[path] = mode_type_oid
    overlay = branch_documents(export, entry, mapping, repository_url, restore_source)
    for path, content in overlay.items():
        oid = _git(export, 'hash-object', '-w', '--stdin', data=content)
        tree_entries[path] = '100644 blob ' + oid
    tree = _git(
        export,
        'mktree',
        data=''.join(f'{value}\t{path}\n' for path, value in sorted(tree_entries.items())).encode(),
    )
    state_path = work / 'branches' / entry['run_tag'] / (entry['ticket_id'] + '.json')
    previous = read_json(state_path, {})
    if (
        previous.get('tree') == tree
        and (previous.get('transport_base') or previous.get('remote_commit'))
        and not _git(export, 'cat-file', '-e', previous['commit'], check=False).returncode
    ):
        return previous
    # An orphan publication has no common ancestor with the aggregate. Git
    # send-pack can resend its multi-GB blobs despite their presence on the
    # server. Use the uploaded aggregate as the publication transport parent
    # so normal reachability excludes those objects. This Git relationship is
    # separate from the scientific Code Parent stored in the node metadata.
    # The branch's root tree still contains only this experiment's archive.
    transport_base = _git(export, 'rev-parse', 'HEAD')
    commit = _git(
        export,
        'commit-tree',
        tree,
        '-p',
        transport_base,
        data=f'Publish {entry["branch"]}: {entry["node_id"]}\n'.encode(),
    )
    _git(export, 'update-ref', 'refs/heads/' + entry['branch'], commit)
    state = {
        'run_tag': entry['run_tag'],
        'ticket_id': entry['ticket_id'],
        'node_id': entry['node_id'],
        'branch': entry['branch'],
        'kind': entry['kind'],
        'tree': tree,
        'commit': commit,
        'archive_tree': archive_tree,
        'transport_base': transport_base,
        'status': 'prepared',
        'previous_publication': previous.get('remote_commit'),
    }
    # Keep the observed lease across retries and crashes. A failed push is not
    # authorization to reread and overwrite somebody else's intervening edit.
    if 'expected_remote' in previous:
        state['expected_remote'] = previous['expected_remote']
    write_json(state_path, state)
    return state


def validate_branch(export, state):
    commit = state['commit']
    names = set(_git(export, 'ls-tree', '-r', '--name-only', commit).splitlines())
    required = {
        'README.md',
        'publication.json',
        'publication-record.json',
        'FILES.md',
        'restore_archives.py',
        *publication.REQUIRED,
    }
    if not required <= names or any(
        n.startswith(('runs/', 'src/', 'server/', 'gitpush/', 'scripts/', '.venv/')) for n in names
    ):
        raise ProtocolError('experiment branch is incomplete or contains a framework/environment tree')
    manifest = json.loads(_git(export, 'show', commit + ':publication.json'))
    identity = json.loads(_git(export, 'show', commit + ':publication-record.json'))
    if (manifest['run_tag'], manifest['node_id'], manifest['ticket_id'], manifest['publication_branch']) != (
        state['run_tag'],
        state['node_id'],
        state['ticket_id'],
        state['branch'],
    ):
        raise ProtocolError('branch manifest identity mismatch')
    if identity['node_id'] != state['node_id'] or identity['ticket_id'] != state['ticket_id']:
        raise ProtocolError('branch ticket mapping mismatch')
    archive_names = _git(export, 'ls-tree', '-r', state['archive_tree']).splitlines()
    branch_names = dict(
        line.split('\t', 1)[::-1] for line in _git(export, 'ls-tree', '-r', commit).splitlines()
    )
    for line in archive_names:
        obj, name = line.split('\t', 1)
        if name not in {'README.md', 'publication.json'} and branch_names.get(name) != obj:
            raise ProtocolError('branch artifact differs from verified archive: ' + name)
    if 'ticket-history/index.json' in names:
        history = json.loads(_git(export, 'show', commit + ':ticket-history/index.json'))
        for file in history['files']:
            for stored in file['stored']:
                path = (
                    export
                    / 'runs'
                    / state['run_tag']
                    / 'nodes'
                    / state['node_id']
                    / 'ticket-history'
                    / stored['path']
                )
                if path.stat().st_size != stored['size'] or file_sha256(path) != stored['sha256']:
                    raise ProtocolError('ticket history artifact failed hash verification: ' + str(path))
    readme = _git(export, 'show', commit + ':README.md')
    if re.search(r'[\u4e00-\u9fff]', readme) or '../../README.md' in readme:
        raise ProtocolError('README language or branch-root links are invalid')
    prose = re.sub(r'```[^\n]*\n.*?```', '', readme, flags=re.S)
    for target in re.findall(r'(?<!\\)\]\(([^)\s]+)\)', prose):
        if target.startswith(('https://', 'http://', '#')):
            continue
        path = target.split('#', 1)[0].rstrip('/')
        if path not in names and not any(n.startswith(path + '/') for n in names):
            raise ProtocolError('broken branch README link: ' + target)
    return {
        'branch': state['branch'],
        'commit': commit,
        'tree': state['tree'],
        'node_id': state['node_id'],
        'files': len(names),
        'archive_artifacts': len(manifest['files']),
    }


def verify_remote(export, work, remote, framework):
    """Independently fetch remote trees and metadata, then check every branch.

    Git object identity covers every artifact, including large log parts. The
    stored SHA-256 manifests were checked before pushing. Metadata and source
    bytes are also fetched from the remote and checked, rather than trusting
    local tracking refs or the remote experiments directory as an inventory.
    """
    receipts = read_json(export / 'branch-publications.json', {}).get('branches', {})
    if not receipts:
        raise ProtocolError('no published experiment receipts to verify')
    configured = _git(framework, 'remote', 'get-url', remote, check=False)
    url = configured.stdout.decode().strip() if configured.returncode == 0 else remote
    target = work / 'remote-verification.git'
    if not target.exists():
        target.mkdir(parents=True)
        _git(target, 'init', '--bare')
        _git(target, 'remote', 'add', 'origin', url)
        _git(target, 'config', 'remote.origin.promisor', 'true')
        _git(target, 'config', 'remote.origin.partialclonefilter', 'blob:none')
        _git(target, 'config', 'gc.auto', '0')
    elif _git(target, 'remote', 'get-url', 'origin') != url:
        raise ProtocolError('verification repository has a different remote')
    heads = {
        ref: sha
        for sha, ref in (line.split() for line in _git(target, 'ls-remote', '--heads', 'origin').splitlines())
    }
    wanted = sorted(receipts) + ['experiments']
    if 'refs/heads/agent/root' in heads:
        wanted.append('agent/root')
    _git(
        target,
        'fetch',
        '--no-tags',
        '--filter=blob:none',
        '--depth=1',
        'origin',
        *[f'+refs/heads/{ref}:refs/remotes/origin/{ref}' for ref in wanted],
    )
    metadata_oids = set()
    results = []
    remote_files = {}
    for branch, receipt in sorted(receipts.items()):
        ref = 'refs/remotes/origin/' + branch
        actual = _git(target, 'rev-parse', ref)
        tree = _git(target, 'rev-parse', ref + '^{tree}')
        if actual != receipt['commit'] or tree != receipt['tree']:
            raise ProtocolError('remote branch differs from publication receipt: ' + branch)
        listing = _git(target, 'ls-tree', '-r', ref)
        if listing != _git(export, 'ls-tree', '-r', receipt['commit']):
            raise ProtocolError('remote file inventory differs: ' + branch)
        paths = {}
        for line in listing.splitlines():
            info, path = line.split('\t', 1)
            oid = info.split()[2]
            paths[path] = oid
            if path in {
                'publication.json',
                'publication-record.json',
                'README.md',
                'optimize.py',
                'source.ref',
                'source.sha',
            }:
                metadata_oids.add(oid)
        remote_files[branch] = paths
        results.append(
            {
                'branch': branch,
                'node_id': receipt['node_id'],
                'commit': actual,
                'tree': tree,
                'verified_files': len(paths),
                'status': 'verified',
            }
        )
    # Fetch the small verification blobs together instead of opening one SSH
    # connection per file via the partial-clone lazy fetch mechanism.
    if metadata_oids:
        # Match Git's promisor-object fetch: blob IDs are not commit tips for
        # negotiation or FETCH_HEAD. Normal fetch can reject missing blobs as
        # "bad revision" while checking connectivity on a partial clone.
        _git(
            target,
            '-c',
            'fetch.negotiationAlgorithm=noop',
            'fetch',
            'origin',
            '--no-tags',
            '--no-write-fetch-head',
            '--recurse-submodules=no',
            '--filter=blob:none',
            '--stdin',
            data=('\n'.join(sorted(metadata_oids)) + '\n').encode(),
        )
    for branch, paths in remote_files.items():
        manifest = json.loads(_git(target, 'cat-file', 'blob', paths['publication.json']))
        record = json.loads(_git(target, 'cat-file', 'blob', paths['publication-record.json']))
        source = _git(target, 'cat-file', 'blob', paths['optimize.py'], check=False)
        if (
            source.returncode
            or hashlib.sha256(source.stdout).hexdigest() != record['source_provenance']['source_sha256']
        ):
            raise ProtocolError('remote source bytes do not match server archive: ' + branch)
        if manifest['publication_branch'] != branch or manifest['node_id'] != receipts[branch]['node_id']:
            raise ProtocolError('remote node or branch identity mismatch: ' + branch)
        if _git(target, 'cat-file', 'blob', paths['source.sha']) != manifest['source_sha']:
            raise ProtocolError('remote original source provenance changed: ' + branch)
    framework_files = []
    if 'agent/root' in wanted:
        framework_files = _git(
            target, 'ls-tree', '-r', '--name-only', 'refs/remotes/origin/agent/root'
        ).splitlines()
        if any(path == 'runs' or path.startswith('runs/') for path in framework_files):
            raise ProtocolError('remote agent/root contains experiment data')
    result = {
        'branches': results,
        'verified_branches': len(results),
        'verified_unique_nodes': len({(r['run_tag'], r['node_id']) for r in receipts.values()}),
        'framework_has_runs': False,
        'framework_files': len(framework_files),
        'verification': 'Independent remote commit/tree/file-object equality plus fetched manifests, identity records and source SHA-256.',
        'remote_heads': heads,
    }
    write_json(work / 'remote-verification.json', result)
    return result
