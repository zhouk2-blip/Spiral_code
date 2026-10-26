#!/usr/bin/env python3
"""Publish complete ticket branches and an aggregate without evaluating runs."""

from __future__ import annotations

import argparse
import concurrent.futures
import fcntl
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from src.protocol.policy_core import ProtocolError, file_sha256, read_json, write_json
from src.protocol.policy_core import publication
from src.protocol.policy_core import publication_branches as branches
from src.protocol.policy_core import publication_queue

COMMIT_BYTES = 175 * 1024 * 1024
LARGE_COMMIT_BYTES = 256 * 1024 * 1024
PUSH_BYTES = 200 * 1024 * 1024


def git(root, *args, check=True):
    done = subprocess.run(['git', '-C', str(root), *args], text=True, capture_output=True)
    if check and done.returncode:
        raise ProtocolError(f'git {args[0]} failed: {done.stderr.strip()}')
    return done.stdout.strip() if check else done


def ensure_repo(repo, work, remote):
    export = work / 'repository'
    export.mkdir(parents=True, exist_ok=True)
    if not (export / '.git').exists():
        git(export, 'init', '-b', 'experiments')
        for key, default in [
            ('user.name', 'SPIRAL archive publisher'),
            ('user.email', 'spiral-archive@users.noreply.github.com'),
        ]:
            configured = git(repo, 'config', '--get', key, check=False)
            git(export, 'config', key, configured.stdout.strip() or default)
        git(export, 'config', 'gc.auto', '0')
        git(export, 'config', 'pack.threads', '2')
        git(export, 'config', 'pack.windowMemory', '128m')
        git(export, 'config', 'pack.packSizeLimit', '256m')
        # Most bytes are already compressed logs. Avoid expensive binary
        # delta searches and a second high-compression pass over these blobs.
        git(export, 'config', 'core.compression', '1')
        git(export, 'config', 'pack.compression', '1')
        git(export, 'config', 'pack.window', '0')
    if git(export, 'symbolic-ref', '--short', 'HEAD') != 'experiments':
        raise ProtocolError('publication worktree must be on experiments')
    configured = git(repo, 'remote', 'get-url', remote, check=False)
    url = configured.stdout.strip() if configured.returncode == 0 else remote
    if not git(export, 'remote', 'get-url', 'origin', check=False).returncode:
        if git(export, 'remote', 'get-url', 'origin') != url:
            raise ProtocolError('publication remote differs; use a separate work directory')
    else:
        git(export, 'remote', 'add', 'origin', url)
    return export


def _commit_group(export, paths, message, stored_bytes=0):
    git(export, 'add', '--', *paths)
    if git(export, 'diff', '--cached', '--quiet', check=False).returncode == 0:
        return None
    git(export, 'commit', '--quiet', '-m', message + f'\n\nPublished-bytes: {stored_bytes}')
    return git(export, 'rev-parse', 'HEAD')


def commit(export, paths, message, stored_bytes=0):
    # A single failed node can contain several GB of logs. File-size limits
    # alone are insufficient: keep each new commit small enough to push too.
    if stored_bytes <= LARGE_COMMIT_BYTES:
        return _commit_group(export, paths, message, stored_bytes)
    groups = []
    size = 0
    last = None
    for relative in paths:
        path = export / relative
        files = sorted(p for p in path.rglob('*') if p.is_file()) if path.is_dir() else [path]
        for file in files:
            length = file.stat().st_size
            if groups and size + length > COMMIT_BYTES:
                last = _commit_group(export, groups, message, size) or last
                groups = []
                size = 0
            groups.append(str(file.relative_to(export)))
            size += length
    if groups:
        last = _commit_group(export, groups, message, size) or last
    return last


