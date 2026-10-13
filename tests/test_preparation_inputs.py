"""Preparation inputs join the Candidate's identity; only a sandboxed preparation can be inherited."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import candidate_bundle
import candidate_execution
import prepared_artifact
from candidate_execution import (CandidateExecutionError, CandidateProgram, LocalSubprocessAdapter,
                                 ObjectiveSessionRequest, PrepareRequest)
from prepared_artifact import PreparedArtifactError, PreparedArtifactSpec, PreparedArtifactStore
from scripts import candidate_snapshot, graph_policy as gp
from scripts.policy_core import ProtocolError, bundle_changes

SANDBOX = candidate_execution.sandbox_available()

PROGRAM = '''
import json, os, sys
PROBES = {probes}
mode = sys.argv[1]
args = dict(zip(sys.argv[2::2], sys.argv[3::2]))
artifact = args['--artifact-dir']
if mode == 'prepare':
    seen = {{}}
    for label, path in PROBES.items():
        try:
            open(path).read(1)
            seen[label] = 'readable'
        except OSError as exc:
            seen[label] = type(exc).__name__
    with open(os.path.join(artifact, 'weights.txt'), 'w') as handle:
        handle.write(open(args['--corpus']).read())
    with open(os.path.join(artifact, 'probes.json'), 'w') as handle:
        json.dump(seen, handle)
    with open(os.path.join(artifact, 'eligibility.json'), 'w') as handle:
        json.dump({{'unlabeled': True, 'inheritable': True}}, handle)
else:
    outcome = {{}}
    try:
        open(os.path.join(artifact, 'learned.txt'), 'w').write('state fitted to this objective')
        outcome['write'] = 'written'
    except OSError as exc:
        outcome['write'] = type(exc).__name__
    try:
        os.chmod(artifact, 0o755)
        outcome['chmod'] = 'changed'
    except OSError as exc:
        outcome['chmod'] = type(exc).__name__
    sys.stderr.write(json.dumps(outcome) + '\\n')
'''


def declaration(*inputs):
    return {'schema_version': 1, 'inputs': list(inputs)}


def reference(artifact, path='weights.txt', **overrides):
    manifest = json.loads((artifact.path / prepared_artifact.MANIFEST_NAME).read_text())
    digest = next(item['sha256'] for item in manifest['files'] if item['path'] == path)
    return {'name': 'encoder', 'source_node_id': 'n-' + 'a' * 12, 'artifact_id': artifact.artifact_id,
            'content_sha256': artifact.content_sha256, 'files': [{'path': path, 'sha256': digest}],
            'purpose': 'initialize the encoder before unlabeled pretraining', **overrides}


class PreparationInputsTest(unittest.TestCase):
    def setUp(self):
        handle = tempfile.TemporaryDirectory(prefix='prep-inputs-'); self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        self.repo = self.root / 'repo'
        scoring = self.repo / 'runs/campaign/policy/replicas/n-000000000001/seed-0.json'
        trajectory = self.repo / 'runs/campaign/nodes/n-000000000001/seed-0/trajectories/task.jsonl'
        hidden = self.repo / 'runs/campaign/policy/confirmation.json'
        for path in (scoring, trajectory, hidden):
            path.parent.mkdir(parents=True, exist_ok=True); path.write_text('{"score": 0.9}')
        self.probes = {'scoring': str(scoring), 'trajectory': str(trajectory), 'confirmation': str(hidden),
                       'home': str(Path.home() / '.bashrc')}
        self.corpus = self.root / 'data/corpus.smiles'; self.corpus.parent.mkdir(); self.corpus.write_text('CCO\nc1ccccc1\n')
        self.manifest = self.root / 'data/manifest.json'; self.manifest.write_text('{}')
        self.cache = self.repo / '.candidate-cache'
        self.adapter = LocalSubprocessAdapter(self.root / 'sessions')

    def candidate(self, name='candidate', inputs=None, *, declare=True):
        directory = self.root / name
        directory.mkdir(exist_ok=True)
        (directory / 'optimize.py').write_text(PROGRAM.format(probes=repr(self.probes)))
        path = directory / candidate_bundle.PREPARATION_INPUTS
        if declare:
            path.write_text(json.dumps(declaration(*(inputs or []))))
        elif path.exists():
            path.unlink()
        return directory / 'optimize.py'

    def spec(self, entrypoint, controlled):
        return PreparedArtifactSpec(candidate_source=entrypoint, data_manifest=self.manifest, dependency_lock=None,
                                    package_manifests=(), device='cpu', controlled=controlled)

    def prepare(self, entrypoint, *, controlled):
        program = CandidateProgram(entrypoint=entrypoint, python_executable=Path(sys.executable), controlled=controlled)
        def produce(staging):
            record = self.adapter.prepare(PrepareRequest(program=program, corpus=self.corpus, artifact_dir=staging,
                                                         stderr_path=self.root / 'prepare.log', device='cpu',
                                                         timeout_seconds=120))
            if not controlled:
                return None
            return {**record, 'inputs': {'upstream': []},
                    'eligibility': {'inheritable': True, 'reason': 'controlled preparation without upstream'}}
        return PreparedArtifactStore(self.cache).materialize(self.spec(entrypoint, controlled), produce), program

    # -- 1. ordinary nodes run; the declaration joins every identity ------------------

    def test_the_declaration_joins_hash_snapshot_seal_parent_diff_and_preparation_identity(self):
        plain = self.candidate('plain', declare=False)
        self.assertEqual(candidate_bundle.extension_identity(plain), b'', 'an ordinary single-file Candidate is unchanged')
        legacy = prepared_artifact._identity_record(self.spec(plain, False))
        self.assertNotIn('preparation', legacy)

        declared = self.candidate('declared')
        before = candidate_bundle.code_hash(declared)
        self.assertNotEqual(before, candidate_bundle.code_hash(plain))
        weights = {'name': 'encoder', 'source_node_id': 'n-' + 'b' * 12, 'artifact_id': 'a' * 64,
                   'content_sha256': 'c' * 64, 'files': [{'path': 'model/encoder.pt', 'sha256': 'd' * 64}],
                   'purpose': 'initialize the encoder'}
        self.candidate('declared', [weights])
        with_input = candidate_bundle.code_hash(declared)
        identity = prepared_artifact._identity_record(self.spec(declared, False))
        self.candidate('declared', [{**weights, 'content_sha256': 'e' * 64}])
        self.assertNotEqual(candidate_bundle.code_hash(declared), with_input, 'replaced weights change the node')
        self.assertNotEqual(prepared_artifact._identity_record(self.spec(declared, False)), identity,
                            'and the preparation cache identity')
        self.assertNotIn(str(self.root), json.dumps(identity), 'no machine path enters an identity')

        copy = self.root / 'archive'; copy.mkdir()
        candidate_bundle.snapshot(declared, copy)
        self.assertTrue((copy / candidate_bundle.PREPARATION_INPUTS).is_file())
        candidate_bundle.snapshot(plain, copy)
        self.assertFalse((copy / candidate_bundle.PREPARATION_INPUTS).exists(), 'a stale declaration is not kept')

        worktree = self.root / 'worktree'; (worktree / 'runs/staging').mkdir(parents=True)
        (worktree / 'optimize.py').write_bytes(declared.read_bytes())
        (worktree / candidate_bundle.PREPARATION_INPUTS).write_bytes((declared.parent / candidate_bundle.PREPARATION_INPUTS).read_bytes())
        (worktree / 'runs/staging/requirements.lock').write_text('')
        sealed = candidate_snapshot.seal(worktree, 'research_in_depth', self.cache)
        self.assertIn(candidate_bundle.PREPARATION_INPUTS, [f['path'] for f in sealed['candidate_bundle']['files']])
        (worktree / candidate_bundle.PREPARATION_INPUTS).write_text(json.dumps(declaration(weights)))
        with self.assertRaisesRegex(ValueError, 'changed between replicas'):
            candidate_snapshot.seal(worktree, 'research_in_depth', self.cache)
        changes = bundle_changes.parent_changes(worktree, plain.parent)
        self.assertEqual((changes['preparation_inputs']['declared'], changes['preparation_inputs']['added']),
                         (True, ['encoder']))

    def test_a_reference_must_be_fixed_relative_and_carry_no_self_declared_eligibility(self):
        good = {'name': 'encoder', 'source_node_id': 'n-' + 'b' * 12, 'artifact_id': 'a' * 64,
                'content_sha256': 'c' * 64, 'files': [{'path': 'model/encoder.pt', 'sha256': 'd' * 64}],
                'purpose': 'initialize the encoder'}
        for broken in ({**good, 'artifact_id': 'latest'}, {**good, 'files': [{'path': '/abs/encoder.pt', 'sha256': 'd' * 64}]},
                       {**good, 'files': [{'path': '../encoder.pt', 'sha256': 'd' * 64}]}, {**good, 'unlabeled': True}):
            with self.subTest(broken=broken), self.assertRaises(candidate_bundle.CandidateBundleError):
                candidate_bundle.read_preparation_inputs(self.candidate('checked', [broken]))

    # -- 2. a controlled preparation publishes a trusted artifact; references are checked --

    @unittest.skipUnless(SANDBOX['available'], 'no working namespace sandbox on this host')
    def test_a_controlled_preparation_publishes_an_inheritable_artifact_and_references_are_resolved(self):
        artifact, _ = self.prepare(self.candidate(), controlled=True)
        record = artifact.preparation
        self.assertEqual((record['mechanism'], record['network'], sorted(record['writable'])),
                         ('bubblewrap', 'none', ['artifact', 'scratch']))
        self.assertEqual({item['kind'] for item in record['read_only']}, {'interpreter', 'candidate_bundle', 'corpus'})
        self.assertNotIn(str(self.root), json.dumps(record['read_only']), 'mounted inputs are named, not located')
        self.assertEqual(prepared_artifact.inheritance_status(artifact)[0], True)
        self.assertTrue(artifact.audit_record()['preparation']['inheritable'])
        self.assertEqual(oct(artifact.path.stat().st_mode & 0o777), '0o555')

        legacy, _ = self.prepare(self.candidate('legacy', declare=False), controlled=False)
        self.assertNotEqual(legacy.artifact_id, artifact.artifact_id)
        cases = [
            (declaration(reference(legacy)), 'not inheritable: no controlled preparation record'),
            (declaration(reference(artifact, artifact_id='f' * 64)), 'is not published'),
            (declaration(reference(artifact, content_sha256='f' * 64)), 'content differs'),
            (declaration({**reference(artifact), 'files': [{'path': 'other.pt', 'sha256': 'f' * 64}]}), 'not in the artifact'),
        ]
        for value, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(PreparedArtifactError, message):
                prepared_artifact.resolve_inputs(value, self.cache)
        self.assertEqual(len(prepared_artifact.resolve_inputs(declaration(reference(artifact)), self.cache)), 1)
        with self.assertRaisesRegex(PreparedArtifactError, 'not enabled yet'):
            candidate_execution.preparation_plan(declaration(reference(artifact)), self.cache)
        # The same refusal stops a slot before its Candidate is sealed.
        worktree = self.repo / '.worktrees/slot-0'; worktree.mkdir(parents=True)
        (worktree / 'optimize.py').write_text('pass\n')
        (worktree / candidate_bundle.PREPARATION_INPUTS).write_text(json.dumps(declaration(reference(legacy))))
        with self.assertRaisesRegex(ProtocolError, 'not inheritable'):
            gp.check_preparation_inputs(gp.Paths(self.repo, 'campaign'), {'slot': 0})

    def test_without_a_sandbox_an_ordinary_declaration_runs_uncontrolled_and_inputs_are_refused(self):
        unavailable = {'available': False, 'mechanism': 'bubblewrap', 'reason': 'bwrap is not installed'}
        with mock.patch.object(candidate_execution, 'sandbox_available', return_value=unavailable):
            plan = candidate_execution.preparation_plan(declaration(), self.cache)
            self.assertEqual((plan['declared'], plan['controlled']), (True, False))
            self.assertEqual(candidate_execution.preparation_plan(None, self.cache)['sandbox'], None)
            program = CandidateProgram(entrypoint=self.candidate(), python_executable=Path(sys.executable), controlled=True)
            with self.assertRaisesRegex(CandidateExecutionError, 'needs a sandbox'):
                self.adapter.prepare(PrepareRequest(program=program, corpus=self.corpus, artifact_dir=self.root / 'out',
                                                    stderr_path=self.root / 'prepare.log', device='cpu', timeout_seconds=60))

    # -- 3. reads of scoring data and writes to the artifact are blocked --------------------

    @unittest.skipUnless(SANDBOX['available'], 'no working namespace sandbox on this host')
    def test_scoring_reads_and_session_write_back_are_blocked_and_self_claims_grant_nothing(self):
        artifact, program = self.prepare(self.candidate(), controlled=True)
        seen = json.loads((artifact.path / 'probes.json').read_text())
        self.assertEqual(set(seen.values()), {'FileNotFoundError'}, f'controlled preparation saw {seen}')
        self.assertEqual((artifact.path / 'weights.txt').read_text(), self.corpus.read_text(), 'the corpus is readable')

        session = self.adapter.start_objective(ObjectiveSessionRequest(
            objective='probe', program=program, corpus=self.corpus, artifact_dir=artifact.path,
            stderr_path=self.root / 'session.log', device='cpu'))
        session.finish_after_stop(60); session.close()
        outcome = json.loads((self.root / 'session.log').read_text())
        self.assertEqual(outcome, {'write': 'OSError', 'chmod': 'OSError'})
        self.assertFalse((artifact.path / 'learned.txt').exists())
        self.assertEqual(prepared_artifact.load(self.cache, artifact.artifact_id).content_sha256, artifact.content_sha256)

        # The uncontrolled protocol reads what it likes; its artifact, and its
        # own eligibility.json claim, therefore grant nothing.
        legacy, _ = self.prepare(self.candidate('legacy', declare=False), controlled=False)
        self.assertIn('readable', json.loads((legacy.path / 'probes.json').read_text()).values())
        self.assertEqual(prepared_artifact.inheritance_status(legacy),
                         (False, 'no controlled preparation record (an uncontrolled or legacy artifact)'))


SMOKE_CANDIDATE = """import argparse, json, sys
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode')
    parser.add_argument('--corpus')
    parser.add_argument('--artifact-dir', required=True)
    parser.add_argument('--seed')
    parser.add_argument('--device')
    args = parser.parse_args()
    if args.mode == 'prepare':
        Path(args.artifact_dir, 'vocabulary.json').write_text(json.dumps(sorted(set(Path(args.corpus).read_text()))))
        return
    count = 0
    for line in sys.stdin:
        message = json.loads(line)
        if message['type'] == 'stop':
            break
        if message['type'] == 'init':
            batch = message['suggestion_batch_size']
        if message['type'] in {'init', 'observe'} and message['budget_remaining'] > 0:
            smiles = ['C' * (12 + count + i) + 'O' for i in range(batch)]
            count += batch
            print(json.dumps({'type': 'suggest', 'smiles': smiles}), flush=True)

