"""Unlabeled preparation checkpoints pass from A to B to C, and nothing else does."""
from __future__ import annotations

import errno
import json
import shutil
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from src.evaluator import candidate_bundle
from src.evaluator import candidate_execution
from src.evaluator import prepared_artifact
from src.evaluator.candidate_execution import CandidateProgram, LocalSubprocessAdapter, ObjectiveSessionRequest, PrepareRequest
from src.evaluator.prepared_artifact import (PreparedArtifactError, PreparedArtifactPolicyViolation, PreparedArtifactSpec,
                               PreparedArtifactStore)
from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, write_json

SANDBOX = candidate_execution.sandbox_available()

#: A Candidate that pretrains a two-tensor "model" on the unlabeled corpus.
#: With an upstream checkpoint it loads it read-only and continues; ``SHAPE``
#: and ``DISCARD`` let a test make it incompatible or partial.
PROGRAM = r'''
import json, os, struct, sys
SHAPE = {shape}
DISCARD = {discard}
WRITE_BACK = {write_back}

def read(path):
    data = open(path, 'rb').read()
    size = struct.unpack('<Q', data[:8])[0]
    header = json.loads(data[8:8 + size])
    body = data[8 + size:]
    tensors = {{}}
    for key, value in header.items():
        if key == '__metadata__':
            continue
        start, end = value['data_offsets']
        tensors[key] = (value['shape'], list(struct.unpack('<%df' % ((end - start) // 4), body[start:end])))
    return tensors

def write(path, tensors):
    header, body = {{}}, b''
    for key in sorted(tensors):
        shape, values = tensors[key]
        raw = struct.pack('<%df' % len(values), *values)
        header[key] = {{'dtype': 'F32', 'shape': shape, 'data_offsets': [len(body), len(body) + len(raw)]}}
        body += raw
    encoded = json.dumps(header).encode()
    open(path, 'wb').write(struct.pack('<Q', len(encoded)) + encoded + body)

mode = sys.argv[1]
args = dict(zip(sys.argv[2::2], sys.argv[3::2]))
artifact = args['--artifact-dir']
if mode == 'prepare':
    corpus = open(args['--corpus']).read().split()
    inputs = json.loads(os.environ.get('SPIRAL_PREPARATION_INPUTS', '{{}}'))
    if 'encoder' in inputs:
        files = inputs['encoder']
        tensors = read(files['model.safetensors'])
        vocabulary = open(files['vocab.json']).read()
        report = {{'inputs': {{'encoder': {{'files': {{
            'model.safetensors': {{'adopted': sorted(set(tensors) - set(DISCARD)), 'discarded': sorted(DISCARD)}},
            'vocab.json': {{'adopted': True}}}}}}}}}}
        if WRITE_BACK:
            try:
                os.chmod(files['model.safetensors'], 0o644)
                open(files['model.safetensors'], 'ab').write(b'x')
                report['write_back'] = 'written'
            except OSError as exc:
                report['write_back'] = exc.errno
        for key in DISCARD:
            tensors.pop(key)
        open(os.path.join(artifact, 'preparation-load.json'), 'w').write(json.dumps(report))
    else:
        tensors = {{'embed.weight': ([2, 2], [0.0] * 4), 'head.bias': ([2], [0.0] * 2)}}
        vocabulary = json.dumps(sorted(set(''.join(corpus))))
    # Continue unlabeled training: one deterministic pass over the corpus.
    updated = {{}}
    for key, (shape, values) in tensors.items():
        target = SHAPE.get(key, shape)
        size = 1
        for dim in target:
            size *= dim
        values = [value + len(corpus) for value in values]
        updated[key] = (target, (values * size)[:size])
    tensors = updated
    write(os.path.join(artifact, 'model.safetensors'), tensors)
    open(os.path.join(artifact, 'vocab.json'), 'w').write(vocabulary)
else:
    outcome = {{}}
    try:
        os.chmod(os.path.join(artifact, 'model.safetensors'), 0o644)
        open(os.path.join(artifact, 'model.safetensors'), 'ab').write(b'oracle-fitted')
        outcome['write'] = 'written'
    except OSError as exc:
        outcome['write'] = exc.errno
    sys.stderr.write(json.dumps(outcome) + '\n')
'''

