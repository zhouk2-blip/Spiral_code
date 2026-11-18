"""Versioned interpretations of an immutable experiment ledger.

Building is read-only. Staging and publishing write only under ``catalog``.
Semantic identity and scientific conclusions require explicit, sourced reviews;
the importer only computes receipts, coverage and comparisons.
"""
from __future__ import annotations

import copy
import contextlib
import datetime as dt
import fcntl
import statistics
import time
from pathlib import Path
from typing import Any, Mapping

from . import (ProtocolError, TERMINAL_TICKET_STATES, canonical_hash, file_sha256, finite_float,
               read_json, run_file, utc_now, validate_payload, write_json)
from . import anonymity
from . import catalog_maintenance as maintenance
from .catalog_maintenance import resolve_reference  # noqa: F401  (part of the catalog API)
from . import knowledge
from src.evaluator import candidate_bundle
from .evidence import Ledger

LAYERS = ('execution', 'direct_behavior', 'downstream_behavior', 'score', 'contribution')
#: The ledger files a catalog release is built from, relative to the policy directory.
LEDGER_PATTERNS = ('nodes/n-*.json', 'replicas/*/seed-*.json', 'curate/observations/n-*.json', 'curate/clusters/c-*.json')
STATUSES = {'not_measured', 'undetermined', 'supported', 'counterexample', 'mixed', 'not_applicable'}
#: Claim statuses that answer a question with evidence, whichever way it fell.
ANSWERED = frozenset({'supported', 'counterexample', 'mixed'})
DIRECTIONS = {'add', 'modify', 'remove', 'validate', 'combination', 'root', 'unknown'}
#: What an evidence revision covered until 2026-10-02, when candidate bundles were added.
LEGACY_INPUTS = ('node', 'replicas', 'code', 'parent', 'parent_replicas')
DEFAULTS = {
    'enabled': True, 'stage_boundary_review': True,
    'require_semantic_review': True, 'progress_review_interval_actions': 8,
    'stagnation_review_actions': 4, 'max_goal_dependency_depth': 4,
    'context_related_nodes': 24,
    'context_text_limit': 1200,
    # Design roles read requests with Objectives labelled; see anonymity.py.
    'anonymize_objectives': False,
    # A Research-in-Depth improve or ablation is planned and implemented in one request.
    'single_phase_implement': False,
    # Search Policy reads experiments as status rows and only window nodes whole.
    'compact_planning_context': False,
}


class LedgerChanged(ProtocolError):
    """The ledger changed while a release was built; retry, nothing was wrong with the review."""


def check_search_source(path: Path, policy: Path, search_seeds) -> None:
    """Share the Search-seed boundary between response binding and ingestion.

    A per-task scratch audit may carry its Search seed in its JSON filename.
    This exception applies only to that filename, after resolving symlinks;
    seed directories and replica records still require exact frozen-panel IDs.
    """
    path, policy = path.resolve(), policy.resolve()
    allowed = {f'seed-{seed}{suffix}' for seed in search_seeds for suffix in ('', '.json')}
    scratch_audit_name = (path.is_relative_to(policy / 'scratch') and path.suffix == '.json'
        and any(path.name.startswith(f'seed-{seed}-') for seed in search_seeds))
    parts = path.parts[:-1] if scratch_audit_name else path.parts
    for part in parts:
        if part.startswith('seed-') and part not in allowed:
            raise ProtocolError(
                'confirmation evidence is excluded from the research catalog: '
                f'{path.relative_to(policy.parent)} has unsupported seed component {part!r}')


def settings(policy: Path) -> dict[str, Any]:
    result = dict(DEFAULTS)
    repo = Path(policy).parents[2]
    result.update(read_json(repo / 'config' / 'research_settings.json', {}))
    result.update(read_json(Path(policy) / 'catalog/settings.json', {}))
    for key, value in result.items():
        if key not in DEFAULTS:
            raise ProtocolError(f'unknown research setting {key}')
        if isinstance(DEFAULTS[key], bool):
            if not isinstance(value, bool):
                raise ProtocolError(f'{key} must be boolean')
        elif isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ProtocolError(f'{key} must be a positive integer')
    return result


@contextlib.contextmanager
def publication_lock(policy: Path):
    """Share the campaign's existing lock without touching historical files.

    Campaign callers already hold this lock. The maintenance CLI takes it once,
    before reading the snapshot or publishing; direct Store callers must do so
    when sharing a live campaign. Opening an existing lock read-only suffices.
    """
    path = Path(policy) / '.lock'
    if path.exists():
        handle = path.open('rb')
    else:
        path = Path(policy) / 'catalog/.maintenance.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open('a+b')
    with handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


#: A new source no larger than this is identified by its content digest, so a
#: rewrite with the same content is no change. A larger new one (a log, a scratch
#: audit) is identified by size and modification time: re-reading hundreds of
#: gigabytes of finalized archives every round bought no provenance.
CONTENT_LIMIT = 1 << 20
#: Slack for timestamps another host wrote on a shared filesystem.
CLOCK_MARGIN_NS = 600 * 10**9
STAT_PREFIX = 'stat:'


