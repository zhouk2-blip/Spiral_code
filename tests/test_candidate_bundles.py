"""Complete Candidate identity, model provenance and real offline dependency changes."""
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from src.evaluator import candidate_bundle as bundle
from src.evaluator.candidate_execution import CandidatePolicyViolation, CandidateProgram, LocalSubprocessAdapter, ObjectiveSessionRequest, validate_candidate_program
from src.evaluator.prepared_artifact import PreparedArtifactSpec, PreparedArtifactStore
from src.candidate import candidate_asset, candidate_environment, candidate_snapshot, wheelhouse
from src.protocol import graph_policy
from gitpush import node_archive
from src.protocol.policy_core import ProtocolError, read_json, write_json
from src.protocol.policy_core.evidence import compute_code_hash
from src.protocol.policy_core import evidence, publication
from tests import fixtures, test_publication, test_research_handoffs


class CandidateBundleTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'optimize.py'
        self.source.write_text('from external.model import value\n')

    def external(self, value=1):
        directory = self.root / 'external'
        directory.mkdir(exist_ok=True)
        (directory / '__init__.py').write_text('')
        (directory / 'model.py').write_text(f'value = {value}\n')

    def model_asset(self):
        data = b'synthetic test model'
        asset = {'name': 'surrogate', 'filename': 'model.ckpt', 'sha256': hashlib.sha256(data).hexdigest(),
                 'size': len(data), 'source': 'https://example.invalid/models/v1/model.ckpt',
                 'revision': 'v1', 'license': 'Synthetic test fixture',
                 'training_data': 'Synthetic unit-test fixture without scoring observations.',
                 'purpose': 'Exercise asset loading, not scientific model quality.', 'benchmark_labels': False}
        write_json(self.root / 'assets.json', {'schema_version': 1, 'assets': [asset]})
        cache = self.root / 'model-cache'
        path = bundle.asset_path(cache, asset)
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        path.chmod(0o444)
        return cache, path, asset

    def test_legacy_identity_and_external_edits(self):
        self.assertEqual(bundle.code_hash(self.source, b'lock'), compute_code_hash(self.source.read_bytes(), b'lock'))
        self.external()
        first = bundle.code_hash(self.source, b'lock')
        self.external(2)
        self.assertNotEqual(first, bundle.code_hash(self.source, b'lock'))
        cache = self.root / 'external/__pycache__'
        cache.mkdir()
        (cache / 'model.pyc').write_bytes(b'ephemeral')
        second = bundle.code_hash(self.source, b'lock')
        (cache / 'model.pyc').write_bytes(b'changed')
        self.assertEqual(second, bundle.code_hash(self.source, b'lock'))

    def test_symlinks_and_unregistered_weights_are_rejected(self):
        self.external()
        (self.root / 'external/link.py').symlink_to(self.source)
        with self.assertRaisesRegex(bundle.CandidateBundleError, 'regular'):
            bundle.manifest(self.source)
        (self.root / 'external/link.py').unlink()
        (self.root / 'external/model.pt').write_bytes(b'checkpoint')
        with self.assertRaisesRegex(bundle.CandidateBundleError, 'register model weights'):
            bundle.manifest(self.source)

    def test_external_sources_get_oracle_policy_checks(self):
        self.external()
        model = self.root / 'external/model.py'
        for forbidden in ('import poli\n', 'target = "sitagliptin_mpo"\n', 'path = "evaluate.py"\n',
                          'target = "osimetrinib_mpo"\n', 'target = "amlodipine_mpo"\n'):
            model.write_text(forbidden)
            with self.assertRaises(CandidatePolicyViolation):
                validate_candidate_program(CandidateProgram(self.source, Path(sys.executable)), None)

    def test_invalid_entrypoint_encoding_is_a_candidate_policy_failure(self):
        self.source.write_bytes(b'\xff\xfe')
        with self.assertRaises(CandidatePolicyViolation):
            validate_candidate_program(CandidateProgram(self.source, Path(sys.executable)), None)

    def test_model_stage_gate_provenance_and_content_integrity(self):
        cache, path, asset = self.model_asset()
        with self.assertRaisesRegex(bundle.CandidateBundleError, 'Research in Depth'):
            bundle.verify_assets(self.source, cache, allowed=False)
        self.assertEqual(bundle.verify_assets(self.source, cache, allowed=True)['surrogate'], str(path))
        path.chmod(0o644)
        with self.assertRaisesRegex(bundle.CandidateBundleError, 'read-only'):
            bundle.verify_assets(self.source, cache, allowed=True)
        path.write_bytes(b'tampered')
        path.chmod(0o444)
        with self.assertRaisesRegex(bundle.CandidateBundleError, 'hash mismatch'):
            bundle.verify_assets(self.source, cache, allowed=True)
        for key, value in [('benchmark_labels', True), ('training_data', 'unknown'), ('revision', 'latest')]:
            write_json(self.root / 'assets.json', {'schema_version': 1, 'assets': [{**asset, key: value}]})
            with self.assertRaises(bundle.CandidateBundleError):
                bundle.read_assets(self.source)

    def test_an_asset_is_hashed_once_per_process_until_its_inode_changes(self):
        cache, path, _asset = self.model_asset()
        bundle._VERIFIED_ASSETS.clear()
        self.addCleanup(bundle._VERIFIED_ASSETS.clear)
        with patch.object(bundle, 'file_digest', wraps=bundle.file_digest) as digest:
            # Changed within the last second: not yet trusted by fingerprint.
            bundle.verify_assets(self.source, cache, allowed=True)
            bundle.verify_assets(self.source, cache, allowed=True)
            self.assertEqual(digest.call_count, 2, 'a just-written asset is hashed every time')
        later = time.time_ns() + 5_000_000_000
        with patch.object(bundle, 'file_digest', wraps=bundle.file_digest) as digest, \
                patch.object(bundle.time, 'time_ns', return_value=later):
            bundle.verify_assets(self.source, cache, allowed=True)
            bundle.verify_assets(self.source, cache, allowed=True)
            self.assertEqual(digest.call_count, 1, 'an unchanged asset is not hashed again')
            path.chmod(0o644)
            path.write_bytes(b'x' * path.stat().st_size)  # same size, different content
            path.chmod(0o444)
            with self.assertRaisesRegex(bundle.CandidateBundleError, 'hash mismatch'):
                bundle.verify_assets(self.source, cache, allowed=True)
            self.assertEqual(digest.call_count, 2, 'a rewritten asset is hashed again')

    def test_external_changes_invalidate_preparation_cache(self):
        self.external()
        data = self.root / 'data.json'
        data.write_text('{}')
        lock = self.root / 'lock'
        lock.write_text('package==1')
        spec = PreparedArtifactSpec(self.source, data, lock, [], 'cpu')
        store = PreparedArtifactStore(self.root / 'prepared')
        calls = []
        def prepare(path):
            calls.append(path)
            (path / 'model.json').write_text('{"prepared":true}')
        first = store.materialize(spec, prepare)
        self.assertEqual(first.artifact_id, store.materialize(spec, prepare).artifact_id)
        self.external(2)
        self.assertNotEqual(first.artifact_id, store.materialize(spec, prepare).artifact_id)
        self.assertEqual(len(calls), 2)

    def test_checkpoint_selection_invalidates_preparation_cache(self):
        cache, path, asset = self.model_asset()
        data = self.root / 'data.json'
        data.write_text('{}')
        lock = self.root / 'lock'
        lock.write_text('package==1')
        spec = PreparedArtifactSpec(self.source, data, lock, [], 'cpu')
        store = PreparedArtifactStore(self.root / 'prepared')
        calls = []
        def prepare(directory):
            calls.append(directory)
            (directory / 'model.json').write_text('{"prepared":true}')
        first = store.materialize(spec, prepare)
        self.assertEqual(first.artifact_id, store.materialize(spec, prepare).artifact_id)
        asset['sha256'] = hashlib.sha256(b'new synthetic checkpoint').hexdigest()
        asset['revision'] = 'v2'
        write_json(self.root / 'assets.json', {'schema_version': 1, 'assets': [asset]})
        self.assertNotEqual(first.artifact_id, store.materialize(spec, prepare).artifact_id)
        self.assertEqual(len(calls), 2)

    def test_model_download_is_atomic_and_checks_hash_size_and_redirect(self):
        _, _, asset = self.model_asset()
        cache = self.root / 'download-cache'
        target = bundle.asset_path(cache, asset)
        def response(data, url=asset['source']):
            stream = io.BytesIO(data)
            stream.geturl = lambda: url
            return stream
        for data, url, limit in [
            (b'wrong model', asset['source'], 100),
            (b'synthetic test model', 'http://example.invalid/model.ckpt', 100),
            (b'synthetic test model', asset['source'], 2),
        ]:
            with patch.object(candidate_asset.urllib.request, 'urlopen', return_value=response(data, url)):
                with self.assertRaises(ValueError):
                    candidate_asset.fetch(dict(asset), cache, max_bytes=limit)
            self.assertFalse(target.exists())
            self.assertFalse(list(target.parent.glob('.download-*')))
        with patch.object(candidate_asset.urllib.request, 'urlopen', return_value=response(b'synthetic test model')):
            self.assertEqual(candidate_asset.fetch(dict(asset), cache), target)
        self.assertFalse(target.stat().st_mode & 0o222)
        with patch.object(candidate_asset.urllib.request, 'urlopen') as download:
            selected = {**asset, 'size': 0}
            candidate_asset.fetch(selected, cache)
            self.assertEqual(selected['size'], target.stat().st_size)
            download.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'size'):
            candidate_asset.fetch({**asset, 'size': 99}, cache)

    def test_confirmation_uses_the_nominated_frozen_model(self):
        cache, _, _ = self.model_asset()
        staging = self.root / 'runs/staging'
        staging.mkdir(parents=True)
        (staging / 'requirements.lock').write_text('package==1\n')
        candidate_snapshot.seal(self.root, 'confirmation', cache)
        candidate_snapshot.seal(self.root, 'confirmation', cache)

    def test_changed_declaration_requires_resync_before_sealing(self):
        staging = self.root / 'runs/staging'
        staging.mkdir(parents=True)
        lock = staging / 'requirements.lock'
        lock.write_text('package==1\n')
        declaration = self.root / 'requirements.in'
        declaration.write_text('package\n')
        candidate_environment.record_ready(self.root)
        declaration.write_text('new-package\n')
        with self.assertRaisesRegex(ValueError, 'sync dependencies first'):
            candidate_snapshot.seal(self.root, 'research_in_depth', self.root / 'cache')

    def test_complete_package_inheritance_and_tamper_detection(self):
        self.external()
        self.model_asset()
        (self.root / 'requirements.in').write_text('model-package>=1\n')
        (self.root / 'requirements.lock').write_text('model-package==1\n')
        write_json(self.root / 'result.json', {'code_hash': bundle.code_hash(self.source, b'model-package==1\n')})
        child = self.root / 'child'
        child.mkdir()
        (child / 'README.md').write_text('current framework')
        node_archive.inherit(self.root, child)
        for relative in ['optimize.py', 'external/model.py', 'assets.json', 'requirements.in']:
            self.assertEqual((child / relative).read_bytes(), (self.root / relative).read_bytes())
        self.assertEqual((child / 'README.md').read_text(), 'current framework')
        self.external(3)
        with self.assertRaisesRegex(ValueError, 'code hash'):
            node_archive.inherit(self.root, child)

    def test_source_or_asset_changes_between_replicas_are_rejected(self):
        self.external()
        staging = self.root / 'runs/staging'
        staging.mkdir(parents=True)
        (staging / 'requirements.lock').write_text('package==1\n')
        candidate_snapshot.seal(self.root, 'research_in_depth', self.root / 'cache')
        candidate_snapshot.seal(self.root, 'research_in_depth', self.root / 'cache')
        self.external(2)
        with self.assertRaisesRegex(ValueError, 'between replicas'):
            candidate_snapshot.seal(self.root, 'research_in_depth', self.root / 'cache')

    def test_local_import_and_offline_model_access_with_fresh_sessions(self):
        cache, path, _ = self.model_asset()
        self.external()
        self.source.write_text('''import json, os, sys
from external.model import value
counter = 0
model_path = json.loads(os.environ['SPIRAL_EXTERNAL_ASSETS'])['surrogate']
assert open(model_path, 'rb').read() == b'synthetic test model'
assert os.environ['HF_HUB_OFFLINE'] == '1'
assert os.environ['HF_HUB_DISABLE_TELEMETRY'] == '1'
for line in sys.stdin:
    message = json.loads(line)
    if message['type'] == 'stop':
        break
    counter += 1
    print(json.dumps({'type':'suggest', 'smiles':['CCO'], 'counter':counter}), flush=True)
''')
        program = CandidateProgram(self.source, Path(sys.executable), cache, True)
        identity = validate_candidate_program(program, None)
        self.assertEqual(identity['external_assets']['surrogate'], str(path))
        corpus, artifact = self.root / 'corpus', self.root / 'artifact'
        corpus.write_text('CCO\n')
        artifact.mkdir()
        adapter = LocalSubprocessAdapter(self.root / 'sessions')
        import time
        for objective in ('first', 'second'):
            request = ObjectiveSessionRequest(objective, program, corpus, artifact, self.root / (objective + '.log'), 'cpu')
            with adapter.start_objective(request) as session:
                session.send({'type':'init'})
                self.assertEqual(session.receive(time.monotonic() + 10)['counter'], 1)
                session.send({'type':'stop'})

    def test_evaluator_smoke_loads_external_model_without_real_oracle_calls(self):
        repo = Path(__file__).resolve().parents[1]
        evaluator = repo / '.evaluator-venv/bin/python'
        uv = shutil.which('uv') or str(Path.home() / '.local/bin/uv')
        if not evaluator.is_file() or not Path(uv).is_file():
            self.skipTest('the bootstrap evaluator and uv are required for this integration')
        cache, _, _ = self.model_asset()
        self.external()
        (self.root / 'external/model.py').write_text('''from pathlib import Path
def load_bias(path):
    return len(Path(path).read_bytes())
''')
        self.source.write_text('''import argparse, json, os, sys
from pathlib import Path
from external.model import load_bias

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode')
    parser.add_argument('--corpus')
    parser.add_argument('--artifact-dir', required=True)
    parser.add_argument('--seed')
    parser.add_argument('--device')
    args = parser.parse_args()
    assert os.environ['HF_HUB_OFFLINE'] == '1'
    model_path = json.loads(os.environ['SPIRAL_EXTERNAL_ASSETS'])['surrogate']
    bias = load_bias(model_path)
    if args.mode == 'prepare':
        Path(args.artifact_dir, 'bias.json').write_text(json.dumps({'bias': bias}))
        return
    count = 0
    for line in sys.stdin:
        message = json.loads(line)
        if message['type'] == 'stop':
            break
        if message['type'] == 'init':
            batch = message['suggestion_batch_size']
        if message['type'] in {'init', 'observe'} and message['budget_remaining'] > 0:
            smiles = ['C' * (12 + bias + count + i) + 'O' for i in range(batch)]
            count += batch
            print(json.dumps({'type':'suggest', 'smiles':smiles}), flush=True)

if __name__ == '__main__':
    main()
''')
        data = self.root / 'data'
        data.mkdir()
        initial = ['C' * size for size in range(1, 11)]
        write_json(data / 'initial_smiles.json', {'smiles': initial})
        write_json(data / 'manifest.json', {'synthetic': True})
        (data / 'guacamol_v1_train.smiles').write_text('\n'.join(initial) + '\n')
        environment = self.root / 'candidate-venv'
        subprocess.run([uv, 'venv', '--python', sys.executable, str(environment)], check=True, capture_output=True)
        output = self.root / 'smoke'
        done = subprocess.run([
            str(evaluator), str(repo / 'src/evaluator/evaluate.py'), '--candidate', str(self.source),
            '--candidate-python', str(environment / 'bin/python'), '--asset-cache', str(cache),
            '--allow-external-models', '--config', str(repo / 'data/benchmark_tasks.json'),
            '--data-dir', str(data), '--output-dir', str(output), '--device', 'cpu', '--smoke',
            # The stage profile's formal budget, as a caller may still pass it,
            # never reaches a smoke run.
            '--budget', '300',
            '--suggestion-batch-size', '1', '--task-timeout-seconds', '15', '--prepare-timeout-seconds', '15',
            '--session-root', str(self.root / 'sessions'), '--artifact-cache', str(self.root / 'prepared'),
        ], text=True, capture_output=True, timeout=90)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        summary = read_json(output / 'summary.json')
        self.assertEqual(summary['status'], 'ok')
        self.assertFalse(summary['standard'])
        # Smoke: the 10 initial observations plus one batch of 1 on each of 5 objectives.
        self.assertEqual(summary['total_oracle_evaluations'], 55)
        identity = read_json(output / 'candidate_execution.json')['candidate_identity']
        self.assertIn('surrogate', identity['external_assets'])
        self.assertTrue(any(item['path'] == 'external/model.py' for item in identity['candidate_bundle']['files']))