def program(shape=None, discard=(), write_back=False):
    return PROGRAM.format(shape=repr(shape or {}), discard=repr(list(discard)), write_back=repr(write_back))


def declaration(*inputs):
    return {'schema_version': 1, 'inputs': list(inputs)}


class Chain(unittest.TestCase):
    """Real sandboxed preparations through the evaluator's trusted record."""

    def setUp(self):
        if not SANDBOX['available']:
            self.skipTest('no working namespace sandbox on this host')
        handle = tempfile.TemporaryDirectory(prefix='inherit-'); self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        self.cache = self.root / 'repo/.candidate-cache'
        self.corpus = self.root / 'corpus.smiles'; self.corpus.write_text('CCO\nCCN\nc1ccccc1\n')
        self.manifest = self.root / 'manifest.json'; self.manifest.write_text('{}')
        self.adapter = LocalSubprocessAdapter(self.root / 'sessions')

    def candidate(self, name, inputs=(), **variant):
        directory = self.root / name
        directory.mkdir(exist_ok=True)
        (directory / 'optimize.py').write_text(program(**variant))
        (directory / candidate_bundle.PREPARATION_INPUTS).write_text(json.dumps(declaration(*inputs)))
        return directory / 'optimize.py'

    def prepare(self, entrypoint, seed=0, producer_calls=None):
        plan = candidate_execution.preparation_plan(candidate_bundle.read_preparation_inputs(entrypoint), self.cache)
        program = CandidateProgram(entrypoint=entrypoint, python_executable=Path(sys.executable), controlled=True)
        spec = PreparedArtifactSpec(candidate_source=entrypoint, data_manifest=self.manifest, dependency_lock=None,
                                    package_manifests=(), device='cpu', seed=seed, controlled=True)
        def produce(staging):
            if producer_calls is not None:
                producer_calls.append(seed)
            record = self.adapter.prepare(PrepareRequest(
                program=program, corpus=self.corpus, artifact_dir=staging, stderr_path=self.root / f'{entrypoint.parent.name}.log',
                device='cpu', timeout_seconds=120, seed=seed, upstream=plan['upstream']))
            return prepared_artifact.controlled_record(record, plan['upstream'], staging, seed=seed, device='cpu')
        return PreparedArtifactStore(self.cache).materialize(spec, produce), program

    def reference(self, artifact, source='n-' + 'a' * 12, **load):
        files = {item['path']: item['sha256'] for item in
                 json.loads((artifact.path / prepared_artifact.MANIFEST_NAME).read_text())['files']}
        entry = {'name': 'encoder', 'source_node_id': source, 'artifact_id': artifact.artifact_id,
                 'content_sha256': artifact.content_sha256, 'purpose': 'continue the unlabeled encoder pretraining',
                 'files': [{'path': path, 'sha256': files[path]} for path in ('model.safetensors', 'vocab.json')]}
        if load:
            entry['load'] = load
        return entry

    def forge(self, files, record, *, controlled=True):
        """A cache entry built by hand, passing every integrity check, with a chosen record."""
        staging = self.root / 'forge'; shutil.rmtree(staging, ignore_errors=True); staging.mkdir()
        for name, data in files.items():
            (staging / name).write_bytes(data)
        listing = prepared_artifact._content_files(staging)
        identity = {'forged': str(len(list(self.cache.glob('*')))), **({'preparation': 'controlled-v1'} if controlled else {})}
        artifact_id = prepared_artifact._canonical_sha256(identity)
        manifest = {'schema_version': 1, 'artifact_id': artifact_id, 'identity': identity,
                    'content_sha256': prepared_artifact._canonical_sha256(listing), 'files': listing}
        if record is not None:
            manifest['preparation'] = record
        (staging / prepared_artifact.MANIFEST_NAME).write_text(json.dumps(manifest))
        prepared_artifact._make_read_only(staging, include_root=False)
        self.cache.mkdir(parents=True, exist_ok=True)
        staging.rename(self.cache / artifact_id); (self.cache / artifact_id).chmod(0o555)
        return prepared_artifact.load(self.cache, artifact_id)