def build(args, work):
    export = ensure_repo(args.repo, work, args.remote)
    inventory = publication.inventory(args.repo, args.run_tag)
    write_json(work / 'inventory.json', inventory)
    report = read_json(export / 'index.json', {'format_version': publication.FORMAT_VERSION, 'runs': {}})
    rows = [row for run in inventory['runs'].values() for row in run['nodes']]
    selected = getattr(args, 'selected_nodes', None)
    if selected is not None:
        rows = [row for row in rows if (row['run_tag'], row['node_id']) in selected]
    head = git(export, 'rev-parse', '--verify', 'HEAD', check=False)
    tracked = (
        set(git(export, 'ls-tree', '-r', '--name-only', 'HEAD').splitlines())
        if head.returncode == 0
        else set()
    )
    built = {}
    errors = []
    pending_paths = []
    pending_bytes = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending = {
            pool.submit(
                publication.build_node,
                args.repo,
                row,
                export,
                work / 'cache',
                refresh_docs=getattr(args, 'refresh_docs', False),
            ): row
            for row in rows
        }
        for future in concurrent.futures.as_completed(pending):
            row = pending[future]
            key = (row['run_tag'], row['node_id'])
            try:
                done = future.result()
                built[key] = done
                # A prior process may have finished exporting and caching a
                # node but died before committing it. Always stage completed
                # paths; commit() is a no-op for an already committed export.
                prefix = f'runs/{row["run_tag"]}/nodes/{row["node_id"]}'
                manifest = read_json(export / prefix / 'publication.json')
                fully_tracked = all(
                    prefix + '/' + part['path'] in tracked
                    for entry in manifest['files']
                    for part in entry['stored']
                )
                size = (
                    0
                    if fully_tracked and (done['unchanged'] or done.get('changed_bytes') == 0)
                    else done['stored_bytes']
                )
                if pending_paths and pending_bytes + size > COMMIT_BYTES:
                    commit(export, pending_paths, 'Publish finalized node archives', pending_bytes)
                    pending_paths = []
                    pending_bytes = 0
                pending_paths.append(f'runs/{row["run_tag"]}/nodes/{row["node_id"]}')
                pending_bytes += size
                if len(pending_paths) >= 32 or pending_bytes >= COMMIT_BYTES:
                    commit(export, pending_paths, 'Publish finalized node archives', pending_bytes)
                    pending_paths = []
                    pending_bytes = 0
                print(
                    f'{len(built)+len(errors)}/{len(rows)} {row["run_tag"]}/{row["node_id"]}: '
                    f'{"unchanged" if done["unchanged"] else "built"} ({done["stored_bytes"]:,} stored bytes)',
                    flush=True,
                )
            except Exception as exc:
                errors.append({**row, 'reason': str(exc)})
                print(f'EXPORT FAILED {key}: {exc}', file=sys.stderr, flush=True)
    if pending_paths:
        commit(export, pending_paths, 'Publish finalized node archives', pending_bytes)
    for tag, run in inventory['runs'].items():
        retained = (
            {r['node_id']: r for r in report['runs'].get(tag, {}).get('nodes', [])}
            if selected is not None
            else {}
        )
        retained.update({row['node_id']: row for row in run['nodes'] if (tag, row['node_id']) in built})
        result = {
            **report['runs'].get(tag, {}),
            **run,
            'nodes': sorted(retained.values(), key=lambda r: r['node_id']),
            'unpublished': run['unpublished']
            + [{'node_id': r['node_id'], 'reason': r['reason']} for r in errors if r['run_tag'] == tag],
        }
        report['runs'][tag] = result
    publication.write_indexes(export, report, args.repository_url)
    shutil.copyfile(REPO / 'gitpush/restore_experiments.py', export / 'restore_archives.py')
    index_paths = ['README.md', 'index.json', 'restore_archives.py']
    index_paths += [f'runs/{tag}/{file}' for tag in report['runs'] for file in ('README.md', 'index.json')]
    for tag in report['runs']:
        review = args.repo / 'catalog_reviews' / (tag + '.review.json')
        if review.is_file():
            directory = export / 'runs' / tag / 'research-catalog'
            directory.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(review, directory / 'review.json')
            (directory / 'README.md').write_text(
                '# Historical semantic review\n\n'
                '[review.json](review.json) preserves the additive mechanism identities, evidence '
                'interpretations and source hashes. Original node reports remain unchanged.\n'
            )
            index_paths.append(f'runs/{tag}/research-catalog')
    commit(export, index_paths, 'Update run and node indexes')
    summary = {
        'runs': {
            tag: {'published_nodes': len(run['nodes']), 'unpublished': run['unpublished']}
            for tag, run in report['runs'].items()
        },
        'export_repository': str(export),
        'head': git(export, 'rev-parse', 'HEAD'),
        'source_bytes': sum(r['bytes'] for run in report['runs'].values() for r in run['nodes']),
        'stored_bytes': sum(
            read_json(export / 'runs' / tag / 'nodes' / r['node_id'] / 'publication.json')['stored_bytes']
            for tag, run in report['runs'].items()
            for r in run['nodes']
        ),
        'errors': errors,
    }
    write_json(work / 'build-report.json', summary)
    if errors:
        raise ProtocolError('some archives could not be exported; inspect ' + str(work / 'build-report.json'))
    return summary