class CandidateGraphTest(unittest.TestCase):
    def test_brief_assembly_and_archive_use_the_complete_candidate(self):
        h = test_research_handoffs.ResearchHandoffTest()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.reserve()
        reservation = h.bind()
        worktree, staging = h.stage(reservation)
        external = worktree / 'external'
        external.mkdir()
        (external / 'model.py').write_text('value = 2\n')
        (worktree / 'requirements.in').write_text('model-package\n')
        code = bundle.code_hash(worktree / 'optimize.py', b'lock')
        candidate_snapshot.seal(worktree, reservation['stage_profile']['stage'], worktree / 'cache')
        analysis = h.brief('analyze')
        self.assertEqual(analysis['context']['node_id'], evidence.node_id_for(code))
        self.assertEqual(analysis['focus']['artifacts']['candidate_directory'], str(worktree))
        write_json(Path(analysis['response_path']), fixtures.analysis(evidence.node_id_for(code)))
        assembled = graph_policy.assemble_command(h.paths, 0)
        self.assertEqual(assembled['code_hash'], code)
        self.assertEqual(read_json(staging / 'result.json')['source_complexity'], 2)
        (external / 'model.py').write_text('value = 3\n')
        with self.assertRaisesRegex(ProtocolError, 'changed after formal evaluation'):
            graph_policy.assemble_command(h.paths, 0)
        (external / 'model.py').write_text('value = 2\n')
        outcome = h.finish()
        archived = h.paths.run / 'nodes' / outcome['node_id']
        self.assertEqual((archived / 'external/model.py').read_text(), 'value = 2\n')
        self.assertEqual((archived / 'requirements.in').read_text(), 'model-package\n')
        self.assertEqual(bundle.code_hash(archived / 'optimize.py', b'lock'), code)