class InheritanceTest(Chain):
    # -- 1. A → B → C, upstream files unchanged, identities move with the reference --

    def test_a_b_c_continue_unlabeled_preparation_and_the_reference_is_identity(self):
        a, _ = self.prepare(self.candidate('a'))
        a_files = {path.name: path.read_bytes() for path in a.path.iterdir()}
        b, _ = self.prepare(self.candidate('b', [self.reference(a)]))
        c_entry = self.candidate('c', [self.reference(b, source='n-' + 'b' * 12)])
        c, c_program = self.prepare(c_entry)
        self.assertEqual({path.name: path.read_bytes() for path in a.path.iterdir()}, a_files, 'upstream unchanged')
        for child, parent in ((b, a), (c, b)):
            record = child.preparation
            self.assertEqual([u['artifact_id'] for u in record['inputs']['upstream']], [parent.artifact_id])
            self.assertEqual(record['load']['inputs']['encoder'], {'adopted': 3, 'discarded': 0})
            self.assertIn('upstream_checkpoint', {item['kind'] for item in record['read_only']})
            self.assertTrue(prepared_artifact.inheritance_status(child)[0])
        self.assertNotIn(str(self.root), json.dumps(c.preparation), 'no machine path in the trusted record')
        self.assertGreater(c.preparation['investment']['upstream_preparation_seconds'],
                           b.preparation['investment']['upstream_preparation_seconds'], 'C carries A and B')
        self.assertEqual(prepared_artifact.retained(self.cache, [declaration(self.reference(b))]), {a.artifact_id, b.artifact_id})

        # Pointing C at A instead of B changes the node and the preparation cache identity.
        before = (candidate_bundle.code_hash(c_entry), c.artifact_id)
        self.candidate('c', [self.reference(a)])
        spec = PreparedArtifactSpec(candidate_source=c_entry, data_manifest=self.manifest, dependency_lock=None,
                                    package_manifests=(), device='cpu', controlled=True)
        after = (candidate_bundle.code_hash(c_entry), prepared_artifact._canonical_sha256(prepared_artifact._identity_record(spec)))
        self.assertNotEqual(after[0], before[0]); self.assertNotEqual(after[1], before[1])

        # C's sessions start from C's own artifact, read-only; nothing flows back.
        session = self.adapter.start_objective(ObjectiveSessionRequest(
            objective='task', program=c_program, corpus=self.corpus, artifact_dir=c.path,
            stderr_path=self.root / 'session.log', device='cpu'))
        session.finish_after_stop(60); session.close()
        self.assertEqual(json.loads((self.root / 'session.log').read_text()), {'write': errno.EROFS})
        self.assertEqual(prepared_artifact.load(self.cache, c.artifact_id).content_sha256, c.content_sha256)

    # -- 2. contamination, run outputs, cycles, missing, corrupt and incompatible all refuse --

    def test_illegal_or_unusable_upstreams_are_refused(self):
        a, _ = self.prepare(self.candidate('a'))
        model = (a.path / 'model.safetensors').read_bytes(); vocab = (a.path / 'vocab.json').read_bytes()
        clean = dict(a.preparation)
        legacy = self.forge({'model.safetensors': model, 'vocab.json': vocab}, None, controlled=False)
        run_output = self.forge({'model.safetensors': model, 'vocab.json': vocab},
                                {**clean, 'read_only': clean['read_only'] + [{'kind': 'session_scratch'}]})
        contaminated = self.forge({'model.safetensors': model, 'vocab.json': vocab},
                                  {**clean, 'inputs': {'upstream': [{'artifact_id': legacy.artifact_id,
                                                                     'content_sha256': legacy.content_sha256}]}})
        corrupt = self.forge({'model.safetensors': b'\x10\x00\x00\x00\x00\x00\x00\x00{"x": broken', 'vocab.json': vocab}, clean)
        loop_a = self.forge({'model.safetensors': model, 'vocab.json': vocab}, clean)
        loop_b = self.forge({'model.safetensors': model, 'vocab.json': vocab},
                            {**clean, 'inputs': {'upstream': [{'artifact_id': loop_a.artifact_id, 'content_sha256': loop_a.content_sha256}]}})
        # Re-point loop_a's record at loop_b to close the cycle; it stays a valid cache entry.
        manifest = loop_a.path / prepared_artifact.MANIFEST_NAME
        loop_a.path.chmod(0o755); manifest.chmod(0o644)
        payload = json.loads(manifest.read_text())
        payload['preparation'] = {**clean, 'inputs': {'upstream': [{'artifact_id': loop_b.artifact_id, 'content_sha256': loop_b.content_sha256}]}}
        manifest.write_text(json.dumps(payload)); manifest.chmod(0o444); loop_a.path.chmod(0o555)
        cases = [
            (self.reference(legacy), 'not inheritable: no controlled preparation record'),
            (self.reference(run_output), 'outside the allowed kinds'),
            (self.reference(contaminated), 'ancestor .* is not inheritable'),
            (self.reference(corrupt), 'corrupt or unreadable'),
            (self.reference(loop_b), 'cycle'),
            ({**self.reference(a), 'artifact_id': 'e' * 64}, 'is not published'),
        ]
        for entry, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(PreparedArtifactError, message):
                prepared_artifact.resolve_inputs(declaration(entry), self.cache)
        with self.assertRaisesRegex(candidate_bundle.CandidateBundleError, 'safe relative path'):
            candidate_bundle.read_preparation_inputs(self.candidate('escape', [{**self.reference(a), 'files': [
                {'path': '../a/model.safetensors', 'sha256': 'f' * 64}]}]))
        with self.assertRaisesRegex(candidate_bundle.CandidateBundleError, 'safetensors, JSON or text'):
            candidate_bundle.read_preparation_inputs(self.candidate('pickle', [{**self.reference(a), 'files': [
                {'path': 'model.pt', 'sha256': 'f' * 64}]}]))

        # An incompatible shape, or a full load that drops parameters, publishes nothing.
        for variant, message in (({'shape': {'embed.weight': [3, 3]}}, 'missing or incompatible'),
                                 ({'discard': ['head.bias']}, 'full load cannot discard')):
            with self.subTest(message=message):
                before = sorted(self.cache.iterdir())
                with self.assertRaisesRegex(PreparedArtifactPolicyViolation, message):
                    self.prepare(self.candidate('bad', [self.reference(a)], **variant))
                self.assertEqual(sorted(self.cache.iterdir()), before)
        partial, _ = self.prepare(self.candidate('partial', [self.reference(a, mode='partial', reason='replace the head')],
                                                 discard=['head.bias']))
        self.assertEqual(partial.preparation['load']['inputs']['encoder'], {'adopted': 2, 'discarded': 1})

        # An ancestor that disappears later stops its descendants; nothing starts cold.
        b, _ = self.prepare(self.candidate('b', [self.reference(a)]))
        a.path.rename(self.cache / 'moved-a')
        with self.assertRaisesRegex(PreparedArtifactError, 'ancestor .* not published'):
            candidate_execution.preparation_plan(declaration(self.reference(b)), self.cache)

    # -- 3. no write-back, fixed shared references per seed, single publication -------------

    def test_preparation_cannot_write_upstream_and_seeds_share_one_fixed_reference(self):
        a, _ = self.prepare(self.candidate('a'))
        before = (a.path / 'model.safetensors').read_bytes()
        calls = []
        entry = self.candidate('b', [self.reference(a)], write_back=True)
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.prepare(entry, seed=1, producer_calls=calls)))
                   for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(calls), 1, 'concurrent identical preparations publish once')
        self.assertEqual(results[0][0].artifact_id, results[1][0].artifact_id)
        seeded = results[0][0]
        report = json.loads((seeded.path / 'preparation-load.json').read_text())
        self.assertEqual(report['write_back'], errno.EROFS, 'the upstream mount is read-only')
        self.assertEqual((a.path / 'model.safetensors').read_bytes(), before)
        other, _ = self.prepare(entry, seed=2)
        self.assertNotEqual(other.artifact_id, seeded.artifact_id, 'each search seed prepares its own artifact')
        self.assertEqual([u['artifact_id'] for u in other.preparation['inputs']['upstream']],
                         [u['artifact_id'] for u in seeded.preparation['inputs']['upstream']],
                         'and every seed starts from the same fixed upstream artifact')


