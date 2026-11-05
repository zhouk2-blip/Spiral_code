#!/usr/bin/env python3
"""Archive-backed inheritance, resumable finalization and queued publication."""
from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from scripts import graph_policy
from scripts.policy_core import ProtocolError, read_json, write_json
from scripts.policy_core.evidence import compute_code_hash
from scripts.policy_core.publication import digest
from scripts.policy_core import publication_queue
import candidate_bundle


def git(repo, *args):
    result = subprocess.run(['git', '-C', str(repo), *args], text=True, capture_output=True)
    if result.returncode:
        raise ProtocolError(f'git {args[0]} failed: {result.stderr.strip()}')
    return result.stdout.strip()


def inherit(parent: Path, worktree: Path):
    """The archive is authoritative even when its historical Git ref is gone."""
    source = parent / 'optimize.py'
    lock = parent / 'requirements.lock'
    result = read_json(parent / 'result.json')
    if not source.is_file() or not lock.is_file() or not result:
        raise ProtocolError('Parent has no complete archived source and lock: ' + str(parent))
    if candidate_bundle.code_hash(source, lock.read_bytes()) != result.get('code_hash'):
        raise ProtocolError('Parent archived source/lock does not match its evaluated code hash')
    staging = worktree / 'runs/staging'
    staging.mkdir(parents=True, exist_ok=True)
    candidate_bundle.snapshot(source, worktree)
    shutil.copyfile(lock, staging / 'requirements.lock')
    write_json(staging / 'inherited-source.json', {
        'parent_node_id': parent.name, 'source_sha256': digest(source), 'lock_sha256': digest(lock),
        'code_hash': result['code_hash'],
        'historical_source_ref': (parent / 'source.ref').read_text().strip() if (parent / 'source.ref').is_file() else None,
    })


