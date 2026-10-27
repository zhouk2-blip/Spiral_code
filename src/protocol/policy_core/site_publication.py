"""Republish the static research site once a round has closed.

A recorded ticket queues its experiment for the GitHub archive; a closed round
does the same for the site, so the published page follows the campaign round by
round instead of waiting for the daily schedule.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import utc_now

TIMEOUT_SECONDS = 1800


LOG = '.scratch/publish_site.log'


def _unavailable(repo: Path) -> str | None:
    """Why the site cannot be published from this repository, or None."""
    if os.environ.get('SPIRAL_SITE_PUBLISH', '1') == '0':
        return 'disabled by SPIRAL_SITE_PUBLISH=0'
    site = Path(os.environ.get('SPIRAL_SITE_DIR') or repo / 'site')
    if not (repo / 'gitpush/publish_site.sh').is_file() or not (site / '.git').is_dir():
        return 'no site checkout; run gitpush/publish_site.sh once to clone it'
    return None


def background_work(repo: Path) -> dict | None:
    """The site republication a closed round asks the orchestrator to start.

    advance does not run it: an export, commit and push can take minutes and
    would hold up planning the next round. The orchestrator starts it as its own
    background process instead, because execution wrappers may reap descendants
    a short-lived advance call detaches. A failure never fails the round close;
    the next close or the daily schedule publishes the record, and the log
    keeps the reason. publish_site.sh serializes concurrent runs itself.
    """
    if _unavailable(repo) is not None:
        return None
    return {'id': 'site-publication', 'kind': 'background', 'step': 'publish_site',
            'commands': [f'mkdir -p .scratch && bash gitpush/publish_site.sh >> {LOG} 2>&1'],
            'log': LOG}


def launch(repo: Path) -> dict:
    """Export and push the site now, waiting for it (the manual close-round command)."""
    reason = _unavailable(repo)
    if reason is not None:
        return {'launched': False, 'reason': reason}
    script = repo / 'gitpush/publish_site.sh'
    log_path = repo / LOG
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with log_path.open('ab') as log:
            log.write(f'{utc_now()} close-round\n'.encode())
            log.flush()
            process = subprocess.run(['bash', str(script)], cwd=repo, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
                timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return {'launched': True, 'exit_code': None, 'reason': f'timed out after {TIMEOUT_SECONDS}s'}
    except OSError as exc:
        return {'launched': False, 'reason': str(exc)}
    return {'launched': True, 'exit_code': process.returncode, 'log': str(log_path.relative_to(repo))}