class SourceRuleTest(Chain):
    """Only the code Parent's lineage, through public search preparations, and as the intent registers."""

    def campaign(self, a):
        repo = self.root / 'repo'
        paths = gp.Paths(repo, 'campaign')
        nodes = {'n-' + 'a' * 12: {'parent_id': None}, 'n-' + 'b' * 12: {'parent_id': 'n-' + 'a' * 12},
                 'n-' + 'c' * 12: {'parent_id': None}}
        for seed in (0, 811):
            directory = paths.run / 'nodes' / ('n-' + 'a' * 12) / f'seed-{seed}'
            directory.mkdir(parents=True)
            write_json(directory / 'candidate_execution.json', {'prepared_artifact': a.audit_record()})
        snapshot = {'settings': {'search_seeds': [0, 1, 2], 'confirmation_seeds': [811]}}
        ledger = mock.Mock(); ledger.view.return_value = {'nodes': nodes}
        worktree = repo / '.worktrees/slot-0'; worktree.mkdir(parents=True)
        (worktree / 'optimize.py').write_text('pass\n')
        return paths, snapshot, ledger, worktree

    def test_sources_are_ancestors_public_search_runs_and_registered(self):
        a, _ = self.prepare(self.candidate('a'))
        paths, snapshot, ledger, worktree = self.campaign(a)
        intent = {'preparation_inputs': [{'name': 'encoder', 'load': 'full', 'reason': 'continue the pretraining'}]}
        ticket = {'slot': 0, 'kind': 'improve', 'parent_node_id': 'n-' + 'b' * 12, 'research_intent': intent}
        def check(entry, current=ticket):
            write_json(worktree / candidate_bundle.PREPARATION_INPUTS, declaration(entry))
            with mock.patch.object(paths, 'ledger', return_value=ledger):
                return gp.check_preparation_inputs(paths, snapshot, current)
        self.assertEqual(gp.checkpoint_sources(paths, snapshot, 'n-' + 'a' * 12)[0]['seed'], 0,
                         'the hidden confirmation run is never a source')
        self.assertEqual(len(check(self.reference(a))), 1, 'a grandparent search preparation is legal')
        with self.assertRaisesRegex(ProtocolError, 'not the code Parent or one of its code ancestors'):
            check(self.reference(a, source='n-' + 'c' * 12))
        hidden = self.forge({'model.safetensors': (a.path / 'model.safetensors').read_bytes(),
                             'vocab.json': (a.path / 'vocab.json').read_bytes()}, dict(a.preparation))
        write_json(paths.run / 'nodes' / ('n-' + 'a' * 12) / 'seed-811' / 'candidate_execution.json',
                   {'prepared_artifact': hidden.audit_record()})
        with self.assertRaisesRegex(ProtocolError, 'not a public search preparation'):
            check(self.reference(hidden))
        with self.assertRaisesRegex(ProtocolError, 'differ from the bound intent registration'):
            check(self.reference(a), {**ticket, 'research_intent': {}})