def push(export, work, *, replace=False):
    remote = git(export, 'ls-remote', 'origin', 'refs/heads/experiments')
    old = remote.split()[0] if remote else ''
    head = git(export, 'rev-parse', 'HEAD')
    if old == head:
        result = {'head': head, 'remote_head': old, 'pushes': 0}
        write_json(work / 'push-report.json', result)
        return result
    if old:
        if git(export, 'cat-file', '-e', old, check=False).returncode:
            git(export, 'fetch', '--no-tags', 'origin', 'experiments')
        if git(export, 'merge-base', '--is-ancestor', old, head, check=False).returncode and not replace:
            raise ProtocolError('remote experiments diverged; inspect it before using explicit --replace')
    history = git(
        export, 'log', '--reverse', '--format=%H%x09%B%x00', head, *(['^' + old] if old else [])
    ).split('\0')
    batch = []
    total = 0
    checkpoints = []
    for record in history:
        record = record.strip()
        if not record:
            continue
        sha, body = record.split('\t', 1)
        match = re.search(r'Published-bytes: (\d+)', body)
        size = int(match[1]) if match else 0
        if batch and total + size > PUSH_BYTES:
            checkpoints.append(batch[-1])
            batch = []
            total = 0
        batch.append(sha)
        total += size
    if batch:
        checkpoints.append(batch[-1])
    pushed = 0
    for sha in checkpoints:
        git(
            export,
            'push',
            f'--force-with-lease=refs/heads/experiments:{old}',
            'origin',
            f'{sha}:refs/heads/experiments',
        )
        old = sha
        pushed += 1
        write_json(work / 'push-progress.json', {'last_remote_head': old, 'target_head': head})
        print(f'Pushed checkpoint {pushed}/{len(checkpoints)} {sha}', flush=True)
    actual = git(export, 'ls-remote', 'origin', 'refs/heads/experiments').split()[0]
    if actual != head:
        raise ProtocolError('remote experiments head changed during verification')
    result = {'head': head, 'remote_head': actual, 'pushes': pushed}
    write_json(work / 'push-report.json', result)
    return result


