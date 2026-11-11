#!/usr/bin/env python3
"""Assemble the research agent prompts and project them into .codex.

Each `.claude/agents/*.md` is one agent's complete, self-contained prompt. Rules
several roles share are written once, under `src/tool/`, and copied into every
agent file that names them between generated markers:

    <!-- BEGIN src/tool/shared_rules.md: generated ... -->
    <!-- END src/tool/shared_rules.md -->

The assembled `.claude/agents/*.md` then become `.codex/agents/*.toml`, and
`.claude/hooks/guard.py` is copied verbatim. `--check` exits non-zero when any
generated text is stale instead of rewriting it.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLAUDE_AGENTS = REPO / ".claude" / "agents"
CODEX_AGENTS = REPO / ".codex" / "agents"
CLAUDE_HOOK = REPO / ".claude" / "hooks" / "guard.py"
CODEX_HOOK = REPO / ".codex" / "hooks" / "guard.py"
INCLUDE = re.compile(r"(<!-- BEGIN (?P<src>\S+): [^\n]*-->\n).*?(<!-- END (?P=src) -->)", re.S)


def assemble(text: str) -> str:
    """Fill every generated block with the current text of the file it names."""
    def fill(match: re.Match[str]) -> str:
        source = REPO / match["src"]
        if not source.is_file() or not source.resolve().is_relative_to(REPO / "src" / "tool"):
            raise ValueError(f"generated block names an unknown source: {match['src']}")
        shared = source.read_text(encoding="utf-8")
        # Drop the source's own title and maintenance note; the agent file supplies the heading.
        body = shared.split("\n\n", 2)[2] if shared.startswith("# ") else shared
        return match.group(1) + body.strip("\n") + "\n" + match.group(3)
    return INCLUDE.sub(fill, text)


def split_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Purpose: Separate an agent spec's YAML front matter from its body.

    Input:
        text: Full Markdown agent specification.
    Output:
        Front-matter mapping and the instruction body.
    """
    if not text.startswith("---\n"):
        raise ValueError("agent spec must start with YAML front matter")
    _, raw_front, body = text.split("---\n", 2)
    front: dict[str, str] = {}
    for line in raw_front.splitlines():
        if not line.strip():
            continue
        key, _, value = line.partition(":")
        front[key.strip()] = value.strip()
    return front, body.lstrip("\n")


def render_toml(front: dict[str, str], body: str) -> str:
    """Purpose: Render one Codex agent definition.

    Input:
        front: Parsed front matter with `name` and `description`.
        body: Instruction body.
    Output:
        TOML document text.
    """
    for field in ("name", "description"):
        if field not in front:
            raise ValueError(f"agent spec front matter is missing {field!r}")
    if '"""' in body:
        raise ValueError("agent body may not contain a TOML triple quote")
    name = front["name"].strip('"')
    description = front["description"].strip('"').replace('"', '\\"')
    return (
        f'name = "{name}"\n'
        f'description = "{description}"\n'
        f'developer_instructions = """\n{body.rstrip()}"""\n'
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when a projection is stale instead of rewriting it",
    )
    args = parser.parse_args()

    CODEX_AGENTS.mkdir(parents=True, exist_ok=True)
    stale: list[str] = []
    for source in sorted(CLAUDE_AGENTS.glob("*.md")):
        text = source.read_text(encoding="utf-8")
        assembled = assemble(text)
        if assembled != text:
            stale.append(source.name)
            if not args.check:
                source.write_text(assembled, encoding="utf-8")
        front, body = split_front_matter(assembled)
        rendered = render_toml(front, body)
        target = CODEX_AGENTS / f"{source.stem}.toml"
        current = target.read_text(encoding="utf-8") if target.is_file() else None
        if current == rendered:
            continue
        stale.append(target.name)
        if not args.check:
            target.write_text(rendered, encoding="utf-8")

    # A projection whose source is gone is stale too, or a removed role keeps
    # answering from the other client.
    for target in sorted(CODEX_AGENTS.glob("*.toml")):
        if (CLAUDE_AGENTS / f"{target.stem}.md").is_file():
            continue
        stale.append(target.name)
        if not args.check:
            target.unlink()

    # The integrity guard has one source too, so the two copies cannot drift.
    guard = CLAUDE_HOOK.read_text(encoding="utf-8")
    if not CODEX_HOOK.is_file() or CODEX_HOOK.read_text(encoding="utf-8") != guard:
        stale.append(CODEX_HOOK.name)
        if not args.check:
            CODEX_HOOK.parent.mkdir(parents=True, exist_ok=True)
            CODEX_HOOK.write_text(guard, encoding="utf-8")
            CODEX_HOOK.chmod(0o750)

    if args.check:
        if stale:
            print("stale generated agent text: " + ", ".join(stale)
                  + "; run python3 src/tool/sync_agents.py", file=sys.stderr)
            return 1
        print("agent prompts and codex projections are in sync")
        return 0
    print("updated: " + (", ".join(stale) if stale else "nothing"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
