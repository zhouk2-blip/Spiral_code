"""Freeze and measure the optional released-paper comparator of a Discovery root."""
from __future__ import annotations

import subprocess
from pathlib import Path

from src.evaluator import candidate_bundle as bundle
from src.evaluator.evaluation_contract import EvaluationContractError, validate_candidate_evaluation_payload
from . import ProtocolError, canonical_hash, read_json, write_json


def freeze(worktree, proposal, profile, seed, *, inherited=None):
    """Snapshot the released implementation before either score can inform the comparison."""
    staging = worktree / 'runs/staging'
    output = staging / 'paper-baseline'
    plan = output / 'plan.json'
    if plan.is_file():
        return read_json(plan)
    source = worktree / 'paper_baseline'
    if inherited is not None and not source.exists():
        source = inherited
    references = (proposal or {}).get('references') or []
    record = {'paper': references[0] if references else None, 'seed': seed,
              'profile_hash': canonical_hash(profile), 'status': 'unavailable'}
    if not source.is_dir():
        record['reason'] = 'No runnable released implementation supplied'
    else:
        try:
            if source.is_symlink() or (source / 'source.json').is_symlink():
                raise ValueError('Expected a regular paper baseline directory and source record')
            upstream = read_json(source / 'source.json') or {}
            if not isinstance(upstream, dict):
                raise ValueError('Expected a source record with repository and revision')
            repositories = {ref.get('url') for ref in references if ref.get('kind') == 'repository'}
            repository, revision = upstream.get('repository'), upstream.get('revision')
            if not isinstance(repository, str) or not repository or repository not in repositories:
                raise ValueError('Source repository must be cited in the bound proposal')
            if not isinstance(revision, str) or revision.lower().strip() in {'', 'head', 'main', 'master', 'latest'}:
                raise ValueError('Source revision must identify a fixed release or commit')
            entry = source / 'optimize.py'
            bundle.verify_assets(entry, None, allowed=False)
            if bundle.read_preparation_inputs(entry):
                raise ValueError('Discovery paper comparator cannot inherit prepared artifacts')
            frozen = output / 'candidate'
            bundle.snapshot(entry, frozen)
            write_json(frozen / 'source.json', {'repository': repository, 'revision': revision})
            lock = staging / 'requirements.lock'
            record.update(status='ready', repository=repository, revision=revision,
                          lock_sha256=bundle.file_digest(lock), bundle=bundle.manifest(frozen / 'optimize.py'))
        except (ProtocolError, OSError, ValueError) as exc:
            record.update(status='unavailable', reason=str(exc))
    write_json(plan, record)
    return record


def evaluate(staging: Path, root_command: list[str], root_exit: int):
    """Run the frozen comparator with the root's lease and evaluator arguments; persist its outcome."""
    output = staging / 'paper-baseline'
    plan = read_json(output / 'plan.json')
    result_path = output / 'result.json'
    if not plan or plan['status'] != 'ready' or result_path.is_file():
        return
    result = {'status': 'failed', 'seed': plan['seed']}
    try:
        if root_exit:
            raise ValueError('Root execution failed; no paired measurement')
        seed = plan['seed']
        root = _summary(staging / f'seed-{seed}', seed)
        candidate = output / 'candidate/optimize.py'
        if (bundle.manifest(candidate) != plan['bundle']
                or bundle.file_digest(staging / 'requirements.lock') != plan['lock_sha256']):
            raise ValueError('The frozen paper implementation or paired environment changed')
        command = root_command.copy()
        for flag, value in (('--candidate', candidate), ('--output-dir', output / 'evaluation'),
                            ('--session-root', output / 'session')):
            command[command.index(flag) + 1] = str(value.resolve())
        (output / 'evaluation').mkdir(exist_ok=True)
        (output / 'session').mkdir(exist_ok=True)
        with (output / 'evaluation.log').open('w') as log:
            process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
        if process.returncode:
            raise ValueError(f'Paper evaluation exited with status {process.returncode}')
        paper = _summary(output / 'evaluation', seed)
        for key in ('suite', 'seed', 'budget_per_task', 'suggestion_batch_size', 'initial_evaluations'):
            if paper[key] != root[key]:
                raise ValueError(f'Root and paper evaluations differ on {key}')
        if {t['task'] for t in paper['tasks']} != {t['task'] for t in root['tasks']}:
            raise ValueError('Root and paper evaluation tasks differ')
        result.update(status='ok', root_score=root['val_score'], paper_score=paper['val_score'],
                      delta=root['val_score'] - paper['val_score'])
    except (ProtocolError, EvaluationContractError, OSError, ValueError, TypeError, KeyError) as exc:
        result['reason'] = str(exc)
    write_json(result_path, result)


def _summary(directory, seed):
    summary = read_json(directory / 'summary.json') or {}
    validate_candidate_evaluation_payload(summary)
    if summary['status'] != 'ok' or summary['seed'] != seed:
        raise ValueError('A matched successful evaluation is required')
    return summary


def evidence(staging):
    """Report the matched screening seed independently of the root's aggregate score."""
    directory = staging / 'paper-baseline'
    plan = read_json(directory / 'plan.json') or {'status': 'unavailable'}
    result = read_json(directory / 'result.json') or {}
    record = {key: value for key, value in plan.items() if key != 'bundle'}
    if record['status'] == 'ready':
        record['status'] = 'incomplete'
    if result:
        record['artifact_ref'] = 'paper-baseline/result.json'
    return {**record, **result}


if __name__ == '__main__':
    import sys
    evaluate(Path(sys.argv[1]), sys.argv[3:], int(sys.argv[2]))