def verify(export, work, repo, selected_nodes=None):
    report = read_json(export / 'index.json')
    counts = {}
    files = 0
    source_changes = []
    size = 0
    tracked = set(git(export, 'ls-tree', '-r', '--name-only', 'HEAD').splitlines())
    if any(
        Path(name).parts[0]
        not in {
            'runs',
            'README.md',
            'index.json',
            'restore_archives.py',
            'branch-publications.json',
            'branch-mapping.json',
        }
        for name in tracked
    ):
        raise ProtocolError('experiments contains files outside the publication layout')
    if git(export, 'diff', '--quiet', 'HEAD', check=False).returncode:
        raise ProtocolError('publication worktree differs from its commit; complete build before pushing')
    for tag, run in report['runs'].items():
        counts[tag] = len(run['nodes'])
        for row in run['nodes']:
            if selected_nodes is not None and (tag, row['node_id']) not in selected_nodes:
                continue
            node = export / 'runs' / tag / 'nodes' / row['node_id']
            manifest = read_json(node / 'publication.json')
            if re.search(r'[\u4e00-\u9fff]', (node / 'README.md').read_text()):
                raise ProtocolError('generated node documentation must be in English: ' + str(node))
            for path in node.rglob('*'):
                if path.is_file() and str(path.relative_to(export)) not in tracked:
                    raise ProtocolError('published file was not committed: ' + str(path))
            for entry in manifest['files']:
                for stored in entry['stored']:
                    path = node / stored['path']
                    if path.stat().st_size != stored['size'] or file_sha256(path) != stored['sha256']:
                        raise ProtocolError('published artifact verification failed: ' + str(path))
                    if path.stat().st_size >= publication.MAX_FILE_BYTES:
                        raise ProtocolError('GitHub file limit exceeded')
                    files += 1
                    size += stored['size']
            state = read_json(work / 'cache/nodes' / tag / (row['node_id'] + '.json'), {})
            for relative, stamp in state.get('sources', {}).items():
                if publication.fingerprint(repo / relative) != stamp:
                    source_changes.append(relative)
    result = {
        'counts': counts,
        'verified_artifact_files': files,
        'stored_bytes': size,
        'source_changes': sorted(set(source_changes)),
        'head': git(export, 'rev-parse', 'HEAD'),
        'tracked_runs_in_framework': git(repo, 'ls-files', 'runs').splitlines(),
    }
    write_json(work / 'verification.json', result)
    if source_changes or result['tracked_runs_in_framework']:
        raise ProtocolError('source or framework isolation check failed')
    return result


def prepare_branches(args, work, mapping):
    export = work / 'repository'
    prepared = []
    errors = []
    history_paths = branches.build_ticket_histories(
        args.repo, export, work, mapping, getattr(args, 'selected_nodes', None)
    )
    if history_paths:
        commit(
            export, history_paths, 'Preserve ticket-specific analyses and supplementary evaluation records'
        )
    selected = getattr(args, 'selected_nodes', None)
    for tag, run in mapping['runs'].items():
        for entry in run['entries']:
            if selected is not None and (tag, entry['node_id']) not in selected:
                continue
            try:
                state = branches.prepare_branch(
                    export, work, entry, mapping, args.repository_url, REPO / 'gitpush/restore_experiments.py'
                )
                branches.validate_branch(export, state)
                prepared.append(state)
                if len(prepared) % 32 == 0:
                    print(f'Validated {len(prepared)} complete experiment branches', flush=True)
            except Exception as exc:
                errors.append({'branch': entry['branch'], 'node_id': entry['node_id'], 'reason': str(exc)})
    result = {
        'prepared': prepared,
        'errors': errors,
        'unresolved': {tag: run['unresolved'] for tag, run in mapping['runs'].items()},
    }
    write_json(work / 'branch-build-report.json', result)
    return result


def push_branches(export, work, prepared):
    """Publish only complete verified trees, with durable per-ref leases."""
    # Flattening runs/RUN/nodes/NODE into the branch root is a large tree
    # rename. Git's default sparse walk can resend existing log blobs at the
    # new paths, exceeding GitHub's receive limit. Walk the transport ancestor
    # fully so its already uploaded blobs are excluded by object identity.
    git(export, 'config', 'pack.useSparse', 'false')
    remote = {
        ref: sha
        for sha, ref in (line.split() for line in git(export, 'ls-remote', '--heads', 'origin').splitlines())
    }
    pending = []
    published = []
    errors = []
    for supplied in prepared:
        path = work / 'branches' / supplied['run_tag'] / (supplied['ticket_id'] + '.json')
        state = read_json(path)
        ref = 'refs/heads/' + state['branch']
        actual = remote.get(ref, '')
        if actual == state['commit']:
            state.update(status='published', remote_commit=actual, expected_remote=actual)
            write_json(path, state)
            published.append({**state, 'action': 'unchanged'})
            continue
        expected = state.get('expected_remote', actual)
        if expected != actual:
            errors.append(
                {
                    **state,
                    'reason': 'remote changed since the saved lease was observed',
                    'expected_remote': expected,
                    'actual_remote': actual,
                }
            )
            continue
        state['expected_remote'] = expected
        write_json(path, state)
        pending.append((path, state))
    for offset in range(0, len(pending), 16):
        batch = pending[offset : offset + 16]
        try:
            leases = [f'--force-with-lease=refs/heads/{s["branch"]}:{s["expected_remote"]}' for _, s in batch]
            refs = [f'{s["commit"]}:refs/heads/{s["branch"]}' for _, s in batch]
            git(export, 'push', '--atomic', *leases, 'origin', *refs)
            for path, state in batch:
                state.update(
                    status='published', remote_commit=state['commit'], expected_remote=state['commit']
                )
                write_json(path, state)
                published.append({**state, 'action': 'pushed'})
            print(
                f'Published {min(offset+16,len(pending))}/{len(pending)} complete experiment branches',
                flush=True,
            )
        except Exception as exc:
            for path, state in batch:
                state.update(status='pending', error=str(exc))
                write_json(path, state)
                errors.append({**state, 'reason': str(exc)})
    actual_heads = {
        ref: sha
        for sha, ref in (line.split() for line in git(export, 'ls-remote', '--heads', 'origin').splitlines())
    }
    verified = []
    for state in published:
        if actual_heads.get('refs/heads/' + state['branch']) != state['commit']:
            errors.append({**state, 'reason': 'remote branch changed during post-push verification'})
        else:
            verified.append(state)
    result = {'published': verified, 'failed': errors}
    write_json(work / 'branch-push-report.json', result)
    return result


