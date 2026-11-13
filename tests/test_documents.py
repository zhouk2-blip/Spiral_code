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
ROLE_RULES = sorted((REPO_ROOT / "src" / "tool" / "roles").glob("*.md"))
SHARED_RULES = [REPO_ROOT / "src" / "tool" / "shared_rules.md", REPO_ROOT / "src" / "tool" / "ticket_roles.md",
                *ROLE_RULES]
#: The sections every agent prompt has, in this order.
PROMPT_SECTIONS = ("# Role", "# Read first", "# Input", "# Do", "# Output", "# Never")
#: A prompt is a page a person reads; field rules belong in the files it names.
PROMPT_LINE_LIMIT = 200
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
    """Each agent prompt says what the role is for and what it hands over.

    Rules several roles share, and a role's field rules, are written once under
    `src/tool/` and named under "Read first"; nothing is copied into a prompt.
    """

    def agents(self) -> list[Path]:
        agents = sorted(AGENT_DIR.glob("*.md"))
        self.assertTrue(agents)
        return agents

    def section(self, text: str, heading: str) -> str:
        start = text.index(f"\n{heading}")
        end = text.find("\n# ", start + 1)
        return text[start:end if end != -1 else len(text)]

    def test_every_agent_has_the_same_readable_shape(self) -> None:
        for path in self.agents():
            text = path.read_text(encoding="utf-8")
            headings = [line for line in text.splitlines() if line.startswith("# ")]
            order = [next((h for h in headings if h.startswith(s)), None) for s in PROMPT_SECTIONS]
            self.assertNotIn(None, order, f"{path.name} lacks one of {PROMPT_SECTIONS}")
            self.assertEqual(order, [h for h in headings if h in order],
                             f"{path.name} does not keep the sections in order")
            self.assertLessEqual(len(text.splitlines()), PROMPT_LINE_LIMIT,
                                 f"{path.name} outgrew a readable prompt; move field rules to src/tool/roles/")
            self.assertNotIn("<!-- BEGIN", text, f"{path.name} still carries a copied block")
            self.assertNotIn("agent_contracts/", text, f"{path.name} still points at a separate contract")

    def test_every_agent_states_its_handoff(self) -> None:
        """The Role section shows who hands the role its work and who receives the answer."""
        for path in self.agents():
            role = self.section(path.read_text(encoding="utf-8"), "# Role")
            self.assertIn("```text", role, f"{path.name} does not draw its handoff")
            self.assertIn("──▶", role, f"{path.name} does not draw its handoff")

    def test_every_agent_names_the_rules_it_must_read(self) -> None:
        for path in self.agents():
            read_first = self.section(path.read_text(encoding="utf-8"), "# Read first")
            required = ["src/tool/shared_rules.md"]
            if path.stem in {"draft", "improve", "debug"}:
                required.append("src/tool/ticket_roles.md")
            if (REPO_ROOT / "src" / "tool" / "roles" / path.name).is_file():
                required.append(f"src/tool/roles/{path.name}")
            for source in required:
                self.assertIn(f"`{source}`", read_first, f"{path.name} does not tell its agent to read {source}")

    def test_every_role_reference_belongs_to_an_agent(self) -> None:
        for path in ROLE_RULES:
            self.assertTrue((AGENT_DIR / path.name).is_file(), f"{path.name} has no agent that reads it")


if __name__ == "__main__":
    unittest.main()