class CandidatePublicationTest(unittest.TestCase):
    setUp = test_publication.PublicationTest.setUp
    archive = test_publication.PublicationTest.archive

    def bundle_archive(self, value, parent=None):
        old_id, directory = self.archive(f'old_fixture = {value}\n', parent)
        (directory / 'optimize.py').write_text('from external.model import value\n')
        (directory / 'external').mkdir()
        (directory / 'external/model.py').write_text(f'value = {value}\n')
        write_json(directory / 'external/cache/config.json', {'bias': value})
        (directory / 'requirements.in').write_text('model-package\n')
        code = bundle.code_hash(directory / 'optimize.py', b'lock')
        node_id = evidence.node_id_for(code)
        result = read_json(directory / 'result.json')
        write_json(directory / 'result.json', {**result, 'code_hash': code})
        write_json(directory / 'assembled.json', {'node_id': node_id})
        metadata_path = self.run / 'policy/nodes' / (old_id + '.json')
        metadata = read_json(metadata_path)
        metadata_path.unlink()
        write_json(metadata_path.with_name(node_id + '.json'), {**metadata, 'node_id': node_id, 'code_hash': code})
        replicas = self.run / 'policy/replicas' / old_id
        replicas.rename(replicas.with_name(node_id))
        destination = directory.with_name(node_id)
        directory.rename(destination)
        return node_id, destination

    def test_external_only_changes_are_published_and_parent_diff_is_complete(self):
        parent_id, _ = self.bundle_archive(1)
        child_id, child = self.bundle_archive(2, parent_id)
        inventory = publication.inventory(self.repo)['runs']['demo']
        self.assertEqual({row['node_id'] for row in inventory['nodes']}, {parent_id, child_id})
        row = next(row for row in inventory['nodes'] if row['node_id'] == child_id)
        exported = self.repo / 'export'
        publication.build_node(self.repo, row, exported, self.repo / 'cache')
        output = exported / 'runs/demo/nodes' / child_id
        diff = (output / 'parent.diff').read_text()
        self.assertIn('external/model.py', diff)
        self.assertIn('-value = 1', diff)
        self.assertIn('+value = 2', diff)
        self.assertTrue((exported / 'runs/demo/nodes' / child_id / 'external/model.py').exists())
        self.assertTrue((output / 'external/cache/config.json').exists())
        (child / 'external/model.py').write_text('value = 99\n')
        remaining = publication.inventory(self.repo)['runs']['demo']['nodes']
        self.assertEqual([row['node_id'] for row in remaining], [parent_id])

    def test_finalization_versions_owned_config_even_when_framework_ignores_it(self):
        (self.repo / '.gitignore').write_text('data/\n__pycache__/\n')
        node_archive.git(self.repo, 'add', '.gitignore')
        node_archive.git(self.repo, 'commit', '-m', 'fixture ignore rules')
        worktree = self.repo / '.worktrees/slot-0'
        node_archive.git(self.repo, 'worktree', 'add', '--detach', str(worktree), 'agent/root')
        (worktree / 'optimize.py').write_text('value = 1\n')
        configuration = worktree / 'external/data/config.json'
        write_json(configuration, {'bias': 2})
        bytecode = worktree / 'external/__pycache__/model.pyc'
        bytecode.parent.mkdir()
        bytecode.write_bytes(b'transient cache')
        staging = worktree / 'runs/staging'
        staging.mkdir(parents=True)
        (staging / 'requirements.lock').write_bytes(b'lock')
        code = bundle.code_hash(worktree / 'optimize.py', b'lock')
        node_id = evidence.node_id_for(code)
        ticket = {'ticket_id': 'fixture-bundle', 'status': 'running', 'node_id': None}
        write_json(self.repo / '.slots/slot-0.ticket.json', {'ticket': ticket})
        write_json(self.run / 'policy/snapshot.json', {'tickets': {ticket['ticket_id']: ticket}})
        write_json(staging / 'result.json', {'ticket_id': ticket['ticket_id'], 'code_hash': code})
        assembled = {'ticket_id': ticket['ticket_id'], 'node_id': node_id}
        paths = graph_policy.Paths(self.repo, 'demo')
        with patch.object(graph_policy, 'assemble_command', return_value=assembled), \
             patch.object(graph_policy, 'record_command', return_value={'node_id': node_id}):
            node_archive._finalize(paths, 0)
        archive = self.run / 'nodes' / node_id
        revision = (archive / 'source.sha').read_text().strip()
        self.assertIn('"bias": 2', node_archive.git(self.repo, 'show', revision + ':external/data/config.json'))
        self.assertNotIn('__pycache__', node_archive.git(self.repo, 'ls-tree', '-r', '--name-only', revision))
        self.assertEqual(bundle.code_hash(archive / 'optimize.py', b'lock'), code)


class NodeEnvironmentTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name)
        self.worktree = self.repo / '.worktrees/slot-0'
        self.staging = self.worktree / 'runs/staging'
        self.staging.mkdir(parents=True)
        (self.worktree / 'optimize.py').write_text('pass\n')
        write_json(self.repo / 'runs/test/campaign.json', {'torch_index_url':'https://example.invalid/wheels'})
        write_json(self.repo / '.slots/slot-0.ticket.json', {'run_tag':'test', 'ticket': {'kind':'improve'},
                   'stage_profile': {'stage':'research_in_depth'}})

    def wheel(self, directory, name, version, dependency=None):
        module = name.replace('-', '_')
        filename = directory / f'{module}-{version}-py3-none-any.whl'
        info = f'{module}-{version}.dist-info'
        metadata = f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n'
        if dependency:
            metadata += 'Requires-Dist: ' + dependency + '\n'
        with zipfile.ZipFile(filename, 'w') as archive:
            archive.writestr(module + '/__init__.py', 'version = ' + repr(version))
            archive.writestr(info + '/METADATA', metadata)
            archive.writestr(info + '/WHEEL', 'Wheel-Version: 1.0\nGenerator: unittest\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
            archive.writestr(info + '/RECORD', '')

    def test_real_uv_upgrade_remove_and_downgrade_are_local_to_node(self):
        uv = shutil.which('uv') or str(Path.home() / '.local/bin/uv')
        if not Path(uv).is_file():
            self.skipTest('uv is unavailable')
        downloads = self.repo / 'downloads'
        downloads.mkdir()
        self.wheel(downloads, 'spiral-base-dep', '1.0.0')
        self.wheel(downloads, 'spiral-base-dep', '2.0.0')
        self.wheel(downloads, 'spiral-model', '1.0.0', 'spiral-base-dep>=2')
        self.wheel(downloads, 'spiral-unused', '1.0.0')
        house = self.repo / 'runs/test/wheelhouse'
        wheelhouse.ingest_wheels(downloads, house)
        old_lock = 'spiral-base-dep==1.0.0\nspiral-unused==1.0.0\n'
        (self.staging / 'requirements.lock').write_text(old_lock)
        (self.repo / 'requirements-candidate.txt').write_text('spiral-base-dep==1.0.0\n')
        (self.worktree / 'requirements.in').write_text('spiral-base-dep\n')
        environment = self.staging / '.venv'
        subprocess.run([uv, 'venv', '--python', sys.executable, str(environment)], check=True, capture_output=True)
        subprocess.run([uv, 'pip', 'sync', '--python', str(environment / 'bin/python'), '--no-index',
                        '--find-links', str(house / 'index'), str(self.staging / 'requirements.lock')],
                       check=True, capture_output=True)
        candidate_environment.sync_node(self.repo, self.worktree, 'test', addition='spiral-model==1.0.0', offline=True)
        lock = (self.staging / 'requirements.lock').read_text()
        self.assertIn('spiral-base-dep==2.0.0', lock)
        self.assertNotIn('spiral-unused', lock)
        self.assertEqual((self.repo / 'requirements-candidate.txt').read_text(), 'spiral-base-dep==1.0.0\n')
        candidate_environment.sync_node(self.repo, self.worktree, 'test', removal='spiral-model', offline=True)
        self.assertNotIn('spiral-model', (self.staging / 'requirements.lock').read_text())
        candidate_environment.sync_node(self.repo, self.worktree, 'test', addition='spiral-base-dep==1.0.0', offline=True)
        self.assertEqual((self.staging / 'requirements.lock').read_text(), 'spiral-base-dep==1.0.0\n')
        # The production runner's freeze must preserve the ready-build lock identity.
        freeze = subprocess.check_output([uv, 'pip', 'freeze', '--python', str(environment / 'bin/python')])
        self.assertEqual(freeze, (self.staging / 'requirements.lock').read_bytes())
        candidate_snapshot.seal(self.worktree, 'research_in_depth', self.repo / '.candidate-assets')
        with self.assertRaisesRegex(ValueError, 'frozen'):
            candidate_environment.sync_node(self.repo, self.worktree, 'test', removal='spiral-base-dep', offline=True)

    def test_a_hardlinked_index_entry_is_hashed_once_and_a_copy_is_still_checked(self):
        downloads = self.repo / 'downloads'
        downloads.mkdir()
        self.wheel(downloads, 'spiral-base-dep', '1.0.0')
        house = self.repo / 'house'
        wheelhouse.ingest_wheels(downloads, house)
        with patch.object(wheelhouse, 'sha256_file', wraps=wheelhouse.sha256_file) as digest:
            wheelhouse.verify_wheelhouse(house)
        self.assertEqual(digest.call_count, 1, 'a wheel and its hardlinked index entry are hashed once')
        [index] = (house / 'index').glob('*.whl')
        tampered = bytearray(index.read_bytes())
        tampered[-1] ^= 0xFF
        index.unlink()
        index.write_bytes(bytes(tampered))
        with self.assertRaisesRegex(wheelhouse.WheelhouseError, 'hash mismatch'):
            wheelhouse.verify_wheelhouse(house)

    def test_lock_requires_exact_verified_wheel_version(self):
        downloads = self.repo / 'downloads'
        downloads.mkdir()
        self.wheel(downloads, 'spiral-base-dep', '1.0.0')
        house = self.repo / 'house'
        wheelhouse.ingest_wheels(downloads, house)
        lock = self.staging / 'requirements.lock'
        lock.write_text('spiral-base-dep==2.0.0\n')
        with self.assertRaisesRegex(wheelhouse.WheelhouseError, 'version absent'):
            wheelhouse.verify_lock(lock, [house])


if __name__ == '__main__':
    unittest.main()
