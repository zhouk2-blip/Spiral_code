"""Durable post-record publication jobs, independent of experiment slots."""
from __future__ import annotations

import copy
import fcntl
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from . import ProtocolError, file_sha256, read_json, write_json
from .publication_branches import branch_name

#: Local working area for experiment publication: export clone, queue, locks.
WORK_DIR = '.experiment-publish'


@contextmanager
def queue_lock(work):
    work.mkdir(parents=True, exist_ok=True)
    with (work / '.queue.lock').open('a+b') as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def enqueue(repo, run_tag, ticket_id, node_id, result_path):
    branch_name(run_tag, ticket_id)
    work = repo / WORK_DIR
    path = work / 'queue' / run_tag / (ticket_id + '.json')
    with queue_lock(work):
        previous = read_json(path, {})
        result_hash = file_sha256(result_path)
        if previous.get('result_sha256') == result_hash and previous.get('node_id') == node_id:
            return previous
        if previous:
            raise ProtocolError('publication queue ticket has conflicting durable result identity')
        job = {'run_tag': run_tag, 'ticket_id': ticket_id, 'node_id': node_id,
               'result_path': str(result_path.relative_to(repo)), 'result_sha256': result_hash,
               'status': 'pending', 'attempts': 0}
        write_json(path, job)
        return job


def launch(repo):
    """Run the worker after slot release, in an independent working directory.

    Wait for the subprocess: execution wrappers may reap detached descendants
    when their parent command exits. An interrupted worker leaves its durable
    publishing/pending job available to retry without evaluating again.
    """
    work = repo / WORK_DIR
    script = repo / 'gitpush/publish_experiments.py'
    if not script.is_file():
        return {'launched': False, 'reason': 'publisher script unavailable; durable job remains pending'}
    try:
        with (work / 'automatic.log').open('ab') as log:
            process = subprocess.run([sys.executable, '-B', '-u', str(script), '--repo', str(repo), 'retry'],
                cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True, close_fds=True)
        return {'launched': True, 'exit_code': process.returncode}
    except OSError as exc:
        return {'launched': False, 'reason': str(exc)}


def status(work):
    return {'jobs': [read_json(path) for path in sorted((work / 'queue').glob('*/*.json'))]}


def retry(repo, work, args):
    from gitpush import publish_experiments as publisher
    work.mkdir(parents=True, exist_ok=True)
    results = []
    with (work / '.worker.lock').open('a+b') as worker:
        try:
            fcntl.flock(worker.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'worker_already_running': True}
        # Rescan after each pass: an archive may be queued while another node
        # is uploading. Attempts that failed in this invocation wait for the
        # next retry instead of forming an unbounded network retry loop.
        attempted = set()
        while True:
            with queue_lock(work):
                pending = [p for p in sorted((work / 'queue').glob('*/*.json'))
                           if p not in attempted and read_json(p)['status'] != 'published']
                if not pending:
                    # Release while enqueue is excluded, so an enqueuer's
                    # new worker cannot miss our last rescan and then exit
                    # because this retiring worker still holds its lock.
                    fcntl.flock(worker.fileno(), fcntl.LOCK_UN)
                    break
            for path in pending:
                attempted.add(path)
                with queue_lock(work):
                    job = read_json(path)
                    job.update(status='publishing', attempts=job.get('attempts', 0) + 1)
                    write_json(path, job)
                try:
                    if file_sha256(repo / job['result_path']) != job['result_sha256']:
                        raise ProtocolError('queued durable result changed')
                    selected = copy.copy(args)
                    selected.run_tag = [job['run_tag']]
                    selected.node_id = [job['node_id']]
                    selected.ticket = None
                    with (work / '.lock').open('a+b') as lock:
                        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                        publisher.publish_complete(selected, work)
                    job.update(status='published')
                    job.pop('error', None)
                except Exception as exc:
                    job.update(status='pending', error=str(exc))
                with queue_lock(work):
                    write_json(path, job)
                results.append(job)
    return {'jobs': results, 'pending': sum(j['status'] != 'published' for j in results)}
