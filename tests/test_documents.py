"""The documents agents are told to read must exist and must carry the rules.

A contract that points at a deleted file, or a hard constraint that survives only
inside one agent's prompt, both fail silently at runtime. These check neither
happens again.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = REPO_ROOT / ".claude" / "agents"
ROLE_RULES = sorted((REPO_ROOT / "src" / "tool" / "roles").glob("*.md"))
#: The rule files prompts name under "Read first": one per role, none shared.
RULE_FILES = list(ROLE_RULES)
#: Rule files several roles once read. Each role now states its own job.
REMOVED_SHARED_RULES = ("shared_rules.md", "ticket_roles.md")
#: The roles `policy_core.anonymity.DESIGN_ROLES` hands labelled requests.
DESIGN_ROLES = ("idea", "draft", "improve", "debug", "search_policy")
#: The sections every agent prompt has, in this order.
PROMPT_SECTIONS = ("# Role", "# Read first", "# Input", "# Do", "# Output", "# Never")
#: A prompt is a page a person reads; field rules belong in the files it names.
PROMPT_LINE_LIMIT = 160
#: The payload each JSON skeleton in a prompt's Output section shows, in order.
OUTPUT_SKELETONS = {
    "idea": ("idea_output",), "draft": ("draft_output",), "improve": ("improve_output",),
    "debug": ("debug_output",), "analyze": ("analyze_output",), "blueprint": ("blueprint_output",),
    "curate": ("curate_report",), "search_policy": (),
}
REFERENCE = re.compile(r"`([A-Za-z0-9_./-]+\.(?:md|py|json))`")


def filled(value, key=None):
    """A skeleton with each placeholder replaced by a value of the shape it stands for."""
    if isinstance(value, dict):
        return {name: filled(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [filled(item, key) for item in value]
    if not isinstance(value, str):
        return value
    if key in {"node_id", "parent_node_id", "selected_anchor"} or value == "n-...":
        return "n-000000000001"
    if key in {"intent_hash", "method_account_revision", "reuse_revision"}:
        return "a" * 64
    if key in {"lineage_id", "layer_id"}:
        return {"lineage_id": "L01", "layer_id": "layer_id"}[key]
    if value.startswith("h-"):
        return "h-example"
    if " | " in value:
        return value.split(" | ")[0]
    if "..." in value or " " in value:
        return value + " (placeholder prose, long enough for any minimum length)"
    return value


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
            + RULE_FILES + [REPO_ROOT / "README.md", REPO_ROOT / "src" / "tool" / "program.md",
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
    """Each agent prompt states its own job: its handoff, its request, its answer.

    Only the exact rules behind a refused answer live outside a prompt, one file
    per role under `src/tool/roles/`. No rule file is shared between roles.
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
            required = []
            if (REPO_ROOT / "src" / "tool" / "roles" / path.name).is_file():
                required.append(f"src/tool/roles/{path.name}")
            for source in required:
                self.assertIn(f"`{source}`", read_first, f"{path.name} does not tell its agent to read {source}")

    def test_every_agent_reads_and_answers_its_own_request(self) -> None:
        """With no rule file shared between roles, each prompt carries how to open its request."""
        for name in REMOVED_SHARED_RULES:
            self.assertFalse(
                (REPO_ROOT / "src" / "tool" / name).exists(),
                f"{name}: a rule file several roles read competes with each role's own prompt",
            )
        for path in self.agents():
            text = path.read_text(encoding="utf-8")
            self.assertIn("graph_policy.py task-input --run-tag RUN_TAG --ref REF ",
                          self.section(text, "# Input"),
                          f"{path.name} does not say how to read its request")
            output = self.section(text, "# Output")
            self.assertIn("/output_example" if path.stem == "search_policy" else "```json", output, f"{path.name} does not show the JSON it returns")
            self.assertIn("`response_path`", output, f"{path.name} does not say where its answer goes")
            self.assertIn("correct it at the same path", output,
                          f"{path.name} does not say what to do with a refused answer")

    def test_every_output_skeleton_is_a_valid_payload(self) -> None:
        """The JSON a prompt shows is the shape trusted code accepts, field for field."""
        from src.protocol.policy_core import validate_payload

        for path in self.agents():
            output = self.section(path.read_text(encoding="utf-8"), "# Output")
            blocks = re.findall(r"```json\n(.*?)```", output, re.S)
            kinds = OUTPUT_SKELETONS[path.stem]
            self.assertEqual(len(blocks), len(kinds), f"{path.name} shows another number of skeletons")
            for kind, block in zip(kinds, blocks):
                validate_payload(kind, filled(json.loads(block)), label=f"{path.name} {kind}")

    def test_shared_receipt_and_dispatched_mode_examples(self):
        from src.protocol.policy_core import output_example, validate_payload
        receipt_doc = (REPO_ROOT / "docs/candidate-bundles.md").read_text(encoding="utf-8")
        section = receipt_doc.split("## Implementation receipt")[1]
        example = json.loads(re.search(r"\x60\x60\x60json\n(.*?)\x60\x60\x60", section, re.S).group(1))
        validate_payload("implementation_record", filled(example))
        for kind in ("method_research", "portfolio_output", "anchor_output"):
            validate_payload(kind, filled(output_example(kind)))

    def test_every_design_role_forbids_undoing_objective_labels(self) -> None:
        """A design role's prompt is the only place its reader learns what not to open."""
        for role in DESIGN_ROLES:
            text = (AGENT_DIR / f"{role}.md").read_text(encoding="utf-8")
            self.assertIn("which Objective a label names", self.section(text, "# Never"),
                          f"{role}.md does not forbid undoing the labels")

    def test_a_design_reaches_the_role_that_implements_it(self) -> None:
        """Improve delivers the old and the new core algorithm, and what the new one gains."""
        for role in ("draft", "improve"):
            text = (AGENT_DIR / f"{role}.md").read_text(encoding="utf-8")
            self.assertIn("pseudocode", self.section(text, "# Do"),
                          f"{role}.md does not ask for the design as pseudocode")
        output = self.section((AGENT_DIR / "improve.md").read_text(encoding="utf-8"), "# Output")
        design = json.loads(re.findall(r"```json\n(.*?)```", output, re.S)[0])["change"]
        self.assertLessEqual(
            {"baseline", "candidate", "choice", "new_capability"}, design.keys(),
            "improve.md does not show the Parent and the new design side by side")

    def test_root_implements_the_architecture_and_each_improve_tests_one_mechanism(self) -> None:
        draft = (AGENT_DIR / "draft.md").read_text(encoding="utf-8")
        self.assertIn("first_design` as the lineage root", self.section(draft, "# Role"))
        self.assertIn("paper_baseline/", self.section(draft, "# Do"))
        improve = self.section((AGENT_DIR / "improve.md").read_text(encoding="utf-8"), "# Role")
        self.assertIn("one algorithmic mechanism", improve)
        self.assertIn("conditional principle", improve)

    def test_every_role_reference_belongs_to_an_agent(self) -> None:
        for path in ROLE_RULES:
            self.assertTrue((AGENT_DIR / path.name).is_file(), f"{path.name} has no agent that reads it")


if __name__ == "__main__":
    unittest.main()