def copy_atomic(source: Path, destination: Path):
    """Expose a completed local archive by rename, excluding the environment."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.archive-', dir=destination.parent) as temporary:
        prepared = Path(temporary) / 'contents'
        shutil.copytree(source, prepared, symlinks=True, ignore=shutil.ignore_patterns('.venv', '__pycache__'))
        os.replace(prepared, destination)


def publish_local(staging: Path, node: Path, ticket_id: str):
    """Keep the first archive intact; later replicas have their own attempt."""
    if not node.exists():
        copy_atomic(staging, node)
        return node / 'result.json'
    previous = read_json(node / 'result.json') or {}
    current = read_json(staging / 'result.json') or {}
    if previous.get('code_hash') != current.get('code_hash'):
        raise ProtocolError('refusing to merge archives with different evaluated source')
    if previous.get('ticket_id') == ticket_id:
        if previous != current:
            raise ProtocolError('same ticket has conflicting archived result')
        return node / 'result.json'
    attempt = node / 'attempts' / ticket_id
    if not attempt.exists():
        copy_atomic(staging, attempt)
    elif read_json(attempt / 'result.json') != current:
        raise ProtocolError('same attempt has conflicting archived result')
    # New seeds become directly browsable; rerun seeds retain both attempts.
    for seed in sorted(attempt.glob('seed-*')):
        if seed.is_dir() and not (node / seed.name).exists():
            copy_atomic(seed, node / seed.name)
    return attempt / 'result.json'


def finalize(repo: Path, run_tag: str, slot: int):
    paths = graph_policy.Paths(repo, run_tag)
    paths.slots.mkdir(parents=True, exist_ok=True)
    with (paths.slots / f'slot-{slot}.archive.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        outcome = _finalize(paths, slot)
    # Recording already released the execution slot. Also release the local
    # finalization lock before waiting for the independent upload process.
    launched = publication_queue.launch(repo)
    queued = read_json(repo / '.experiment-publish/queue' / run_tag /
                       (outcome['publication']['ticket_id'] + '.json'), {})
    outcome['publication'].update(launched, status=queued.get('status', 'pending'))
    return outcome


def _remove_finalized_worktree(repo: Path, slot: int):
    """Remove only this recorded slot, including debris left after Git deregisters it."""
    if slot < 0:
        raise ProtocolError('invalid finalization slot')
    repo = repo.resolve()
    worktree = repo / '.worktrees' / f'slot-{slot}'
    if worktree.parent.is_symlink() or worktree.is_symlink():
        raise ProtocolError('refusing to clean a symlinked slot worktree')

    def registered():
        records = git(repo, 'worktree', 'list', '--porcelain', '-z').split('\0')
        return any(field == 'worktree ' + str(worktree) for field in records)

    if registered():
        try:
            git(repo, 'worktree', 'remove', '--force', str(worktree))
        except ProtocolError:
            # A failed removal can already have dropped the Git registration.
            # Registered failures retain the marker and need an ordinary retry.
            if registered():
                raise
    if worktree.exists():
        if not worktree.is_dir() or (worktree / '.git').exists() or (worktree / '.git').is_symlink():
            raise ProtocolError('refusing to clean unregistered worktree with foreign Git metadata')
        shutil.rmtree(worktree)


def _finalize(paths, slot):
    repo = paths.repo
    worktree = repo / '.worktrees' / f'slot-{slot}'
    staging = worktree / 'runs/staging'
    ticket_file = paths.slots / f'slot-{slot}.ticket.json'
    marker_path = paths.slots / f'slot-{slot}.finalized.json'
    marker = read_json(marker_path)
    reservation = read_json(ticket_file, {})
    if marker:
        if marker.get('run_tag') != paths.run_tag or marker.get('slot') != slot:
            raise ProtocolError('conflicting finalization marker identity')
        if reservation and reservation['ticket']['ticket_id'] != marker['ticket_id']:
            raise ProtocolError('marker and reserved ticket disagree')
    else:
        if not reservation:
            raise ProtocolError('slot has no reserved ticket')
        assembled = graph_policy.assemble_command(paths, slot)
        write_json(staging / 'assembled.json', assembled)
        # Capture only candidate source; the framework comes from agent/root.
        owned = [name for name in (*candidate_bundle.ROOT_FILES, 'external')
                 if (worktree / name).exists() or git(worktree, 'ls-files', '--', name)]
        git(worktree, 'add', '--all', '--', *owned)
        # Vendored data/configuration may match a framework ignore rule. Force
        # only verified owned files; caches and environments stay excluded.
        files = [str(path.relative_to(worktree)) for path in candidate_bundle.candidate_files(worktree / 'optimize.py')]
        git(worktree, 'add', '--force', '--', *files)
        git(worktree, 'commit', '--allow-empty', '-m', f"{assembled['ticket_id']}: {assembled['node_id']}")
        marker = {'run_tag': paths.run_tag, 'slot': slot, 'ticket_id': assembled['ticket_id'],
                  'node_id': assembled['node_id'], 'phase': 'prepared'}
        write_json(marker_path, marker)
    node = repo / 'runs' / paths.run_tag / 'nodes' / marker['node_id']
    if marker['phase'] == 'prepared':
        if not staging.is_dir():
            raise ProtocolError('prepared finalization has lost staging; preserve marker for recovery')
        sha = git(worktree, 'rev-parse', 'HEAD')
        result = read_json(staging / 'result.json') or {}
        actual = candidate_bundle.code_hash(worktree / 'optimize.py', (staging / 'requirements.lock').read_bytes())
        if actual != result.get('code_hash'):
            raise ProtocolError('candidate source changed after evaluation was assembled')
        for path in candidate_bundle.candidate_files(worktree / 'optimize.py'):
            relative = path.relative_to(worktree).as_posix()
            if git(worktree, 'hash-object', relative) != git(worktree, 'rev-parse', 'HEAD:' + relative):
                raise ProtocolError('candidate bundle differs from its committed provenance: ' + relative)
        ref = f"refs/archive/{paths.run_tag}/{marker['node_id']}/{marker['ticket_id']}"
        git(repo, 'update-ref', ref, sha)
        (staging / 'source.sha').write_text(sha + '\n')
        (staging / 'source.ref').write_text(ref + '\n')
        candidate_bundle.snapshot(worktree / 'optimize.py', staging)
        write_json(staging / 'candidate-bundle.json', candidate_bundle.manifest(staging / 'optimize.py'))
        result_path = publish_local(staging, node, marker['ticket_id'])
        marker.update(phase='artifact_published', result_path=str(result_path.relative_to(repo)),
                      result_sha256=digest(result_path))
        write_json(marker_path, marker)
    elif marker['phase'] != 'artifact_published':
        raise ProtocolError('unknown finalization marker phase')
    result_path = repo / marker.get('result_path', str(node.relative_to(repo) / 'result.json'))
    if marker.get('result_sha256') and digest(result_path) != marker['result_sha256']:
        raise ProtocolError('durable result changed after finalization marker was written')
    ticket = graph_policy.load_snapshot(paths)['tickets'].get(marker['ticket_id'], {})
    if ticket.get('status') in {'completed', 'failed'} and ticket.get('node_id') == marker['node_id']:
        outcome = {'node_id': marker['node_id'], 'already_recorded': True}
    else:
        outcome = graph_policy.record_command(paths, marker['ticket_id'], result_path)
    # This durable handoff follows successful recording and precedes cleanup.
    # It never waits for SSH and is idempotent if finalization is resumed.
    job = publication_queue.enqueue(repo, paths.run_tag, marker['ticket_id'], marker['node_id'], result_path)
    _remove_finalized_worktree(repo, slot)
    ticket_file.unlink(missing_ok=True)
    (paths.slots / f'slot-{slot}.state').unlink(missing_ok=True)
    for suffix in ('env', 'env.log'):
        (paths.slots / f'slot-{slot}.{suffix}').unlink(missing_ok=True)
    marker_path.unlink(missing_ok=True)
    outcome['publication'] = {'status': job['status'], 'ticket_id': marker['ticket_id']}
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    child = sub.add_parser('inherit')
    child.add_argument('parent', type=Path)
    child.add_argument('worktree', type=Path)
    finish = sub.add_parser('finalize')
    finish.add_argument('slot', type=int)
    finish.add_argument('run_tag')
    args = parser.parse_args()
    if args.command == 'inherit':
        inherit(args.parent, args.worktree)
    else:
        print(finalize(REPO, args.run_tag, args.slot))
        print('Archive recorded and publication queued. Retry uploads without evaluation: '
              'python3 -B scripts/publish_experiments.py retry')


if __name__ == '__main__':
    try:
        main()
    except (ProtocolError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