if __name__ == '__main__':
    main()
"""


class ControlledEvaluatorTest(unittest.TestCase):
    """The evaluator's own preparation path, on the fake oracle, with no real oracle call."""

    def setUp(self):
        import shutil
        self.repo = Path(__file__).resolve().parents[1]
        self.evaluator = self.repo / '.evaluator-venv/bin/python'
        self.uv = shutil.which('uv') or str(Path.home() / '.local/bin/uv')
        if not self.evaluator.is_file() or not Path(self.uv).is_file() or not SANDBOX['available']:
            self.skipTest('the bootstrap evaluator, uv and a namespace sandbox are required')
        handle = tempfile.TemporaryDirectory(prefix='prep-eval-'); self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)
        self.source = self.root / 'candidate/optimize.py'; self.source.parent.mkdir()
        self.source.write_text(SMOKE_CANDIDATE)
        data = self.root / 'data'; data.mkdir()
        initial = ['C' * size for size in range(1, 11)]
        (data / 'initial_smiles.json').write_text(json.dumps({'smiles': initial}))
        (data / 'manifest.json').write_text(json.dumps({'synthetic': True}))
        (data / 'guacamol_v1_train.smiles').write_text('\n'.join(initial) + '\n')
        import subprocess
        self.environment = self.root / 'candidate-venv'
        subprocess.run([self.uv, 'venv', '--python', sys.executable, str(self.environment)], check=True, capture_output=True)

    def evaluate(self, inputs):
        import subprocess
        (self.source.parent / candidate_bundle.PREPARATION_INPUTS).write_text(json.dumps(declaration(*inputs)))
        output = self.root / f'smoke-{len(inputs)}'
        done = subprocess.run([
            str(self.evaluator), str(self.repo / 'evaluate.py'), '--candidate', str(self.source),
            '--candidate-python', str(self.environment / 'bin/python'), '--config', str(self.repo / 'benchmark_tasks.json'),
            '--data-dir', str(self.root / 'data'), '--output-dir', str(output), '--device', 'cpu', '--smoke',
            '--suggestion-batch-size', '1', '--task-timeout-seconds', '30', '--prepare-timeout-seconds', '30',
            '--session-root', str(self.root / 'sessions'), '--artifact-cache', str(self.root / 'prepared'),
        ], text=True, capture_output=True, timeout=180)
        return done, json.loads((output / 'summary.json').read_text()), json.loads((output / 'candidate_execution.json').read_text()), output

    def test_a_declared_candidate_prepares_and_runs_in_the_sandbox_and_bad_inputs_stop_it_first(self):
        done, summary, audit, _ = self.evaluate([])
        self.assertEqual((done.returncode, summary['status']), (0, 'ok'), done.stdout + done.stderr)
        self.assertEqual((audit['preparation']['declared'], audit['preparation']['controlled']), (True, True))
        self.assertTrue(audit['prepared_artifact']['preparation']['inheritable'])
        missing = {'name': 'encoder', 'source_node_id': 'n-' + 'a' * 12, 'artifact_id': 'f' * 64,
                   'content_sha256': 'f' * 64, 'files': [{'path': 'w.pt', 'sha256': 'f' * 64}], 'purpose': 'initialize'}
        done, summary, _, output = self.evaluate([missing])
        self.assertEqual((summary['status'], summary['error_kind']), ('buggy', 'preparation_inputs'))
        self.assertIn('is not published', summary['error'])
        self.assertFalse((output / 'candidate_prepare.log').exists(), 'refused before any preparation ran')


if __name__ == '__main__':
    unittest.main()
