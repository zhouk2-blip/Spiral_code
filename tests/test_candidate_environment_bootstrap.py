"""Construction helpers accept the layout produced by bootstrap."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from src.evaluator import candidate_bundle
from src.candidate import candidate_asset, candidate_environment, candidate_snapshot, wheelhouse
from gitpush import node_archive
from src.protocol.policy_core import read_json, write_json
from tests import test_candidate_bundles


class BootstrapBuildTargetTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.worktree = self.repo / ".worktrees/slot-0"
        self.staging = self.worktree / "runs/staging"
        self.staging.mkdir(parents=True)
        (self.worktree / "optimize.py").write_text("pass\n")
        self.settings = self.repo / "runs/test/policy/settings.json"
        write_json(self.settings, {"run_tag": "test", "execution_slot_count": 1})
        self.ticket = self.repo / ".slots/slot-0.ticket.json"
        write_json(self.ticket, {"run_tag": "test", "ticket": {"kind": "improve"},
                   "stage_profile": {"stage": "research_in_depth"}})

    def test_actual_bootstrap_layout_is_a_valid_build_target(self):
        worktree, staging, reservation, settings = candidate_environment.build_target(
            self.repo, self.worktree, "test")
        self.assertEqual(worktree, self.worktree)
        self.assertEqual(staging, self.staging)
        self.assertEqual(reservation["run_tag"], "test")
        self.assertEqual(settings, read_json(self.settings))
        self.assertFalse((self.repo / "runs/test/campaign.json").exists())

    def test_legacy_metadata_remains_supported(self):
        self.settings.unlink()
        legacy = {"torch_index_url": "https://example.invalid/legacy-wheels"}
        write_json(self.repo / "runs/test/campaign.json", legacy)
        self.assertEqual(candidate_environment.build_target(self.repo, self.worktree, "test")[3], legacy)

    def test_canonical_settings_take_priority(self):
        write_json(self.repo / "runs/test/campaign.json", {"unrelated": "old metadata"})
        self.assertEqual(candidate_environment.build_target(self.repo, self.worktree, "test")[3],
                         read_json(self.settings))

    def test_missing_campaign_is_rejected(self):
        self.settings.unlink()
        with self.assertRaisesRegex(ValueError, "campaign or reserved ticket is missing"):
            candidate_environment.build_target(self.repo, self.worktree, "test")

    def test_missing_reservation_is_rejected(self):
        self.ticket.unlink()
        with self.assertRaisesRegex(ValueError, "campaign or reserved ticket is missing"):
            candidate_environment.build_target(self.repo, self.worktree, "test")

    def test_other_campaign_reservation_is_rejected(self):
        write_json(self.ticket, {"run_tag": "other", "ticket": {"kind": "improve"}})
        with self.assertRaisesRegex(ValueError, "different campaign"):
            candidate_environment.build_target(self.repo, self.worktree, "test")

    def test_formal_and_replication_freezes_remain_enforced(self):
        for marker in ("candidate-seal.json", "seed-0/summary.json", "seed-0/execution.json"):
            path = self.staging / marker
            path.parent.mkdir(exist_ok=True)
            path.write_text("{}")
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "frozen"):
                candidate_environment.build_target(self.repo, self.worktree, "test")
            path.unlink()
        for kind in ("baseline", "replication"):
            write_json(self.ticket, {"run_tag": "test", "ticket": {"kind": kind}})
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "frozen"):
                candidate_environment.build_target(self.repo, self.worktree, "test")

    def test_asset_cli_registers_verified_fixture_under_bootstrap_layout(self):
        data = b"Synthetic no-oracle model fixture."
        digest = hashlib.sha256(data).hexdigest()
        source = "https://example.invalid/models/v1/model.ckpt"
        response = io.BytesIO(data)
        response.geturl = lambda: source
        argv = ["candidate_asset.py", "add", str(self.worktree), "test",
                "--name", "surrogate", "--filename", "model.ckpt",
                "--source", source, "--sha256", digest, "--revision", "v1",
                "--license", "Synthetic test fixture",
                "--training-data", "Synthetic unit-test fixture with no benchmark observations.",
                "--purpose", "Exercise verified asset registration.", "--no-benchmark-labels"]
        with patch.object(candidate_asset, "REPO", self.repo), patch.object(sys, "argv", argv), \
                patch.object(candidate_asset.urllib.request, "urlopen", return_value=response):
            candidate_asset.main()
        assets = candidate_bundle.read_assets(self.worktree / "optimize.py")
        self.assertEqual(assets[0]["sha256"], digest)
        verified = candidate_bundle.verify_assets(self.worktree / "optimize.py", self.repo / ".candidate-assets", allowed=True)
        self.assertEqual(Path(verified["surrogate"]).read_bytes(), data)
        self.assertFalse((self.repo / "runs/test/campaign.json").exists())


class BootstrapEnvironmentIntegrationTest(test_candidate_bundles.NodeEnvironmentTest):
    def setUp(self):
        super().setUp()
        (self.repo / "runs/test/campaign.json").unlink()
        write_json(self.repo / "runs/test/policy/settings.json", {"run_tag": "test"})

    def test_child_executes_inherited_model_architecture_and_dependencies_in_its_own_uv_environment(self):
        uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
        if not Path(uv).is_file():
            self.skipTest("uv is unavailable")
        downloads = self.repo / "downloads"
        downloads.mkdir()
        for version in ("1.0.0", "2.0.0"):
            self.wheel(downloads, "spiral-base-dep", version)
        wheelhouse.ingest_wheels(downloads, self.repo / "runs/test/wheelhouse")
        (self.worktree / "requirements.in").write_text("spiral-base-dep==2.0.0\n")
        external = self.worktree / "external"
        external.mkdir()
        (external / "__init__.py").write_text("")
        write_json(external / "config.json", {"layers": [2, 3]})
        (external / "model.py").write_text('''import json
from pathlib import Path
import spiral_base_dep

class Model:
    def __init__(self):
        self.layers = json.loads(Path(__file__).with_name("config.json").read_text())["layers"]

    def predict(self, asset):
        return sum(self.layers) * len(Path(asset).read_bytes())
''')
        (self.worktree / "optimize.py").write_text("from external.model import Model\n")
        self.root = self.worktree
        cache, _, asset = test_candidate_bundles.CandidateBundleTest.model_asset(self)
        shared_assets = self.repo / ".candidate-assets"
        shutil.move(cache, shared_assets)
        parent_env = self.staging / ".venv"
        subprocess.run([uv, "venv", "--python", sys.executable, str(parent_env)],
                       check=True, capture_output=True)
        candidate_environment.sync_node(self.repo, self.worktree, "test", offline=True)
        candidate_snapshot.seal(self.worktree, "research_in_depth", shared_assets)
        parent_lock = (self.staging / "requirements.lock").read_bytes()
        parent_code = candidate_bundle.code_hash(self.worktree / "optimize.py", parent_lock)
        archive = self.repo / "runs/test/nodes/parent"
        candidate_bundle.snapshot(self.worktree / "optimize.py", archive)
        (archive / "requirements.lock").write_bytes(parent_lock)
        write_json(archive / "result.json", {"code_hash": parent_code})

        child = self.repo / ".worktrees/slot-1"
        node_archive.inherit(archive, child)
        write_json(self.repo / ".slots/slot-1.ticket.json", {
            "run_tag": "test", "ticket": {"kind": "improve"},
            "stage_profile": {"stage": "research_in_depth"}})
        child_env = child / "runs/staging/.venv"
        subprocess.run([uv, "venv", "--python", sys.executable, str(child_env)],
                       check=True, capture_output=True)
        candidate_environment.sync_node(self.repo, child, "test", offline=True)
        self.assertEqual((child / "runs/staging/requirements.lock").read_bytes(), parent_lock)
        self.assertEqual(candidate_bundle.code_hash(child / "optimize.py", parent_lock), parent_code)
        for name in ("external/model.py", "external/config.json", "requirements.in", "assets.json"):
            self.assertEqual((child / name).read_bytes(), (self.worktree / name).read_bytes())

        def execute(root, environment):
            paths = candidate_bundle.verify_assets(root / "optimize.py", shared_assets, allowed=True)
            code = ('import json, sys, external.model as model; '
                    'print(json.dumps({"prefix": sys.prefix, "module": model.__file__, '
                    '"version": model.spiral_base_dep.version, '
                    '"value": model.Model().predict(sys.argv[1])}))')
            return json.loads(subprocess.check_output(
                [str(environment / "bin/python"), "-c", code, paths["surrogate"]], cwd=root, text=True))

        parent = execute(self.worktree, parent_env)
        inherited = execute(child, child_env)
        self.assertNotEqual(parent["prefix"], inherited["prefix"])
        self.assertEqual(inherited["prefix"], str(child_env))
        self.assertEqual(inherited["module"], str(child / "external/model.py"))
        self.assertEqual(inherited["version"], "2.0.0")
        self.assertEqual(inherited["value"], 5 * asset["size"])
        candidate_environment.sync_node(self.repo, child, "test", addition="spiral-base-dep==1.0.0", offline=True)
        write_json(child / "external/config.json", {"layers": [7]})
        changed = execute(child, child_env)
        self.assertEqual(changed["version"], "1.0.0")
        self.assertEqual(changed["value"], 7 * asset["size"])
        self.assertEqual(execute(self.worktree, parent_env), parent)
        self.assertEqual((self.staging / "requirements.lock").read_bytes(), parent_lock)

    def test_freeze_roundtrip_seals_prefix_named_dependencies_without_weakening_version_guard(self):
        uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
        if not Path(uv).is_file():
            self.skipTest("uv is unavailable")
        downloads = self.repo / "downloads"
        downloads.mkdir()
        for name in ("spiral-pydantic", "spiral-pydantic-core", "spiral-pydantic-settings"):
            self.wheel(downloads, name, "1.0.0")
        house = self.repo / "runs/test/wheelhouse"
        wheelhouse.ingest_wheels(downloads, house)
        declaration = "spiral-pydantic\nspiral-pydantic-core\nspiral-pydantic-settings\n"
        (self.worktree / "requirements.in").write_text(declaration)
        environment = self.staging / ".venv"
        subprocess.run([uv, "venv", "--python", sys.executable, str(environment)],
                       check=True, capture_output=True)
        candidate_environment.sync_node(self.repo, self.worktree, "test", offline=True)
        lock = self.staging / "requirements.lock"
        resolved = lock.read_bytes()
        ready = read_json(self.staging / "environment-build.json")
        installed = subprocess.check_output([uv, "pip", "freeze", "--python", str(environment / "bin/python")])
        self.assertEqual(set(installed.splitlines()), set(resolved.splitlines()))
        lock.write_bytes(installed)
        candidate_environment.normalize_lock(lock)
        self.assertEqual(lock.read_bytes(), resolved)
        self.assertEqual(read_json(self.staging / "environment-build.json"), ready)
        candidate_snapshot.seal(self.worktree, "research_in_depth", self.repo / ".candidate-assets")
        lock.write_text(lock.read_text().replace("==1.0.0", "==2.0.0", 1))
        candidate_environment.normalize_lock(lock)
        with self.assertRaisesRegex(ValueError, "environment declaration changed"):
            candidate_snapshot.seal(self.worktree, "research_in_depth", self.repo / ".candidate-assets")

    def inspect_online_index(self, expected):
        downloads = self.repo / "downloads"
        downloads.mkdir()
        self.wheel(downloads, "spiral-base-dep", "1.0.0")
        wheelhouse.ingest_wheels(downloads, self.repo / "runs/test/wheelhouse")
        (self.worktree / "requirements.in").write_text("spiral-base-dep\n")
        interpreter = self.staging / ".venv/bin/python"
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text("fixture; never executed")

        class StopBeforeNetwork(RuntimeError):
            pass

        commands = []

        def inspect(command, **kwargs):
            commands.append(command)
            raise StopBeforeNetwork()

        with patch.object(candidate_environment.subprocess, "run", side_effect=inspect), \
                self.assertRaises(StopBeforeNetwork):
            candidate_environment.sync_node(self.repo, self.worktree, "test")
        self.assertEqual(len(commands), 1)
        command = commands[0]
        self.assertEqual(command[command.index("--extra-index-url") + 1], expected)

    def test_online_index_uses_bootstrap_default_without_metadata_key(self):
        with patch.dict(os.environ):
            os.environ.pop("TORCH_INDEX_URL", None)
            self.inspect_online_index("https://download.pytorch.org/whl/cu121")

    def test_online_index_honors_bootstrap_environment_override(self):
        with patch.dict(os.environ, {"TORCH_INDEX_URL": "https://example.invalid/custom-wheels"}):
            self.inspect_online_index("https://example.invalid/custom-wheels")

    def test_empty_bootstrap_override_uses_default_index(self):
        with patch.dict(os.environ, {"TORCH_INDEX_URL": ""}):
            self.inspect_online_index("https://download.pytorch.org/whl/cu121")