def source_digest(path: Path, previous: str | None = None, since_ns: int | None = None) -> str:
    """A source's manifest digest, reading only what may have changed.

    A file not modified since the previous release scanned its sources keeps
    that release's digest. A modified file keeps the kind of digest it had, so
    a source once recorded by content is compared by content; a new one is
    hashed when small and fingerprinted by size and modification time when large.
    """
    stat = path.stat()
    if previous is not None and since_ns is not None and stat.st_mtime_ns < since_ns:
        return previous
    by_content = stat.st_size <= CONTENT_LIMIT if previous is None else not previous.startswith(STAT_PREFIX)
    return file_sha256(path) if by_content else f'{STAT_PREFIX}{stat.st_size}:{stat.st_mtime_ns}'


def excerpt(value: Any, limit: int = 1200) -> Any:
    if isinstance(value, str) and len(value) > limit:
        # One marker, shared with anonymity, which has to recognize a name this
        # cut through: see anonymity.TRUNCATION_MARK.
        return value[:limit] + anonymity.TRUNCATION_MARK
    if isinstance(value, dict):
        return {k: excerpt(v, limit) for k, v in value.items()}
    if isinstance(value, list):
        return [excerpt(v, limit) for v in value]
    return value


def profile(replica: Mapping[str, Any]) -> dict[str, Any]:
    oracle = replica.get('oracle_receipt') or {}
    resource = replica.get('resource_receipt') or {}
    return {
        'batch': oracle.get('suggestion_batch_size'), 'budget': oracle.get('budget_per_task'),
        'environment_lock_hash': replica.get('environment_lock_hash'),
        'tasks': sorted((replica.get('per_task_scores') or {}).keys()),
        **{k: resource.get(k) for k in ('task_timeout_seconds', 'node_timeout_seconds',
                                       'prepare_timeout_seconds', 'cpu_cores', 'memory_mb',
                                       'gpu_count', 'resource_enforcement')},
    }


def comparison(node: Mapping[str, Any], replicas: Mapping[str, Any],
               parent_replicas: Mapping[str, Any], search_seeds: list[int],
               minimum: float | None) -> dict[str, Any]:
    successful = {s: r for s, r in replicas.items() if r.get('execution_status') == 'ok'
                  and finite_float(r.get('macro_score')) is not None
                  and (r.get('oracle_receipt') or {}).get('compliant') is not False}
    parent_ok = {s: r for s, r in parent_replicas.items() if r.get('execution_status') == 'ok'
                 and finite_float(r.get('macro_score')) is not None
                 and (r.get('oracle_receipt') or {}).get('compliant') is not False}
    matched = sorted(set(successful) & set(parent_ok), key=int)
    compatible = [s for s in matched if profile(successful[s]) == profile(parent_ok[s])]
    deltas = {s: successful[s]['macro_score'] - parent_ok[s]['macro_score'] for s in compatible}
    expected = {str(s) for s in search_seeds}
    return {
        'baseline_type': 'code_parent' if node.get('parent_id') else 'no_parent',
        'parent_id': node.get('parent_id'), 'child_seeds': sorted(map(int, successful)),
        'parent_seeds': sorted(map(int, parent_ok)), 'matched_seeds': list(map(int, compatible)),
        'profile_mismatched_seeds': sorted(map(int, set(matched) - set(compatible))),
        'child_complete': bool(expected) and expected <= set(successful),
        'paired_complete': bool(expected) and expected <= set(compatible),
        'child_mean': statistics.fmean(r['macro_score'] for r in successful.values()) if successful else None,
        'parent_mean': statistics.fmean(r['macro_score'] for r in parent_ok.values()) if parent_ok else None,
        'by_seed': deltas, 'paired_mean_delta': statistics.fmean(deltas.values()) if deltas else None,
        'minimum_effect': minimum,
        'per_task_deltas': {
            s: {t: successful[s]['per_task_scores'][t] - parent_ok[s]['per_task_scores'][t]
                for t in successful[s].get('per_task_scores', {})
                if finite_float(successful[s]['per_task_scores'][t]) is not None
                and finite_float(parent_ok[s].get('per_task_scores', {}).get(t)) is not None}
            for s in compatible},
        'inference': 'descriptive paired results; no automatic causal or significance claim',
    }


def safe_boundary(snapshot: Mapping[str, Any]) -> bool:
    return (not snapshot.get('pending_anchor_selection') and not snapshot.get('slot_reservations')
            and (snapshot.get('active_plan') or {}).get('round', snapshot.get('round', 0)) <= snapshot.get('round', 0)
            and all(t.get('status') in TERMINAL_TICKET_STATES
                    for t in snapshot.get('tickets', {}).values()))


#: Catalog versions this process verified in full, by directory, with the file
#: signatures they had then.
_VERIFIED_RELEASES: dict[str, tuple[tuple[int, ...], ...]] = {}


def _file_signature(*paths: Path) -> tuple[tuple[int, ...], ...]:
    """Inode, size and timestamps: any replacement or rewrite changes them."""
    signature = []
    for path in paths:
        status = path.stat()
        signature.append((status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns))
    return tuple(signature)


def _handoff_sources(handoff: Mapping[str, Any]) -> list[str]:
    """The files a handoff's provenance cites."""
    provenance = handoff.get('source') or {}
    return [*provenance.get('files', []), *([provenance['path']] if provenance.get('path') else [])]


