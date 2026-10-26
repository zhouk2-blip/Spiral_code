"""The documents agents are told to read must exist and must carry the rules.

A contract that points at a deleted file, or a hard constraint that survives only
inside one agent's prompt, both fail silently at runtime. These check neither
happens again.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = REPO_ROOT / ".claude" / "agents"
SHARED_RULES = [REPO_ROOT / "src" / "tool" / "shared_rules.md", REPO_ROOT / "src" / "tool" / "ticket_roles.md"]
REFERENCE = re.compile(r"`([A-Za-z0-9_./-]+\.(?:md|py|json))`")


#: Paths a campaign creates at runtime rather than paths committed to the repo.
GENERATED = (".slots/", "runs/", ".worktrees/", "seed-", "optimize.py")


def referenced_files(text: str) -> set[str]:
    """Repository paths a document tells a reader to open."""
    return {
        match
        for match in REFERENCE.findall(text)
        if ("/" in match or match.endswith(".md")) and not match.startswith(GENERATED)
    }


COMMAND_DIR = REPO_ROOT / ".claude" / "commands"
CLI_CALL = re.compile(r"graph_policy\.py ([a-z][a-z-]*)")
SHELL_CALL = re.compile(r"((?:server|gitpush|src/candidate)/[a-z_]+\.sh)")


class DocumentReferenceTest(unittest.TestCase):
    def sources(self) -> list[Path]:
        return (
            sorted(AGENT_DIR.glob("*.md"))
            + sorted(COMMAND_DIR.glob("*.md"))
            + SHARED_RULES + [REPO_ROOT / "README.md", REPO_ROOT / "src" / "tool" / "program.md",
               REPO_ROOT / "src" / "tool" / "contract.md"]
        )

    def test_every_documented_command_exists(self) -> None:
        """A runbook that names a removed subcommand is worse than no runbook."""
        import subprocess
        import sys

        listing = subprocess.run(
            [sys.executable, str(REPO_ROOT / "src" / "protocol" / "graph_policy.py"), "--help"],
            text=True, capture_output=True, check=False,
        ).stdout
        available = set(re.findall(r"^\s{4}([a-z][a-z-]+)\s{2,}", listing, re.MULTILINE))
        self.assertIn("plan", available, "could not read the CLI subcommands")
        for path in self.sources():
            for command in set(CLI_CALL.findall(path.read_text(encoding="utf-8"))):
                self.assertIn(
                    command, available,
                    f"{path.relative_to(REPO_ROOT)} documents `graph_policy.py {command}`, "
                    "which the CLI does not offer",
                )

    def test_every_documented_script_exists(self) -> None:
        for path in self.sources():
            for script in set(SHELL_CALL.findall(path.read_text(encoding="utf-8"))):
                self.assertTrue(
                    (REPO_ROOT / script).is_file(),
                    f"{path.relative_to(REPO_ROOT)} calls {script}, which does not exist",
                )

    def test_every_referenced_document_exists(self) -> None:
        for path in self.sources():
            for reference in referenced_files(path.read_text(encoding="utf-8")):
                target = REPO_ROOT / reference
                if any(part in reference for part in ("RUN_TAG", "NNNN", "LINEAGE", "*")):
                    continue
                self.assertTrue(
                    target.exists(),
                    f"{path.relative_to(REPO_ROOT)} points at {reference}, which does not exist",
                )

    def test_no_document_survives_only_in_an_agent_prompt(self) -> None:
        """A hard protocol constraint belongs in contract.md, not one prompt."""
        contract = (REPO_ROOT / "src" / "tool" / "contract.md").read_text(encoding="utf-8")
        for rule, phrase in (
            ("de novo generation", "de novo generation"),
            ("oracle budget per task", "300 valid unique oracle calls"),
            ("batch size comes from init", "announced in `init`"),
            ("cooperative trust model", "cooperative-Candidate trust model"),
        ):
            self.assertIn(phrase, contract, f"contract.md no longer states the {rule} rule")

    def test_the_blueprint_replaces_a_generic_workflow_document(self) -> None:
        self.assertFalse(
            (REPO_ROOT / "workflow.md").exists(),
            "a generic workflow document competes with the method-specific Layer Blueprint",
        )
        blueprint = (AGENT_DIR / "blueprint.md").read_text(encoding="utf-8")
        self.assertIn("is an example", blueprint, "the blueprint role must reject a template")
        draft = (AGENT_DIR / "draft.md").read_text(encoding="utf-8")
        self.assertIn("no generic implementation template", draft)



class AgentPromptTest(unittest.TestCase):
    """Each agent file is a complete prompt; shared rules reach it as generated blocks."""

    def test_every_agent_carries_the_rules_its_role_shares(self) -> None:
        agents = sorted(AGENT_DIR.glob("*.md"))
        self.assertTrue(agents)
        for path in agents:
            text = path.read_text(encoding="utf-8")
            sources = ["src/tool/shared_rules.md"]
            if path.stem in {"draft", "improve", "debug"}:
                sources.append("src/tool/ticket_roles.md")
            for source in sources:
                self.assertIn(f"<!-- BEGIN {source}:", text, f"{path.name} lacks the {source} block")
                self.assertIn(f"<!-- END {source} -->", text, f"{path.name} lacks the {source} block")
            self.assertIn("## Contract", text, f"{path.name} lacks its own contract")
            self.assertNotIn("agent_contracts/", text, f"{path.name} still points at a separate contract")


if __name__ == "__main__":
    unittest.main()
