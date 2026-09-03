"""The dashboard projects the protocol artifacts without interpreting them."""
from __future__ import annotations

import unittest
from pathlib import Path

from dashboard import server
from tests import fixtures


class DashboardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign(run_tag="view")
        self.addCleanup(self._handle.cleanup)
        self.repo = Path(self._handle.name)
        self.campaign.run_discovery()
        self.campaign.publish_snapshot()

    def test_no_campaign_reports_a_clear_state(self) -> None:
        empty = server.collect_snapshot(self.repo / "missing", None)
        self.assertIsNone(empty["run_tag"])
        self.assertEqual(empty["issues"][0]["code"], "no_campaign")

    def test_the_campaign_is_discovered_by_its_snapshot(self) -> None:
        self.assertEqual(server.list_run_tags(self.repo), ["view"])

    def test_the_snapshot_exposes_nodes_stage_and_anchors(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        self.assertEqual(snapshot["run_tag"], "view")
        self.assertEqual(snapshot["stage"], "development")
        self.assertTrue(snapshot["nodes"])
        self.assertTrue(snapshot["anchors"])
        self.assertEqual(snapshot["overview"]["nodes"], len(snapshot["nodes"]))
        for node in snapshot["nodes"]:
            self.assertIn("depth", node)
            self.assertIn("children", node)
            self.assertIn("on_best_path", node)
            self.assertIn(node["status"], {"OK", "BUGGY", "RETRYABLE", "UNKNOWN"})

    def test_the_anchor_chain_is_marked_on_the_graph(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        marked = {node["id"] for node in snapshot["nodes"] if node["on_best_path"]}
        self.assertTrue(set(snapshot["anchors"].values()) <= marked)

    def test_node_detail_carries_the_replicas_and_their_receipts(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        node_id = snapshot["nodes"][0]["id"]
        detail = server.collect_node_detail(self.repo, "view", node_id)
        self.assertIsNotNone(detail)
        self.assertTrue(detail["replicas"])
        for replica in detail["replicas"]:
            self.assertIn("compliant", replica["oracle_receipt"])
            self.assertIn("settings_hash", replica["resource_receipt"])

    def test_the_snapshot_exposes_the_workflow_and_the_curate_ledger(self) -> None:
        self.campaign.ledger.store_blueprint(fixtures.blueprint("L01"))
        self.campaign.ledger.store_blueprint(
            fixtures.blueprint("L01", version=2, revision_reason="the generator stage split")
        )
        snapshot = server.collect_snapshot(self.repo, "view")
        self.assertEqual(snapshot["blueprints"]["L01"]["blueprint_version"], 2)
        self.assertEqual(snapshot["blueprint_versions"]["L01"], [1, 2])
        self.assertEqual(
            snapshot["blueprints"]["L01"]["development_order"],
            ["generator", "acquisition", "integration"],
        )
        self.assertIsInstance(snapshot["clusters"], dict)

    def test_an_unknown_node_is_absent_rather_than_invented(self) -> None:
        self.assertIsNone(server.collect_node_detail(self.repo, "view", "n-000000000000"))
