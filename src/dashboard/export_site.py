#!/usr/bin/env python3
"""Export one or more campaigns as a static site the dashboard frontend can show.

The live dashboard (``src/dashboard/server.py``) answers three read-only requests:
the run list, a campaign snapshot, and one node's detail. This exporter runs the
same projections once and writes their answers as files, then copies the
frontend next to them with a ``site-config.js`` that switches it into static
mode. The result is a plain directory that GitHub Pages, any web server, or a
zip file can serve; nothing in it needs Python.

Static mode is a presentation of the research record, not an operations view.
Build slots, resource pools, event streams, integrity findings, run logs, and
implementation receipts are stripped here so the published page centres on the
discovery tree, the best lineage, each node's method, and its molecular result.

Like the experiment archive, the record is split per node. ``state.json`` holds
only what draws, searches and labels the tree; everything the inspector shows
for one node lives in ``nodes/NODE.json`` and loads when that node is opened.

Usage::

    python3 src/dashboard/export_site.py --out site                 # every campaign
    python3 src/dashboard/export_site.py --out site --run-tag SPIRAL2
    python3 src/dashboard/export_site.py --out site --inline        # one-file data
                                                                 # for file:// use
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.dashboard.server import (  # noqa: E402
    STATIC_ROOT,
    campaign_context,
    collect_node_detail,
    collect_snapshot,
    list_run_tags,
)
from src.protocol.policy_core import utc_now  # noqa: E402

STATIC_FILES = ("index.html", "app.js", "node_search.js", "styles.css")
LINKED_ASSETS = ("app.js", "node_search.js", "styles.css")
CONFIG_MARKER = "<!-- site-config -->"
DATA_DIR = "data"
OPERATIONAL_SNAPSHOT_KEYS = {
    "slots": [],
    "resources": {},
    "events": [],
    "issues": [],
}
OPERATIONAL_OVERVIEW_KEYS = {"active_leases": 0, "issues": 0}
OPERATIONAL_DETAIL_KEYS = {
    "logs": {"run": [], "tail": []},
    "implementation_receipt": None,
    "checks": [],
}
# Read only by the inspector, so they travel in the node's own file.
INSPECTOR_NODE_KEYS = (
    "molecular",
    "implementation_receipt",
    "finding_summary",
    "observed_bottleneck",
    "literature_review",
    "method_change",
    "approach",
    "method_references",
    "method_thesis",
    "method_tags",
    "retained_mechanisms",
    "per_task",
    "seed_scores",
)
# Raw protocol records the page never reads; the experiment branches keep them.
RAW_DETAIL_KEYS = ("research_intent", "activation_evidence", "observation")


def sanitize_snapshot(snapshot: dict[str, Any], run_tags: list[str]) -> dict[str, Any]:
    """Drop the operations plane; keep every research projection untouched."""
    published = dict(snapshot)
    published["repo"] = ""
    published["run_tags"] = list(run_tags)
    published.update(OPERATIONAL_SNAPSHOT_KEYS)
    overview = dict(published.get("overview") or {})
    overview.update(OPERATIONAL_OVERVIEW_KEYS)
    published["overview"] = overview
    published["nodes"] = [
        {key: value for key, value in node.items() if key not in INSPECTOR_NODE_KEYS}
        | ({"checks": []} if "checks" in node else {})
        if isinstance(node, dict) else node
        for node in published.get("nodes") or []
    ]
    return published


def sanitize_detail(detail: dict[str, Any], *, keep_logs: bool = False) -> dict[str, Any]:
    published = {key: value for key, value in detail.items() if key not in RAW_DETAIL_KEYS}
    for key, blank in OPERATIONAL_DETAIL_KEYS.items():
        if key == "logs" and keep_logs:
            continue
        if key in published:
            published[key] = blank
    return published


def _write_json(path: Path, payload: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(encoded, encoding="utf-8")
    return len(encoded.encode("utf-8"))


def _write_js_global(path: Path, name: str, payload: Any) -> int:
    # "</script" cannot appear inside an inline script; JSON allows the escape.
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    text = f"window.{name} = {encoded};\n"
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def collect_campaign(
    repo: Path, run_tag: str, run_tags: list[str], *, keep_logs: bool
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    snapshot = sanitize_snapshot(collect_snapshot(repo, run_tag), run_tags)
    details: dict[str, dict[str, Any]] = {}
    context = campaign_context(repo, run_tag)
    for node in snapshot.get("nodes") or []:
        node_id = str(node.get("id") or "")
        detail = collect_node_detail(repo, run_tag, node_id, context) if node_id else None
        if detail is not None:
            details[node_id] = sanitize_detail(detail, keep_logs=keep_logs)
    return snapshot, details


def _asset_version(out: Path, names: tuple[str, ...]) -> str:
    """Short digest over every asset index.html links to.

    Pinning the links to it stops a browser pairing a cached index.html with
    assets from a different export, which is how a stale site-config.js once
    survived alongside an index.html that no longer loaded site-data.js.
    """
    digest = hashlib.sha256()
    for name in sorted(names):
        digest.update((out / name).read_bytes())
    return digest.hexdigest()[:12]


def export_site(
    repo: Path,
    out: Path,
    *,
    run_tags: list[str] | None = None,
    default_run: str | None = None,
    inline: bool = False,
    keep_logs: bool = False,
    title: str | None = None,
    eyebrow: str | None = None,
) -> dict[str, Any]:
    """Write the static site under ``out`` and return a small manifest."""
    available = list_run_tags(repo)
    selected = list(run_tags) if run_tags else available
    missing = [tag for tag in selected if tag not in available]
    if missing:
        raise SystemExit(f"export_site: unknown run tag(s): {', '.join(missing)}")
    if not selected:
        raise SystemExit(f"export_site: no campaign snapshot found under {repo / 'runs'}")
    if default_run is None:
        default_run = selected[-1]
    if default_run not in selected:
        raise SystemExit(f"export_site: default run {default_run!r} is not being exported")

    out.mkdir(parents=True, exist_ok=True)
    data_root = out / DATA_DIR
    if data_root.exists():
        shutil.rmtree(data_root)
    inline_data: dict[str, Any] = {"runs": {}}
    manifest: dict[str, Any] = {"runs": {}, "bytes": 0}

    for run_tag in selected:
        snapshot, details = collect_campaign(repo, run_tag, selected, keep_logs=keep_logs)
        if inline:
            inline_data["runs"][run_tag] = {"state": snapshot, "nodes": details}
            written = len(json.dumps(inline_data["runs"][run_tag], ensure_ascii=False).encode())
        else:
            run_dir = data_root / run_tag
            written = _write_json(run_dir / "state.json", snapshot)
            for node_id, detail in details.items():
                written += _write_json(run_dir / "nodes" / f"{node_id}.json", detail)
        manifest["runs"][run_tag] = {"nodes": len(details), "bytes": written}
        if not inline:
            manifest["bytes"] += written

    for name in STATIC_FILES:
        shutil.copyfile(STATIC_ROOT / name, out / name)
    (out / ".nojekyll").write_text("", encoding="utf-8")

    config: dict[str, Any] = {
        "run_tags": selected,
        "default_run": default_run,
        "data_root": DATA_DIR,
        "inline": inline,
        "generated_at": utc_now(),
    }
    if title:
        config["title"] = title
    if eyebrow:
        config["eyebrow"] = eyebrow
    manifest["bytes"] += _write_js_global(out / "site-config.js", "HACO_STATIC", config)
    if inline:
        manifest["bytes"] += _write_js_global(
            out / "site-data.js", "HACO_STATIC_DATA", inline_data
        )
    else:
        # A leftover site-data.js from an earlier --inline export is dead weight
        # and misleads anyone reading the output directory.
        (out / "site-data.js").unlink(missing_ok=True)

    index = (out / "index.html").read_text(encoding="utf-8")
    if CONFIG_MARKER not in index:
        raise SystemExit("export_site: index.html has no site-config marker")
    generated = ("site-config.js", "site-data.js") if inline else ("site-config.js",)
    version = _asset_version(out, LINKED_ASSETS + generated)
    tags = [f'<script src="{name}?v={version}"></script>' for name in generated]
    index = index.replace(CONFIG_MARKER, "\n    ".join(tags))
    for name in LINKED_ASSETS:
        index = index.replace(f'"{name}"', f'"{name}?v={version}"')
    (out / "index.html").write_text(index, "utf-8")
    manifest["out"] = str(out)
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export campaigns as a static dashboard site.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "site")
    parser.add_argument(
        "--run-tag",
        action="append",
        dest="run_tags",
        help="campaign to export; repeat for several (default: every campaign)",
    )
    parser.add_argument("--default-run", help="campaign shown first (default: last exported)")
    parser.add_argument(
        "--inline",
        action="store_true",
        help="embed all data in site-data.js so the page also works from file://",
    )
    parser.add_argument(
        "--keep-logs", action="store_true", help="keep evaluator run-log tails in node detail"
    )
    parser.add_argument("--title", help="replace the masthead title")
    parser.add_argument("--eyebrow", help="replace the masthead eyebrow line")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    manifest = export_site(
        args.repo.resolve(),
        args.out.resolve(),
        run_tags=args.run_tags,
        default_run=args.default_run,
        inline=args.inline,
        keep_logs=args.keep_logs,
        title=args.title,
        eyebrow=args.eyebrow,
    )
    for run_tag, info in manifest["runs"].items():
        print(f"export_site: {run_tag}: {info['nodes']} nodes, {info['bytes'] / 1024:.0f} KB")
    print(f"export_site: wrote {manifest['out']} ({manifest['bytes'] / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
