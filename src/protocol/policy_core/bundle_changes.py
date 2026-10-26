"""What a Candidate bundle changes in models and dependencies relative to its code Parent.

Planning, intent binding and the check before formal evaluation share this one
rule. The comparison is always against the actual code Parent's archived
bundle: a model a sibling already used is still new on this branch. Lineage
history only points at evidence and cached weights that may be reused.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import read_json

#: Asset metadata other than identity and content that can change in place.
ASSET_FIELDS = ('purpose', 'filename', 'source', 'revision', 'license', 'training_data', 'size')


def assets(directory):
    if directory is None:
        return []
    return list((read_json(Path(directory) / 'assets.json', {}) or {}).get('assets') or [])


def _asset_key(asset):
    return asset.get('name') or asset.get('sha256')


def asset_changes(candidate, parent):
    """Added, removed, replaced, reconfigured and renamed model assets."""
    mine = {_asset_key(a): a for a in candidate}
    theirs = {_asset_key(a): a for a in parent}
    unmatched_parent = {a.get('sha256'): key for key, a in theirs.items() if key not in mine}
    changes = {'added': [], 'removed': [], 'replaced': [], 'reconfigured': [], 'renamed': []}
    renamed_from = set()
    for key, asset in sorted(mine.items()):
        old = theirs.get(key)
        if old is None:
            previous = unmatched_parent.get(asset.get('sha256'))
            if previous:
                renamed_from.add(previous)
                changes['renamed'].append({'name': key, 'previous_name': previous, 'sha256': asset.get('sha256')})
            else:
                changes['added'].append({'name': key, 'sha256': asset.get('sha256'), 'purpose': asset.get('purpose')})
            continue
        if old.get('sha256') != asset.get('sha256'):
            changes['replaced'].append({'name': key, 'previous_sha256': old.get('sha256'),
                                        'sha256': asset.get('sha256'), 'purpose': asset.get('purpose')})
            continue
        fields = [field for field in ASSET_FIELDS if old.get(field) != asset.get(field)]
        if fields:
            changes['reconfigured'].append({'name': key, 'sha256': asset.get('sha256'), 'fields': fields,
                                            'purpose': asset.get('purpose'), 'previous_purpose': old.get('purpose')})
    changes['removed'] = [{'name': key, 'sha256': theirs[key].get('sha256')}
                          for key in sorted(theirs) if key not in mine and key not in renamed_from]
    return changes


def requirement_name(line):
    return re.split(r'[\s<>=!~;\[@(]', line, maxsplit=1)[0].strip().lower().replace('_', '-')


def requirements(path):
    if path is None or not Path(path).is_file():
        return {}
    lines = (line.split('#', 1)[0].strip() for line in Path(path).read_text().splitlines())
    return {requirement_name(line): line for line in lines if line and not line.startswith('-')}


def dependency_changes(candidate, parent):
    return {'added': [candidate[name] for name in sorted(set(candidate) - set(parent))],
            'removed': sorted(set(parent) - set(candidate)),
            'changed': [{'name': name, 'previous': parent[name], 'current': candidate[name]}
                        for name in sorted(set(candidate) & set(parent)) if candidate[name] != parent[name]]}


def lock_path(directory):
    """An archived node keeps its lock beside the source; a worktree in staging."""
    if directory is None:
        return None
    for candidate in (Path(directory) / 'requirements.lock', Path(directory) / 'runs/staging/requirements.lock'):
        if candidate.is_file():
            return candidate
    return None


def preparation_changes(candidate_dir, parent_dir):
    """Upstream preparation checkpoints the Candidate declares, against its code Parent."""
    def declared(directory):
        payload = read_json(Path(directory) / 'preparation_inputs.json') if directory else None
        return payload if isinstance(payload, dict) else None
    mine, theirs = declared(candidate_dir), declared(parent_dir)
    current = {item.get('name'): item for item in (mine or {}).get('inputs') or [] if isinstance(item, dict)}
    previous = {item.get('name'): item for item in (theirs or {}).get('inputs') or [] if isinstance(item, dict)}
    return {'declared': mine is not None, 'parent_declared': theirs is not None,
            'added': sorted(set(current) - set(previous)), 'removed': sorted(set(previous) - set(current)),
            'changed': sorted(name for name in set(current) & set(previous) if current[name] != previous[name])}


def parent_changes(candidate_dir, parent_dir):
    """Compare a Candidate with its code Parent: assets, declarations, locks, preparation inputs."""
    return {
        'parent_bundle': str(parent_dir) if parent_dir else None,
        'assets': asset_changes(assets(candidate_dir), assets(parent_dir)),
        'declared_dependencies': dependency_changes(
            requirements(Path(candidate_dir) / 'requirements.in'),
            requirements(Path(parent_dir) / 'requirements.in' if parent_dir else None)),
        'locked_dependencies': dependency_changes(requirements(lock_path(candidate_dir)), requirements(lock_path(parent_dir))),
        'preparation_inputs': preparation_changes(candidate_dir, parent_dir),
    }


def introduced(changes):
    """External research inputs this branch introduces, which need a review.

    A newly added or replaced model, or one put to a new purpose, is introduced.
    So are new or re-specified declared dependencies and newly locked packages.
    Removals, renames and pure version drift in the lock are reported only.
    """
    models = changes['assets']
    new_assets = [entry['name'] for entry in models['added'] + models['replaced']]
    new_assets += [entry['name'] for entry in models['reconfigured'] if 'purpose' in entry['fields']]
    declared = changes['declared_dependencies']
    new_dependencies = declared['added'] + [entry['current'] for entry in declared['changed']]
    new_dependencies += changes['locked_dependencies']['added']
    return sorted(set(new_assets)), sorted(set(new_dependencies))


def unregistered(changes, intent):
    """Introduced inputs that the bound intent did not register."""
    new_assets, new_dependencies = introduced(changes)
    models = changes['assets']
    hashes = {entry['name']: entry.get('sha256') for entry in models['added'] + models['replaced'] + models['reconfigured']}
    declared_assets = set((intent or {}).get('new_assets') or [])
    missing = [name for name in new_assets
               if name not in declared_assets and hashes.get(name) not in declared_assets]
    declared_dependencies = {requirement_name(line) for line in (intent or {}).get('new_dependencies') or []}
    missing += [line for line in new_dependencies if requirement_name(line) not in declared_dependencies]
    return missing


def lineage_uses(run_dir, view, lineage_id, changes, exclude=()):
    """Other nodes of the lineage whose archived bundles already carry an introduced model.

    Their reviews and cached weights may be reused; this never makes the model
    pre-existing on the current branch.
    """
    wanted = {entry.get('sha256'): entry['name'] for entry in changes['assets']['added'] + changes['assets']['replaced']
              if entry.get('sha256')}
    uses = {}
    for node_id, node in sorted(view['nodes'].items()):
        if node.get('lineage_id') != lineage_id or node_id in exclude:
            continue
        for asset in assets(Path(run_dir) / 'nodes' / node_id):
            name = wanted.get(asset.get('sha256'))
            if name:
                uses.setdefault(name, []).append(node_id)
    return uses


def bundle_files(directory):
    """Digest of every owned Candidate file, entrypoint included; empty without a bundle."""
    entry = Path(directory) / 'optimize.py' if directory else None
    if entry is None or not entry.is_file():
        return {}
    from src.evaluator import candidate_bundle
    root = entry.absolute().parent
    return {path.relative_to(root).as_posix(): candidate_bundle.file_digest(path)
            for path in candidate_bundle.candidate_files(entry)}


def file_changes(candidate_dir, parent_dir):
    """Owned files the Candidate adds, modifies or removes relative to its code Parent."""
    mine, theirs = bundle_files(candidate_dir), bundle_files(parent_dir)
    return {'added': sorted(set(mine) - set(theirs)),
            'modified': sorted(path for path in set(mine) & set(theirs) if mine[path] != theirs[path]),
            'removed': sorted(set(theirs) - set(mine))}
