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


def launch(repo: Path) -> dict:
    """Export and push the site after the campaign lock has been released.

    Wait for the publisher for the same reason experiment publication does:
    execution wrappers may reap detached descendants when their parent command
    exits. A failure never fails the round close; the next close or the daily
    schedule publishes the record, and the log keeps the reason.
    """
    if os.environ.get('SPIRAL_SITE_PUBLISH', '1') == '0':
        return {'launched': False, 'reason': 'disabled by SPIRAL_SITE_PUBLISH=0'}
    script = repo / 'scripts/publish_site.sh'
    site = Path(os.environ.get('SPIRAL_SITE_DIR') or repo / 'site')
    if not script.is_file() or not (site / '.git').is_dir():
        return {'launched': False, 'reason': 'no site checkout; run scripts/publish_site.sh once to clone it'}
    log_path = repo / '.scratch/publish_site.log'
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