class CatalogStore:
    def __init__(self, policy: Path):
        self.policy = Path(policy).resolve()
        self.root = self.policy / 'catalog'
        #: When each release this store built began scanning its sources.
        self._scans: dict[str, int] = {}

    def version_dir(self, version: str) -> Path:
        """The directory holding one immutable catalog version."""
        return self.root / 'versions' / version

    def round_path(self, round_number: int) -> Path:
        """The catalog version pinned when a round closed."""
        return self.root / 'rounds' / f'round-{round_number:04d}.json'

    def current(self) -> dict[str, Any] | None:
        pointer = read_json(self.root / 'CURRENT.json')
        return self.load(pointer['version']) if pointer else None

    def scanned_since(self, version: str) -> int:
        """Before this instant a file a release recorded is known unchanged since its scan.

        A release records when it began reading sources; an older one, built and
        verified by reading every source, is bounded by its build time.
        """
        marker = read_json(self.root / 'versions' / version / 'COMPLETE.json') or {}
        if marker.get('sources_scanned_at_ns') is not None:
            started = int(marker['sources_scanned_at_ns'])
        else:
            started = int(dt.datetime.fromisoformat(marker['built_at']).timestamp() * 10**9)
        return started - CLOCK_MARGIN_NS

    def load(self, version: str) -> dict[str, Any]:
        if not version.startswith('v-') or len(version) != 26 or any(c not in '0123456789abcdef' for c in version[2:]):
            raise ProtocolError('invalid catalog version')
        directory = self.version_dir(version)
        files = (directory / 'catalog.json', directory / 'COMPLETE.json')
        # A published version is immutable: verify it in full once per process, and
        # again only if either file has been replaced or rewritten since. The
        # signature is taken before reading and must still hold after it.
        try:
            signature = _file_signature(*files)
        except OSError:
            signature = None
        release = read_json(files[0])
        marker = read_json(files[1])
        if not release or not marker:
            raise ProtocolError(f'catalog {version} is missing or incomplete')
        if signature is None or _file_signature(*files) != signature:
            signature = None
        if signature is None or _VERIFIED_RELEASES.get(str(directory)) != signature:
            if marker.get('sha256') != canonical_hash(release):
                raise ProtocolError(f'catalog {version} is missing or incomplete')
            self.validate(release)
            if signature is not None:
                _VERIFIED_RELEASES[str(directory)] = signature
        return release

    def _ledger_files(self) -> list[Path]:
        return [self.policy / 'snapshot.json', *(path for pattern in LEDGER_PATTERNS
                                                 for path in self.policy.glob(pattern))]

    def build(self, review: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Read the whole ledger, including failed nodes; infer no semantic equivalence."""
        scan_started = time.time_ns()
        # Check every parsed ledger source again at the end; a concurrent record
        # must cause a retry, never a release combining two source revisions.
        initial_paths = self._ledger_files()
        initial_hashes = {p: file_sha256(p) for p in initial_paths if p.is_file()}
        snapshot = read_json(self.policy / 'snapshot.json')
        if not snapshot:
            raise ProtocolError('catalog requires an existing campaign')
        previous = self.current()
        recorded = (previous or {}).get('source_manifest', {})
        since = self.scanned_since(previous['version']) if previous else None
        review = copy.deepcopy(dict(review or {}))
        if review:
            validate_payload('catalog_review', review, label='catalog review')
            if (review.get('base_version') not in (None, (previous or {}).get('version')) and
                not any(c['review_hash'] == canonical_hash(review) for c in (previous or {}).get('changes', []))):
                raise ProtocolError('catalog review targets a stale base version')
        nodes = {p.stem: read_json(p) for p in sorted((self.policy / 'nodes').glob('n-*.json'))}
        observations = {p.stem: read_json(p) for p in sorted((self.policy / 'curate/observations').glob('n-*.json'))}
        clusters = {p.stem: read_json(p) for p in sorted((self.policy / 'curate/clusters').glob('c-*.json'))}
        search = snapshot['settings']['search_seeds']
        ledger = Ledger(self.policy)
        replicas = {nid: ledger.replicas(nid, search) for nid in nodes}
        source_paths = self._ledger_files()
        # Source manifests contain search replicas only. Confirmation data never enters a catalog.
        source_paths = [p for p in source_paths if '/replicas/' not in str(p)
                        or p.stem in {f'seed-{seed}' for seed in search}]
        for nid in nodes:
            p = self.policy.parent / 'nodes' / nid / 'optimize.py'
            if p.exists():
                source_paths.extend(candidate_bundle.candidate_files(p))
            lock = self.policy.parent / 'nodes' / nid / 'requirements.lock'
            if lock.is_file():
                source_paths.append(lock)
                digest = file_sha256(lock)
                for replica in replicas[nid].values():
                    replica['environment_lock_hash'] = digest
        manifest = {}
        for p in sorted(set(source_paths)):
            relative = str(p.relative_to(self.policy.parent))
            manifest[relative] = source_digest(p, recorded.get(relative), since)
        for relative, expected in review.get('source_hashes', {}).items():
            path = run_file(self.policy.parent, relative)
            if path is None or file_sha256(path) != expected:
                raise ProtocolError('review source changed; reinterpret before applying the saved review: ' + relative)
        mechanisms = copy.deepcopy((previous or {}).get('mechanisms', {}))
        families = copy.deepcopy((previous or {}).get('families', {}))
        mappings = copy.deepcopy((previous or {}).get('mappings', {}))
        assignments = {nid: e['mechanism_ids'] for nid, e in (previous or {}).get('entries', {}).items()}
        for cid, cluster in clusters.items():
            fid = 'f-' + cid[2:]
            families.setdefault(fid, {'family_id': fid, 'name': cluster['stable_definition'],
                                      'principle': 'legacy grouping; may contain distinct principles',
                                      'parent_ids': [], 'status': 'needs_review'})
        for mechanism in review.get('mechanisms', []):
            mid = mechanism['mechanism_id']
            if not mid.startswith('m-') or not mechanism.get('reason') or not mechanism.get('source_nodes'):
                raise ProtocolError('a mechanism identity needs a stable ID, sources and a review reason')
            if set(mechanism['source_nodes']) - set(nodes):
                raise ProtocolError('mechanism cites unknown nodes')
            mechanisms[mid] = copy.deepcopy(mechanism)
        for family in review.get('families', []):
            if not family.get('reason'):
                raise ProtocolError('family reclassification requires a reason')
            families[family['family_id']] = copy.deepcopy(family)
        for nid, mids in review.get('assignments', {}).items():
            if nid not in nodes or not mids or set(mids) - set(mechanisms):
                raise ProtocolError('invalid reviewed mechanism assignment')
            assignments[nid] = list(mids)
        entries = {}
        # Each node's archived files, grouped once instead of rescanning the manifest per node.
        node_files: dict[str, dict[str, str]] = {}
        for path, digest in manifest.items():
            if path.startswith('nodes/') and path.count('/') >= 2:
                node_files.setdefault(path.split('/', 2)[1], {})[path] = digest
        from .hypotheses import catalog_membership
        hypothesis_ids = catalog_membership(snapshot['hypothesis_tree']) if 'hypothesis_tree' in snapshot else {}
        for nid, node in nodes.items():
            obs = observations.get(nid, {})
            intent = node['research_intent']
            analysis = node.get('activation_evidence') or {}
            original = f'policy/nodes/{nid}.json'
            override = review.get('interpretations', {}).get(nid, {})
            old = (previous or {}).get('entries', {}).get(nid, {})
            revision_inputs = {'node': manifest[original], 'replicas': replicas[nid],
                'code': manifest.get(f'nodes/{nid}/optimize.py'),
                'parent': manifest.get(f"policy/nodes/{node.get('parent_id')}.json"),
                'parent_replicas': replicas.get(node.get('parent_id'), {})}
            bundle_sources = {path: digest for path, digest in node_files.get(nid, {}).items()
                              if path != f'nodes/{nid}/optimize.py'}
            parent_id = str(node.get('parent_id'))
            parent_bundle = {path: digest for path, digest in node_files.get(parent_id, {}).items()
                             if path != f'nodes/{parent_id}/optimize.py'}
            if bundle_sources or parent_bundle:
                revision_inputs['candidate_bundle'] = bundle_sources
                revision_inputs['parent_bundle'] = parent_bundle
            evidence_revision = canonical_hash(revision_inputs)
            relevant = lambda paths: {k: v for k, v in paths.items() if
                k in {original, f"policy/nodes/{node.get('parent_id')}.json"} or
                k.startswith(f'nodes/{nid}/') or k.startswith(f"nodes/{node.get('parent_id')}/") or
                k.startswith(f'policy/replicas/{nid}/') or k.startswith(f"policy/replicas/{node.get('parent_id')}/")}
            changed = bool(old and (old.get('evidence_revision') != evidence_revision if old.get('evidence_revision') else
                                   relevant((previous or {}).get('source_manifest', {})) != relevant(manifest)))
            # The inputs an interpretation read, one digest each. An input its
            # record lacks was added to the formula later and is taken as read:
            # a new formula is not new evidence.
            inputs = {key: canonical_hash(value) for key, value in
                      {'candidate_bundle': {}, 'parent_bundle': {}, **revision_inputs}.items()}
            read = old.get('interpretation_inputs')
            if not old or nid in review.get('interpretations', {}):
                read = inputs
            elif read is not None:
                read = {key: read.get(key, digest) for key, digest in inputs.items()}
            elif old.get('interpretation_evidence_revision', old.get('evidence_revision')) in {
                    evidence_revision, canonical_hash({key: revision_inputs[key] for key in LEGACY_INPUTS})}:
                # Recorded before input-level records: it read exactly what a
                # revision covered then, and that is unchanged.
                read = inputs
            stale = read != inputs if read is not None else changed or old.get('interpretation_stale', False)
            if not override and old:
                override = {k: copy.deepcopy(old[k]) for k in ('direction', 'claims', 'falsifier_layers',
                            'interpretation_status', 'contribution', 'conditions', 'open_questions', 'revisions') if k in old}
            if not override and analysis.get('evidence_interpretation') and not stale:
                override = copy.deepcopy(analysis['evidence_interpretation'])
            mids = assignments.get(nid) or intent.get('mechanism_ids')
            if not mids:
                mid = 'm-' + nid[2:]
                mids = [mid]
            for mid in mids:
                mechanisms.setdefault(mid, {'mechanism_id': mid, 'name': excerpt(intent.get('mechanism', nid), 220),
                    'principle': excerpt(intent.get('mechanism', ''), 700), 'aliases': [],
                    'conditions': intent.get('applicability_conditions', []),
                    'variants': [{'node_id': nid, 'description': excerpt(intent.get('implementation_change', ''), 700)}],
                    'source_nodes': [nid], 'family_ids': ['f-' + obs['cluster_id'][2:]] if obs.get('cluster_id') else [],
                    'status': 'needs_review', 'reason': 'provisional identity anchored to source node; no equivalence inferred'})
                if mid == 'm-' + nid[2:] and mechanisms[mid].get('status') == 'needs_review':
                    # Add provenance fields to early provisional catalog versions
                    # without replacing a reviewer's identity or interpretation.
                    mechanisms[mid].setdefault('conditions', intent.get('applicability_conditions', []))
                    mechanisms[mid].setdefault('variants', [{'node_id': nid,
                        'description': excerpt(intent.get('implementation_change', ''), 700)}])
            for mid in mids:
                aliases = mechanisms[mid].setdefault('aliases', [])
                for alias in (intent.get('mechanism_signature'), node.get('mechanism_signature')):
                    if alias and alias not in aliases:
                        aliases.append(alias)
            claims = {layer: {'status': 'undetermined' if layer != 'downstream_behavior' else 'not_measured',
                             'prediction': '', 'observed': '', 'baseline_type': 'unspecified',
                             'sources': [original], 'reason': 'requires semantic interpretation of original evidence'}
                      for layer in LAYERS}
            registered_minimum = (intent.get('expected_score_effect') or {}).get('minimum_mean_effect')
            score = comparison(node, replicas[nid], replicas.get(node.get('parent_id'), {}), search,
                registered_minimum if registered_minimum is not None else
                snapshot['settings'].get('minimum_mean_effect_by_stage', {}).get(node['stage']))
            score['threshold_source'] = 'original_intent' if registered_minimum is not None else 'snapshot_fallback_missing_original_threshold'
            claims['score'] = {'status': 'supported' if score['paired_complete'] else 'undetermined',
                'prediction': intent.get('expected_score_effect', {}),
                'observed': 'See numeric score record; supported means measured comparison, not predicted gain.',
                'baseline_type': score['baseline_type'], 'sources': [original],
                'reason': 'deterministically reconstructed from successful profile-matched search replicas'}
            claims.update(copy.deepcopy(override.get('claims', {})))
            for claim in claims.values():
                claim.setdefault('sources', [original])
            entries[nid] = {
                'node_id': nid, 'parent_id': node.get('parent_id'), 'lineage_id': node['lineage_id'],
                'stage': node['stage'], 'original_round': obs.get('round'),
                **({'hypothesis_ids': sorted(hypothesis_ids.get(nid, []))} if 'hypothesis_tree' in snapshot else {}),
                'recorded_at': obs.get('recorded_at', node.get('created_at')),
                'source_hash': manifest[original], 'mechanism_ids': mids,
                'evidence_revision': evidence_revision,
                'interpretation_evidence_revision': (evidence_revision if nid in review.get('interpretations', {}) else
                    old.get('interpretation_evidence_revision', old.get('evidence_revision', evidence_revision))),
                'interpretation_inputs': read, 'interpretation_stale': stale,
                'direction': override.get('direction', intent.get('direction', 'root' if not node.get('parent_id') else 'unknown')),
                'variant': {'code_hash': node.get('code_hash'), 'source': f'nodes/{nid}/optimize.py',
                            'source_sha256': manifest.get(f'nodes/{nid}/optimize.py'),
                            'candidate_directory': f'nodes/{nid}', 'bundle_sources': bundle_sources},
                'original': {'node': original, 'observation': f'policy/curate/observations/{nid}.json' if obs else None,
                    'cluster_id': obs.get('cluster_id'), 'signature': intent.get('mechanism_signature'),
                    'mechanism_result': obs.get('mechanism_result', node.get('mechanism_result')),
                    'falsifier_status': obs.get('falsifier_status', analysis.get('falsifier_status')),
                    'observation_eligibility': obs.get('anchor_eligibility'),
                    'observation_scores': obs.get('replica_scores', {})},
                'latest': {'mechanism_result': node.get('mechanism_result'),
                           'anchor_eligibility': node.get('anchor_eligibility'),
                           'execution_status': node.get('execution_status')},
                'claims': claims, 'score': score,
                'profiles': {s: profile(r) for s, r in replicas[nid].items()},
                'conditions': override.get('conditions', analysis.get('applicability_conditions') or intent.get('applicability_conditions', [])),
                'falsifier': intent.get('falsifier'), 'falsifier_layers': override.get('falsifier_layers', []),
                'measurements': excerpt(analysis.get('observable_measurements', []), 600),
                'registered_observables': excerpt(intent.get('activation_observables', []), 600),
                'finding': excerpt(analysis.get('finding_summary', {}), 900),
                'contribution': override.get('contribution', {'conclusion': 'unresolved', 'target_mechanism_ids': [],
                    'composition': [], 'required_conditions': [], 'reason': 'not inferred from activation or score alone'}),
                'open_questions': override.get('open_questions', []),
                # Explicit Curate revisions of this node's original Analyze claims.
                'revisions': copy.deepcopy((old if nid in review.get('interpretations', {}) else override).get('revisions', [])),
                'interpretation_status': 'needs_review' if stale else override.get('interpretation_status', 'needs_review'),
                'interpretation_revision': (canonical_hash(override) if nid in review.get('interpretations', {})
                    else old.get('interpretation_revision', canonical_hash(override))),
                'gaps': ([] if obs else ['no original observation']) +
                        (['sources changed since previous interpretation; semantic review required'] if stale else []) +
                        ([] if score['paired_complete'] or not node.get('parent_id') else ['incomplete matched Parent panel']),
            }
        knowledge.apply_revisions(entries, review, canonical_hash(review) if review else None)
        current_mappings = {}
        for nid, entry in entries.items():
            for alias in [nid, entry['original'].get('signature'), entry['original'].get('cluster_id'),
                          nodes[nid].get('research_intent', {}).get('mechanism')]:
                if alias:
                    current_mappings[alias] = sorted(set(current_mappings.get(alias, [])) | set(entry['mechanism_ids']))
        mappings.update(current_mappings)
        identity_aliases = {}
        for mid, mechanism in mechanisms.items():
            for alias in mechanism.get('aliases', []):
                identity_aliases.setdefault(alias, set()).add(mid)
        for alias, mids in identity_aliases.items():
            mappings.setdefault(alias, sorted(mids))
        # Explicit merge/split mappings retain old IDs as resolvable aliases.
        for alias, targets in review.get('mappings', {}).items():
            if not targets or set(targets) - set(mechanisms):
                raise ProtocolError('mapping target does not exist')
            mappings[alias] = sorted(set(targets))
        promotions = [{'lineage_id': lid, **h} for lid, lineage in snapshot.get('lineages', {}).items()
                      for h in lineage.get('anchor_history', []) if h.get('promoted')]
        statistics_ = {
            'nodes': len(entries), 'observations': len(observations), 'legacy_clusters': len(clusters),
            'unclassified_observations': sum(not o.get('cluster_id') for o in observations.values()),
            'observation_candidates': sum(o.get('anchor_eligibility') == 'candidate' for o in observations.values()),
            'latest_node_candidates': sum(n.get('anchor_eligibility') == 'candidate' for n in nodes.values()),
            'initial_anchor_assignments': sum(h.get('source') == 'discovery_screen' for h in promotions),
            'actual_anchor_changes': sum(h.get('source') != 'discovery_screen' for h in promotions),
            'complete_nodes': sum(e['score']['child_complete'] for e in entries.values()),
            'complete_parent_pairs': sum(e['score']['paired_complete'] for e in entries.values()),
            'reviewed_entries': sum(e['interpretation_status'] == 'reviewed' for e in entries.values()),
            'interpreted_contributions': sum(e['contribution']['conclusion'] != 'unresolved' for e in entries.values()),
            'executed_interventions': sum(e['direction'] not in {'root', 'unknown'} and e['claims']['execution']['status'] == 'supported' for e in entries.values()),
            'interventions_by_direction': {d: sum(e['direction'] == d for e in entries.values()) for d in sorted(DIRECTIONS)},
            'direction_count_basis': 'registered or reviewed intervention; execution requires a separate evidence claim',
        }
        changes = copy.deepcopy((previous or {}).get('changes', []))
        if review:
            change = {'review_hash': canonical_hash(review), 'reason': review.get('reason'),
                      'previous_version': (previous or {}).get('version'), 'mapping': review.get('mappings', {}),
                      'assignments': review.get('assignments', {})}
            if not change['reason']:
                raise ProtocolError('catalog review requires a reason')
            if not any(c['review_hash'] == change['review_hash'] for c in changes):
                changes.append(change)
        release = {'schema_version': 1, 'source_manifest': manifest,
            'evidence_cutoff': {'sequence': snapshot.get('sequence'), 'round': snapshot['round'],
                                'stage': snapshot['stage'], 'updated_at': snapshot.get('updated_at')},
            'entries': entries, 'mechanisms': mechanisms, 'families': families, 'mappings': mappings,
            'statistics': statistics_, 'promotions': promotions, 'changes': changes,
            'handoffs': copy.deepcopy((previous or {}).get('handoffs', {})),
            'retained_compositions': copy.deepcopy((previous or {}).get('retained_compositions', {}))}
        release['retained_compositions'].update(review.get('retained_compositions', {}))
        release['handoffs'].update(review.get('handoffs', {}))
        maintenance.enrich(release, previous, review, snapshot)
        # Link each registered implementation after resolving merges/splits, so
        # the first build and a retry contain the same canonical variant set.
        for nid, entry in entries.items():
            intent = nodes[nid].get('research_intent') or {}
            for mid in entry['mechanism_ids']:
                variants = mechanisms[mid].setdefault('variants', [])
                if not any(variant.get('node_id') == nid for variant in variants):
                    variants.append({'variant_id': 'var-' + nid[2:] + '-' + mid[2:], 'node_id': nid,
                        'direction': entry['direction'],
                        'description': excerpt((intent.get('catalog_selection') or {}).get('variant_description') or
                                               intent.get('implementation_change') or 'Registered source implementation; semantic details need review.', 700),
                        'sources': [entry['original']['node']] +
                                   ([entry['variant']['source']] if entry['variant']['source'] in manifest else []),
                        'parameters': {'archived_source_available': entry['variant']['source'] in manifest}})
        # Every scientific source, including an audit or log outside the core
        # ledger, is part of the immutable provenance manifest.
        scientific_sources = [source for entry in entries.values() for claim in entry['claims'].values()
                              for source in claim.get('sources', [])]
        scientific_sources.extend(maintenance.sources(release))
        for handoff in release['handoffs'].values():
            scientific_sources.extend(_handoff_sources(handoff))
        for source in scientific_sources:
            relative = source.split('#', 1)[0]
            path = run_file(self.policy.parent, relative)
            if path is None:
                raise ProtocolError(f'missing or external catalog source {source}')
            check_search_source(path, self.policy, search)
            if relative not in manifest:
                manifest[relative] = source_digest(path, recorded.get(relative), since)
        for path, digest in initial_hashes.items():
            if not path.is_file() or file_sha256(path) != digest:
                raise LedgerChanged('ledger changed during catalog build; retry at a safe boundary')
        if set(self._ledger_files()) != set(initial_paths):
            raise LedgerChanged('ledger file set changed during catalog build; retry at a safe boundary')
        release['version'] = 'v-' + canonical_hash(release)[:24]
        self.validate(release)
        self._scans[release['version']] = scan_started
        return release

    def validate(self, release: Mapping[str, Any]) -> None:
        if release['version'] != 'v-' + canonical_hash({k: v for k, v in release.items() if k != 'version'})[:24]:
            raise ProtocolError('catalog content identity mismatch')
        entries, mechanisms = release['entries'], release['mechanisms']
        maintenance.validate(release)
        for nid, entry in entries.items():
            if nid != entry['node_id'] or set(entry['mechanism_ids']) - set(mechanisms):
                raise ProtocolError('unresolvable node mechanism')
            if entry['direction'] not in DIRECTIONS:
                raise ProtocolError('unknown intervention direction')
            for layer in LAYERS:
                claim = entry['claims'][layer]
                if claim['status'] not in STATUSES or not claim.get('sources') or not claim.get('reason'):
                    raise ProtocolError(f'{nid}: unsourced or invalid {layer} interpretation')
                for source in claim['sources']:
                    if source.split('#', 1)[0] not in release['source_manifest']:
                        raise ProtocolError(f'{nid}: missing claim source {source}')
            contribution = entry['contribution']
            if contribution.get('conclusion') not in {'unresolved', 'positive', 'negative', 'no_material_effect', 'interaction'}:
                raise ProtocolError('unknown contribution conclusion')
            # A target is a reference, like every other mechanism reference in a
            # release: a registered signature and a retained merge or split ID
            # both resolve through the mappings, and maintenance.enrich reads
            # them that way. Resolve here too, or a reference the rest of the
            # release resolves would block the build that archived it. A target
            # resolving to nothing is unknown; a split one stays admissible and
            # enrich flags it with target_identity_unresolved for review.
            if any(not resolve_reference(release, ref) for ref in contribution.get('target_mechanism_ids', [])):
                raise ProtocolError('unknown contribution target')
            if contribution.get('conclusion') != 'unresolved' and not entry['score']['paired_complete'] and not entry.get('interpretation_stale'):
                raise ProtocolError('incomplete comparison cannot establish contribution')
            if contribution.get('conclusion') != 'unresolved' and (not contribution.get('target_mechanism_ids') or not contribution.get('reason')):
                raise ProtocolError('contribution needs an explicit target and a sourced interpretation')
            if contribution.get('conclusion') != 'unresolved' and not entry.get('interpretation_stale'):
                if entry['claims']['execution']['status'] != 'supported':
                    raise ProtocolError('contribution requires supported execution of the intervention')
                if entry['claims']['contribution']['status'] not in ANSWERED:
                    raise ProtocolError('contribution requires a sourced claim at the contribution layer')
        if release['statistics']['nodes'] != len(entries):
            raise ProtocolError('catalog coverage count mismatch')
        for targets in release['mappings'].values():
            if set(targets) - set(mechanisms):
                raise ProtocolError('dangling historical alias')
        for alias in release['mappings']:
            resolve_reference(release, alias)
        for nid, mids in release.get('retained_compositions', {}).items():
            if nid not in entries or set(mids) - set(mechanisms):
                raise ProtocolError('unresolvable retained mechanism composition')
        for handoff in release.get('handoffs', {}).values():
            if set(handoff.get('source_node_ids', [])) - set(entries):
                raise ProtocolError('handoff cites unknown nodes')
            if any(source.split('#', 1)[0] not in release['source_manifest'] for source in _handoff_sources(handoff)):
                raise ProtocolError('handoff source is absent from the provenance manifest')
        for mechanism in mechanisms.values():
            if set(mechanism.get('family_ids', [])) - set(release['families']):
                raise ProtocolError('unknown family')
        visiting, done = set(), set()
        def visit(fid):
            if fid in visiting:
                raise ProtocolError('family hierarchy cycle')
            if fid in done:
                return
            if fid not in release['families']:
                raise ProtocolError('unknown parent family')
            visiting.add(fid)
            for parent in release['families'][fid].get('parent_ids', []):
                visit(parent)
            visiting.remove(fid)
            done.add(fid)
        for fid in release['families']:
            visit(fid)

    def stage(self, release: Mapping[str, Any]) -> str:
        self.validate(release)
        version = release['version']
        directory = self.version_dir(version)
        if (directory / 'COMPLETE.json').exists():
            self.load(version)
            return version
        write_json(directory / 'catalog.json', release)
        marker = {'sha256': canonical_hash(release), 'built_at': utc_now()}
        if version in self._scans:
            marker['sources_scanned_at_ns'] = self._scans[version]
        write_json(directory / 'COMPLETE.json', marker)
        return version

    def publish(self, version: str, *, rollback: bool = False) -> dict[str, Any]:
        release = self.load(version)
        snapshot = read_json(self.policy / 'snapshot.json')
        if not safe_boundary(snapshot):
            raise ProtocolError('catalog switch requires a safe round boundary; staged version retained')
        if not rollback:
            # Only a source touched since this release scanned it can differ from
            # what it recorded; everything else is checked for existence alone.
            since = self.scanned_since(version)
            for relative, digest in release['source_manifest'].items():
                path = self.policy.parent / relative
                if not path.is_file():
                    raise ProtocolError('catalog sources changed after build; rebuild before publishing')
                if path.stat().st_mtime_ns >= since and source_digest(path, digest) != digest:
                    raise ProtocolError('catalog sources changed after build; rebuild before publishing')
        old = read_json(self.root / 'CURRENT.json', {})
        pointer = {'version': version, 'previous_version': old.get('version'), 'published_at': utc_now(), 'rollback': rollback}
        if old.get('version') != version:
            write_json(self.root / 'publications' / (canonical_hash(pointer) + '.json'), pointer)
            write_json(self.root / 'CURRENT.json', pointer)
        return pointer

    def resolve(self, reference: str, version: str | None = None) -> list[str]:
        release = self.load(version) if version else self.current()
        if not release:
            return []
        return resolve_reference(release, reference)


def contribution_status(release: Mapping[str, Any], mechanism_id: str, anchor_id: str,
                        expected_profile: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return reusable evidence and explicit conditional mismatches, never a name match."""
    resolved = resolve_reference(release, mechanism_id)
    if len(resolved) != 1:
        return {'mechanism_id': mechanism_id, 'anchor_id': anchor_id, 'evidence': [],
                'needs_evidence': True, 'identity_gap': 'Select one concrete mechanism after resolving this missing or split reference.'}
    target = resolved[0]
    compositions = release.get('retained_compositions', {})
    anchor = release['entries'].get(anchor_id, {})
    anchor_stack = compositions.get(anchor_id)
    evidence = []
    for entry in release['entries'].values():
        claim = entry['contribution']
        target_sets = [resolve_reference(release, ref) for ref in claim.get('target_mechanism_ids', [])]
        if not any(target in mids for mids in target_sets):
            continue
        reasons = []
        if anchor_stack is None:
            reasons.append('Anchor composition is unreviewed; inspect retained components first')
        if entry['claims']['execution']['status'] != 'supported':
            reasons.append('execution of the registered intervention is not established')
        if entry['claims']['contribution']['status'] not in ANSWERED:
            reasons.append('no supported interpretation at the contribution layer')
        if claim.get('conclusion') == 'interaction' or len(claim.get('target_mechanism_ids', [])) > 1:
            reasons.append('joint intervention evidence does not isolate this component contribution')
        if entry.get('interpretation_stale'):
            reasons.append('interpretation predates updated node or Parent evidence; review required')
        if any(len(mids) != 1 for mids in target_sets):
            reasons.append('historical contribution target was split; component attribution needs review')
        if not entry['score']['paired_complete']:
            reasons.append('incomplete successful profile-matched Parent seeds')
        if claim.get('conclusion') == 'unresolved':
            reasons.append('scientific contribution unresolved')
        parent_id = entry['parent_id']
        if parent_id != anchor_id:
            previous_stack = compositions.get(parent_id)
            if not anchor_stack or not previous_stack or set(anchor_stack) != set(previous_stack):
                reasons.append('Parent mechanism composition differs or is unreviewed')
            elif release['entries'].get(parent_id, {}).get('variant', {}).get('code_hash') != anchor.get('variant', {}).get('code_hash'):
                # Equal identities do not establish equivalence of implementation
                # variants or interactions in a changed combination.
                reasons.append('same mechanism identities but changed implementation variants require review')
        profiles = list(entry['profiles'].values())
        target_profiles = [expected_profile] if expected_profile else list(anchor.get('profiles', {}).values())
        if not profiles or not target_profiles or any(p not in target_profiles for p in profiles):
            reasons.append('evaluation profile differs or is unknown')
        if claim.get('required_conditions') and not set(claim['required_conditions']) <= set(anchor.get('conditions', [])):
            reasons.append('required applicability conditions are not established on Anchor')
        evidence.append({'node_id': entry['node_id'], 'direction': entry['direction'],
                         'original_round': entry['original_round'], 'conclusion': claim.get('conclusion'),
                         'applicable': not reasons, 'mismatches': reasons})
    return {'mechanism_id': mechanism_id, 'anchor_id': anchor_id, 'evidence': evidence,
            'needs_evidence': not any(e['applicable'] for e in evidence)}


def answered_contribution(release: Mapping[str, Any], parent_id: str, mechanism_ids) -> list[str]:
    """Nodes whose applicable evidence already answers every target's contribution on this Parent.

    Empty when any target still lacks applicable evidence, so a probe of that
    gap is never refused; missing evidence stays undetermined, not answered.
    """
    answered = set()
    for mechanism_id in mechanism_ids:
        applicable = [e['node_id'] for e in contribution_status(release, mechanism_id, parent_id)['evidence']
                      if e['applicable']]
        if not applicable:
            return []
        answered.update(applicable)
    return sorted(answered)


def check_revisit(release: Mapping[str, Any], ticket: Mapping[str, Any], intent: Mapping[str, Any]) -> None:
    targets = {mid for reference in (intent.get('mechanism_ids') or ticket.get('mechanism_ids') or [])
               for mid in resolve_reference(release, reference)}
    if not targets:
        return
    previous = [e for e in release['entries'].values() if targets.intersection(e['mechanism_ids'])
                and e['parent_id'] == ticket.get('parent_node_id')
                and any(c['status'] == 'counterexample' for c in e['claims'].values())]
    if previous and not intent.get('revisit_rationale'):
        raise ProtocolError('this specific mechanism has a counterexample on the same Parent; explain changed conditions, a new test or deliberate validation')