def update_branch_indexes(args, work, mapping, pushed):
    export = work / 'repository'
    report = read_json(export / 'index.json')
    receipts = read_json(export / 'branch-publications.json', {'format_version': 1, 'branches': {}})
    for state in pushed['published']:
        receipts['branches'][state['branch']] = {
            k: state[k]
            for k in ('run_tag', 'ticket_id', 'node_id', 'kind', 'branch', 'commit', 'tree', 'archive_tree')
        }
        if state.get('transport_base'):
            receipts['branches'][state['branch']]['transport_base'] = state['transport_base']
    write_json(export / 'branch-publications.json', receipts)
    old_mapping = read_json(export / 'branch-mapping.json', {'format_version': 1, 'runs': {}})
    old_mapping['runs'].update(mapping['runs'])
    write_json(export / 'branch-mapping.json', old_mapping)
    for tag, run in mapping['runs'].items():
        report['runs'][tag]['branch_publications'] = [
            {
                **{k: e[k] for k in ('ticket_id', 'node_id', 'branch', 'kind', 'limitations')},
                'publication_commit': receipts['branches'].get(e['branch'], {}).get('commit'),
            }
            for e in run['entries']
        ]
        report['runs'][tag]['unresolved_mappings'] = run['unresolved']
    publication.write_indexes(export, report, args.repository_url)
    paths = ['README.md', 'index.json', 'branch-publications.json', 'branch-mapping.json']
    paths += [f'runs/{tag}/{name}' for tag in report['runs'] for name in ('README.md', 'index.json')]
    commit(export, paths, 'Index complete experiment branches and publication receipts')


def select_nodes(args, mapping):
    node_ids = set(getattr(args, 'node_id', None) or [])
    ticket_ids = set(getattr(args, 'ticket', None) or [])
    if not node_ids and not ticket_ids:
        return None
    entries = [e for run in mapping['runs'].values() for e in run['entries']]
    matched = {
        (e['run_tag'], e['node_id'])
        for e in entries
        if e['node_id'] in node_ids or e['ticket_id'] in ticket_ids
    }
    if node_ids - {n for _, n in matched} or ticket_ids - {e['ticket_id'] for e in entries}:
        raise ProtocolError('requested node or ticket has no verified publication mapping')
    return matched


def load_mapping(args, work):
    """Map every published run to its branches, resolve the requested nodes, and record the mapping."""
    mapping = branches.inventory(args.repo, publication.inventory(args.repo, args.run_tag))
    args.selected_nodes = select_nodes(args, mapping)
    write_json(work / 'branch-mapping.json', mapping)
    return mapping


def push_all(args, export, work, prepared, mapping):
    """Upload shared compressed blobs in bounded checkpoints first; the node
    branches then become visible atomically as complete root trees."""
    aggregate = push(export, work, replace=args.replace)
    pushed = push_branches(export, work, prepared)
    update_branch_indexes(args, work, mapping, pushed)
    push(export, work)
    return aggregate, pushed


