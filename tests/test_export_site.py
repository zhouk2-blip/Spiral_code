"""The static export shows the research record and nothing from the operations plane."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from dashboard import export_site, server
from tests import fixtures
from tests.test_dashboard import publish_evaluator_summary


class ExportSiteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign(run_tag="view")
        self.addCleanup(self._handle.cleanup)
        self.repo = Path(self._handle.name)
        self.campaign.run_discovery()
        self.campaign.publish_snapshot()
        self._out_handle = tempfile.TemporaryDirectory()
        self.addCleanup(self._out_handle.cleanup)
        self.out = Path(self._out_handle.name) / "site"

    def _finalize_one_node(self) -> str:
        snapshot = server.collect_snapshot(self.repo, "view")
        node_id = snapshot["nodes"][0]["id"]
        publish_evaluator_summary(
            self.repo, "view", node_id, 0, {task: 0.5 for task in fixtures.TASKS}
        )
        return node_id

    def test_the_export_mirrors_the_live_projection_per_node(self) -> None:
        manifest = export_site.export_site(self.repo, self.out)
        self.assertEqual(list(manifest["runs"]), ["view"])
        state = json.loads((self.out / "data" / "view" / "state.json").read_text("utf-8"))
        live = server.collect_snapshot(self.repo, "view")
        self.assertEqual([n["id"] for n in state["nodes"]], [n["id"] for n in live["nodes"]])
        self.assertEqual(state["best_node_id"], live["best_node_id"])
        self.assertEqual(state["lineages"], live["lineages"])
        node_files = sorted((self.out / "data" / "view" / "nodes").glob("n-*.json"))
        self.assertEqual(len(node_files), len(live["nodes"]))
        self.assertEqual(manifest["runs"]["view"]["nodes"], len(live["nodes"]))

    def test_operational_state_is_stripped(self) -> None:
        node_id = self._finalize_one_node()
        export_site.export_site(self.repo, self.out)
        state = json.loads((self.out / "data" / "view" / "state.json").read_text("utf-8"))
        self.assertEqual(state["slots"], [])
        self.assertEqual(state["resources"], {})
        self.assertEqual(state["events"], [])
        self.assertEqual(state["issues"], [])
        self.assertEqual(state["repo"], "")
        self.assertEqual(state["overview"]["active_leases"], 0)
        detail = json.loads(
            (self.out / "data" / "view" / "nodes" / f"{node_id}.json").read_text("utf-8")
        )
        self.assertEqual(detail["logs"], {"run": [], "tail": []})
        self.assertIsNone(detail["implementation_receipt"])
        self.assertEqual(detail["checks"], [])
        # The research projection itself is the live one.
        live = server.collect_node_detail(self.repo, "view", node_id)
        self.assertEqual(detail["tasks"], live["tasks"])
        self.assertEqual(detail["replicas"], live["replicas"])
        self.assertEqual(detail["molecular"], live["molecular"])

    def test_keep_logs_retains_the_bounded_tail(self) -> None:
        node_id = self._finalize_one_node()
        export_site.export_site(self.repo, self.out, keep_logs=True)
        detail = json.loads(
            (self.out / "data" / "view" / "nodes" / f"{node_id}.json").read_text("utf-8")
        )
        self.assertTrue(detail["logs"]["tail"])

    def test_the_frontend_is_copied_and_switched_to_static_mode(self) -> None:
        export_site.export_site(self.repo, self.out, title="How SPIRAL found X")
        for name in export_site.STATIC_FILES:
            self.assertTrue((self.out / name).is_file(), name)
        self.assertTrue((self.out / ".nojekyll").exists())
        index = (self.out / "index.html").read_text("utf-8")
        self.assertRegex(index, r'<script src="site-config\.js\?v=[0-9a-f]{12}"></script>')
        self.assertNotIn(export_site.CONFIG_MARKER, index)
        # Every asset link carries the same version so a cached index.html can
        # never pull assets from a different export.
        versions = set(re.findall(r'(?:src|href)="[^"]+\?v=([0-9a-f]{12})"', index))
        self.assertEqual(len(versions), 1, versions)
        version = versions.pop()
        for name in export_site.LINKED_ASSETS:
            self.assertIn(f'{name}?v={version}"', index)
        self.assertNotIn('href="/', index)
        self.assertNotIn('src="/', index)
        config_js = (self.out / "site-config.js").read_text("utf-8")
        self.assertTrue(config_js.startswith("window.HACO_STATIC = "))
        config = json.loads(config_js[len("window.HACO_STATIC = ") : -2])
        self.assertEqual(config["run_tags"], ["view"])
        self.assertEqual(config["default_run"], "view")
        self.assertFalse(config["inline"])
        self.assertEqual(config["title"], "How SPIRAL found X")

    def test_inline_export_embeds_the_data_in_one_script(self) -> None:
        export_site.export_site(self.repo, self.out, inline=True)
        self.assertFalse((self.out / "data").exists())
        index = (self.out / "index.html").read_text("utf-8")
        self.assertRegex(index, r'<script src="site-data\.js\?v=[0-9a-f]{12}"></script>')
        data_js = (self.out / "site-data.js").read_text("utf-8")
        self.assertTrue(data_js.startswith("window.HACO_STATIC_DATA = "))
        self.assertNotIn("</script", data_js)
        data = json.loads(data_js[len("window.HACO_STATIC_DATA = ") : -2].replace("<\\/", "</"))
        run = data["runs"]["view"]
        self.assertEqual(len(run["nodes"]), len(run["state"]["nodes"]))

    def test_unknown_run_tags_are_refused(self) -> None:
        with self.assertRaises(SystemExit):
            export_site.export_site(self.repo, self.out, run_tags=["missing"])
        with self.assertRaises(SystemExit):
            export_site.export_site(self.repo, self.out, default_run="missing")


if __name__ == "__main__":
    unittest.main()