class EvaluatorChainTest(unittest.TestCase):
    """The evaluator's own path: B inherits A's search preparation, on the fake oracle."""

    def setUp(self):
        import subprocess
        self.repo = Path(__file__).resolve().parents[1]
        self.evaluator = self.repo / '.evaluator-venv/bin/python'
        uv = shutil.which('uv') or str(Path.home() / '.local/bin/uv')
        if not self.evaluator.is_file() or not Path(uv).is_file() or not SANDBOX['available']:
            self.skipTest('the bootstrap evaluator, uv and a namespace sandbox are required')
        handle = tempfile.TemporaryDirectory(prefix='inherit-eval-'); self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        data = self.root / 'data'; data.mkdir()
        initial = ['C' * size for size in range(1, 11)]
        (data / 'initial_smiles.json').write_text(json.dumps({'smiles': initial}))
        (data / 'manifest.json').write_text(json.dumps({'synthetic': True}))
        (data / 'guacamol_v1_train.smiles').write_text('\n'.join(initial) + '\n')
        self.environment = self.root / 'candidate-venv'
        subprocess.run([uv, 'venv', '--python', sys.executable, str(self.environment)], check=True, capture_output=True)

    def evaluate(self, name, inputs):
        import subprocess
        source = program()
        prepare, _, _ = source.partition("else:\n    outcome = {}")
        run = """else:
    count = 0
    for line in sys.stdin:
        message = json.loads(line)
        if message['type'] == 'stop':
            break
        if message['type'] == 'init':
            batch = message['suggestion_batch_size']
        if message['type'] in {'init', 'observe'} and message['budget_remaining'] > 0:
            print(json.dumps({'type': 'suggest', 'smiles': ['C' * (12 + count + i) + 'O' for i in range(batch)]}), flush=True)
            count += batch
"""
        directory = self.root / name; directory.mkdir()
        (directory / 'optimize.py').write_text(prepare + run)
        (directory / candidate_bundle.PREPARATION_INPUTS).write_text(json.dumps(declaration(*inputs)))
        output = self.root / f'out-{name}'
        done = subprocess.run([
            str(self.evaluator), str(self.repo / 'src/evaluator/evaluate.py'), '--candidate', str(directory / 'optimize.py'),
            '--candidate-python', str(self.environment / 'bin/python'), '--config', str(self.repo / 'data/benchmark_tasks.json'),
            '--data-dir', str(self.root / 'data'), '--output-dir', str(output), '--device', 'cpu', '--smoke',
            '--suggestion-batch-size', '1', '--task-timeout-seconds', '30', '--prepare-timeout-seconds', '30',
            '--session-root', str(self.root / 'sessions'), '--artifact-cache', str(self.root / 'cache'),
        ], text=True, capture_output=True, timeout=180)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads((output / 'candidate_execution.json').read_text())

    def test_b_prepares_from_a_through_the_evaluator_and_records_the_chain(self):
        a = self.evaluate('a', [])['prepared_artifact']
        artifact = prepared_artifact.load(self.root / 'cache', a['artifact_id'])
        files = {item['path']: item['sha256'] for item in
                 json.loads((artifact.path / prepared_artifact.MANIFEST_NAME).read_text())['files']}
        entry = {'name': 'encoder', 'source_node_id': 'n-' + 'a' * 12, 'artifact_id': a['artifact_id'],
                 'content_sha256': a['content_sha256'], 'purpose': 'continue the unlabeled encoder pretraining',
                 'files': [{'path': path, 'sha256': files[path]} for path in ('model.safetensors', 'vocab.json')]}
        audit = self.evaluate('b', [entry])
        self.assertEqual([item['artifact_id'] for item in audit['preparation']['upstream']], [a['artifact_id']])
        self.assertTrue(audit['prepared_artifact']['preparation']['inheritable'])
        b = prepared_artifact.load(self.root / 'cache', audit['prepared_artifact']['artifact_id'])
        self.assertEqual(b.preparation['inputs']['upstream'][0]['artifact_id'], a['artifact_id'])
        self.assertGreater(b.preparation['investment']['upstream_preparation_seconds'], 0)


if __name__ == '__main__':
    unittest.main()