def publish_complete(args, work):
    mapping = load_mapping(args, work)
    build(args, work)
    export = work / 'repository'
    verify(export, work, args.repo, selected_nodes=args.selected_nodes)
    prepared = prepare_branches(args, work, mapping)
    _aggregate, pushed = push_all(args, export, work, prepared['prepared'], mapping)
    result = {
        'runs': {
            tag: {'nodes': run['mapped_nodes'], 'branches': run['branches'], 'unresolved': run['unresolved']}
            for tag, run in mapping['runs'].items()
        },
        'pushed': len([r for r in pushed['published'] if r['action'] == 'pushed']),
        'unchanged': len([r for r in pushed['published'] if r['action'] == 'unchanged']),
        'failed': prepared['errors'] + pushed['failed'],
    }
    write_json(work / 'publication-report.json', result)
    if result['failed']:
        raise ProtocolError('some branch publications failed; inspect publication-report.json and retry')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=REPO)
    parser.add_argument('--run-tag', action='append', help='Omit to publish every existing run.')
    parser.add_argument(
        '--node-id', action='append', help='Publish this node and all of its recorded tickets.'
    )
    parser.add_argument(
        '--ticket',
        action='append',
        help='Resolve this ticket, then update all publications of the same node.',
    )
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--remote', default='origin')
    parser.add_argument('--repository-url', default='https://github.com/zhouk2-blip/SPIRAL_expeiment')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument(
        '--refresh-docs',
        action='store_true',
        help='Regenerate source-derived documentation without recompressing unchanged archives.',
    )
    parser.add_argument(
        '--replace',
        action='store_true',
        help='Explicitly replace a divergent experiments branch, using a lease.',
    )
    parser.add_argument(
        'command',
        choices=['preview', 'build', 'push', 'publish', 'verify', 'retry', 'queue-status', 'verify-remote'],
    )
    args = parser.parse_args(argv)
    args.repo = args.repo.resolve()
    work = (args.work_dir or args.repo / publication_queue.WORK_DIR).resolve()
    if work == args.repo or work.is_relative_to(args.repo / 'runs') or not work.is_relative_to(args.repo):
        raise ProtocolError('publication work-dir must be a separate directory inside the repo, outside runs')
    if args.workers < 1:
        raise ProtocolError('workers must be positive')
    if args.command == 'preview':
        print(
            json.dumps(
                branches.inventory(args.repo, publication.inventory(args.repo, args.run_tag)), indent=2
            )
        )
        return 0
    if args.command in {'retry', 'queue-status'}:
        result = (
            publication_queue.retry(args.repo, work, args)
            if args.command == 'retry'
            else publication_queue.status(work)
        )
        print(json.dumps(result, indent=2))
        return 1 if result.get('pending') else 0
    work.mkdir(parents=True, exist_ok=True)
    with (work / '.lock').open('a+b') as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        if args.command == 'publish':
            result = publish_complete(args, work)
            print(json.dumps(result, indent=2))
            return 0
        if args.command == 'build':
            mapping = load_mapping(args, work)
            result = build(args, work)
            result['branches'] = prepare_branches(args, work, mapping)
        export = work / 'repository'
        if args.command == 'verify':
            result = verify(export, work, args.repo)
        if args.command == 'push':
            verify(export, work, args.repo)
            if read_json(work / 'build-report.json', {}).get('errors'):
                raise ProtocolError('last build has errors; complete the build before pushing')
            prepared = read_json(work / 'branch-build-report.json')
            if not prepared:
                raise ProtocolError('build complete node branches before push')
            aggregate, pushed = push_all(
                args, export, work, prepared['prepared'], read_json(work / 'branch-mapping.json')
            )
            result = {'aggregate': aggregate, **pushed, 'build_errors': prepared['errors']}
            if pushed['failed'] or prepared['errors']:
                raise ProtocolError('some experiment branches failed; inspect branch-push-report.json')
        if args.command == 'verify-remote':
            result = branches.verify_remote(export, work, args.remote, args.repo)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ProtocolError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
