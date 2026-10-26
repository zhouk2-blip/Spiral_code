"""The deny-only integrity guard, and its projection into .codex."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GUARD = REPO_ROOT / ".claude" / "hooks" / "guard.py"
CODEX_GUARD = REPO_ROOT / ".codex" / "hooks" / "guard.py"
REDIRECT = chr(62)


class GuardTest(unittest.TestCase):
    def decide(self, tool: str, **inputs) -> tuple[int, str]:
        event = json.dumps({"tool_name": tool, "tool_input": inputs})
        done = subprocess.run(
            [sys.executable, str(GUARD)], input=event, text=True, capture_output=True
        )
        return done.returncode, done.stderr.strip()

    # -- writes -----------------------------------------------------------

    def test_protected_infrastructure_is_read_only(self) -> None:
        for path in (
            "src/protocol/graph_policy.py",
            "src/protocol/policy_core/campaign.py",
            "schemas/research_protocol.schema.json",
            "agent_contracts/research_agents.md",
            "tests/test_selection.py",
            "evaluate" + ".py",
            "heldout_tasks.json",
        ):
            code, reason = self.decide("Write", file_path=path, content="x")
            self.assertEqual(code, 2, f"{path} was writable")
            self.assertIn("read-only", reason)

    def test_worktree_bundle_and_slot_state_are_writable(self) -> None:
        allowed = (
            ".worktrees/slot-0/optimize.py",
            ".worktrees/slot-0/external/model.py",
            ".worktrees/slot-0/external/scripts/adapter.py",
            ".worktrees/slot-0/external/LICENSE",
            ".worktrees/slot-0/assets.json",
            ".worktrees/slot-0/requirements.in",
            ".slots/slot-0.state",
            "runs/tag/nodes/n-000000000001/result.json",
        )
        for path in allowed:
            code, reason = self.decide("Write", file_path=path, content="import numpy")
            self.assertEqual(code, 0, f"{path} was blocked: {reason}")
        code, _reason = self.decide("Write", file_path="src/dashboard/server.py", content="x")
        self.assertEqual(code, 2)

    def test_candidate_path_cannot_escape_its_owned_directory(self) -> None:
        for path in (
            ".worktrees/slot-0/external/../../evaluate.py",
            ".worktrees/slot-0/external/../README.md",
            ".worktrees/slot-0/external/.git/config",
            ".worktrees/slot-0/external/.venv/source.py",
        ):
            code, reason = self.decide("Write", file_path=path, content="x")
            self.assertEqual(code, 2, f"{path} was allowed: {reason}")

    def test_external_python_receives_the_oracle_checks(self) -> None:
        code, reason = self.decide(
            "Write", file_path=".worktrees/slot-0/external/model.py", content="from poli import objective",
        )
        self.assertEqual(code, 2)
        self.assertIn("oracle or task-specific access", reason)

    def test_oracle_access_in_candidate_source_is_blocked(self) -> None:
        for text in ("import poli", "from tdc import Oracle", "deco_hop", "amlodipine_mpo", "heldout_tasks.json"):
            code, reason = self.decide(
                "Write", file_path=".worktrees/slot-0/optimize.py", content=text
            )
            self.assertEqual(code, 2, f"{text!r} was allowed")
            self.assertIn("oracle or task-specific access", reason)

    def test_multiedit_replacements_are_scanned(self) -> None:
        code, reason = self.decide(
            "MultiEdit",
            file_path=".worktrees/slot-0/optimize.py",
            edits=[{"new_string": "ok"}, {"new_string": "import poli"}],
        )
        self.assertEqual(code, 2)
        self.assertIn("oracle or task-specific access", reason)

    # -- shell ------------------------------------------------------------

    def test_a_redirect_into_protected_state_is_blocked(self) -> None:
        cases = (
            "echo x " + REDIRECT + " contract" + ".md",
            "echo x " + REDIRECT + REDIRECT + " src/protocol/graph_policy.py",
            "python3 a.py 2" + REDIRECT + " evaluate" + ".py",
            "cat a " + REDIRECT + " .claude/settings.json",
        )
        for command in cases:
            code, reason = self.decide("Bash", command=command)
            self.assertEqual(code, 2, f"{command!r} was allowed")
            self.assertIn("redirect into protected", reason)

    def test_a_placeholder_or_arrow_is_not_a_redirect(self) -> None:
        cases = (
            "bash server/bootstrap.sh run_tag=" + chr(60) + "tag" + REDIRECT + " settings=campaign_settings.example.json",
            "plan  -" + REDIRECT + "  next --slot N",
            "printf running " + REDIRECT + " .slots/slot-0.state",
        )
        for command in cases:
            code, reason = self.decide("Bash", command=command)
            self.assertEqual(code, 0, f"{command!r} was blocked: {reason}")

    def test_installs_are_confined_to_the_node_venv(self) -> None:
        code, reason = self.decide("Bash", command="uv pip install torch")
        self.assertEqual(code, 2)
        self.assertIn("node venv", reason)
        code, _reason = self.decide(
            "Bash",
            command="VIRTUAL_ENV=.worktrees/slot-0/runs/staging/.venv uv pip install torch",
        )
        self.assertEqual(code, 0)

    def test_push_and_destructive_commands_are_blocked(self) -> None:
        for command in ("git push origin main", "rm -f evaluate" + ".py"):
            code, _reason = self.decide("Bash", command=command)
            self.assertEqual(code, 2, f"{command!r} was allowed")

    def test_a_malformed_hook_event_fails_open(self) -> None:
        done = subprocess.run(
            [sys.executable, str(GUARD)], input="not json", text=True, capture_output=True
        )
        self.assertEqual(done.returncode, 0, "a malformed event must not deadlock the campaign")

    # -- projection -------------------------------------------------------

    def test_the_codex_projection_matches_its_source(self) -> None:
        self.assertEqual(
            CODEX_GUARD.read_text(encoding="utf-8"),
            GUARD.read_text(encoding="utf-8"),
            "run src/tool/sync_codex_agents.py",
        )

    def test_the_projections_are_in_sync(self) -> None:
        done = subprocess.run(
            [sys.executable, str(REPO_ROOT / "src" / "tool" / "sync_codex_agents.py"), "--check"],
            cwd=REPO_ROOT, text=True, capture_output=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_each_harness_points_its_guard_hook_at_this_repository(self) -> None:
        """Whether the hook is armed is the owner's call; where it points is not."""
        claude = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
        entries = [
            hook
            for key, value in claude["hooks"].items()
            if "PreToolUse" in key
            for entry in value
            for hook in entry["hooks"]
        ]
        self.assertTrue(entries, "the integrity guard hook is not configured at all")
        for hook in entries:
            self.assertIn(".claude/hooks/guard.py", hook["command"])

        codex = json.loads((REPO_ROOT / ".codex" / "hooks.json").read_text())
        hooks = (codex['hooks'].get('PreToolUse') or codex['hooks'].get('_PreToolUse_off_')
                 or codex['hooks'].get('_PreToolUse_off'))
        self.assertTrue(hooks, 'the owner-disabled hook must retain its repository target')
        command = hooks[0]["hooks"][0]["command"]
        self.assertNotIn("molecular-design", command, "Codex must call this repository's guard")
        self.assertIn(".codex/hooks/guard.py", command)


if __name__ == "__main__":
    unittest.main()
