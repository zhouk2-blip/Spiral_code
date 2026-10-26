"""The dashboard projects the protocol artifacts without interpreting them."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from src.dashboard import server
from tests import fixtures


def publish_evaluator_summary(
    repo: Path,
    run_tag: str,
    node_id: str,
    seed: int,
    scores: dict[str, float | None],
    *,
    failing_task: str = "",
) -> None:
    """Write one seed's evaluator summary exactly where the evaluator puts it."""
    seed_dir = repo / "runs" / run_tag / "nodes" / node_id / f"seed-{seed}"
    seed_dir.mkdir(parents=True, exist_ok=True)
    tasks = []
    for task in fixtures.TASKS:
        final = scores.get(task)
        if task == failing_task or final is None:
            tasks.append(
                {
                    "schema_version": 1,
                    "status": "buggy",
                    "error_kind": "candidate",
                    "error": "candidate did not exit after stop",
                    "task": task,
                    "seed": seed,
                    "oracle_calls": 300,
                    "wall_seconds": 12.0,
                    "trajectory": f"trajectories/{task}.jsonl",
                }
            )
            continue
        tasks.append(
            {
                "schema_version": 1,
                "status": "ok",
                "task": task,
                "seed": seed,
                "oracle_calls": 300,
                "initial_top1": round(final / 2, 12),
                "final_top1": final,
                "improvement": round(final / 2, 12),
                "auc": round(final * 0.8, 12),
                "trajectory": f"trajectories/{task}.jsonl",
            }
        )
    (seed_dir / "summary.json").write_text(
        json.dumps({"schema_version": 1, "seed": seed, "status": "ok", "tasks": tasks}),
        encoding="utf-8",
    )
    (seed_dir / "run.log").write_text(f"seed {seed} finished\n", encoding="utf-8")


class DashboardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign(run_tag="view")
        self.addCleanup(self._handle.cleanup)
        self.repo = Path(self._handle.name)
        self.campaign.run_discovery()
        self.campaign.publish_snapshot()

    def test_an_unchanged_state_poll_is_answered_without_a_body(self) -> None:
        import threading
        import urllib.error
        import urllib.request

        httpd = server.DashboardHTTPServer(("127.0.0.1", 0), self.repo, "view")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        url = f"http://127.0.0.1:{httpd.server_address[1]}/api/state?run_tag=view"
        with urllib.request.urlopen(url) as first:
            etag = first.headers["ETag"]
            self.assertTrue(etag and json.loads(first.read())["run_tag"] == "view")
        request = urllib.request.Request(url, headers={"If-None-Match": etag})
        with self.assertRaises(urllib.error.HTTPError) as unchanged:
            urllib.request.urlopen(request)
        self.assertEqual(unchanged.exception.code, 304)
        self.assertEqual(unchanged.exception.read(), b"")
        stale = urllib.request.Request(url, headers={"If-None-Match": '"stale"'})
        with urllib.request.urlopen(stale) as changed:
            self.assertEqual(changed.status, 200)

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

    def test_every_node_carries_its_lineage_method_provenance(self) -> None:
        """The Idea role records citations once per lineage; the viewer shows them."""
        snapshot = server.collect_snapshot(self.repo, "view")
        lineages = snapshot["lineages"]
        checked = 0
        for node in snapshot["nodes"]:
            proposal = (lineages.get(str(node["lineage_id"])) or {}).get(
                "method_proposal"
            ) or {}
            expected = proposal.get("references") or []
            self.assertEqual(len(node["method_references"]), len(expected))
            if not expected:
                continue
            checked += 1
            self.assertEqual(node["method_name"], proposal["method_name"])
            self.assertIn(node["lineage_id"], node["branches"])
            for reference, source in zip(node["method_references"], expected):
                self.assertEqual(reference["title"], source["citation"])
                self.assertEqual(reference["kind"], source["kind"])
                self.assertEqual(reference["url"], source["url"] or "")
                self.assertEqual(reference["supports"], proposal["method_name"])
        self.assertTrue(checked, "no lineage published references to project")

    def scored_node(self) -> tuple[dict, dict[int, dict]]:
        """One node with an accepted replica, and the replicas the protocol kept."""
        snapshot = server.collect_snapshot(self.repo, "view")
        root = server.policy_root(self.repo, "view")
        for node in snapshot["nodes"]:
            replicas = {
                int(replica["seed"]): replica
                for replica in server.load_replicas(root, node["id"])
                if replica["execution_status"] == "ok"
            }
            if replicas and node["per_task"]:
                return node, replicas
        self.fail("the fixture campaign recorded no accepted replica")

    def test_the_task_table_carries_initial_final_and_auc(self) -> None:
        """Those three numbers live only in the evaluator summary, not the node."""
        node, replicas = self.scored_node()
        for seed, replica in replicas.items():
            publish_evaluator_summary(
                self.repo, "view", node["id"], seed, replica["per_task_scores"]
            )
        detail = server.collect_node_detail(self.repo, "view", node["id"])
        rows = {row["task"]: row for row in detail["tasks"]}
        self.assertEqual(list(rows), list(fixtures.TASKS))
        for task, protocol_mean in node["per_task"].items():
            row = rows[task]
            self.assertEqual(row["status"], "ok")
            self.assertEqual(row["seeds_scored"], len(replicas))
            self.assertAlmostEqual(row["final_top1"], protocol_mean)
            self.assertAlmostEqual(row["initial_top1"], protocol_mean / 2)
            self.assertAlmostEqual(row["auc"], protocol_mean * 0.8)
        self.assertIn("finished", detail["logs"]["tail"][0]["text"])

    def test_only_the_seeds_the_protocol_counted_enter_a_row(self) -> None:
        """A replica the protocol rejected is shown but never averaged in."""
        node, replicas = self.scored_node()
        for seed, replica in replicas.items():
            publish_evaluator_summary(
                self.repo, "view", node["id"], seed, replica["per_task_scores"]
            )
        publish_evaluator_summary(
            self.repo, "view", node["id"], 99, {task: 0.99 for task in fixtures.TASKS}
        )
        detail = server.collect_node_detail(self.repo, "view", node["id"])
        for row in detail["tasks"]:
            self.assertEqual(row["seeds_recorded"], len(replicas) + 1)
            self.assertEqual(row["seeds_scored"], len(replicas))
            self.assertEqual(row["uncounted_seeds"], [99])
            self.assertAlmostEqual(row["final_top1"], node["per_task"][row["task"]])

    def test_a_failed_task_reports_its_error_instead_of_a_score(self) -> None:
        node, replicas = self.scored_node()
        for seed, replica in replicas.items():
            publish_evaluator_summary(
                self.repo,
                "view",
                node["id"],
                seed,
                replica["per_task_scores"],
                failing_task="deco_hop",
            )
        detail = server.collect_node_detail(self.repo, "view", node["id"])
        failed = next(row for row in detail["tasks"] if row["task"] == "deco_hop")
        self.assertEqual(failed["status"], "buggy")
        self.assertEqual(failed["seeds_scored"], 0)
        self.assertIsNone(failed["initial_top1"])
        self.assertIsNone(failed["final_top1"])
        self.assertIsNone(failed["auc"])
        self.assertEqual(failed["errors"], ["candidate did not exit after stop"])

    def test_a_node_without_evaluator_artifacts_reports_no_rows(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        detail = server.collect_node_detail(self.repo, "view", snapshot["nodes"][0]["id"])
        self.assertEqual(
            [row["task"] for row in detail["tasks"]], list(fixtures.TASKS)
        )
        self.assertTrue(all(row["status"] == "missing" for row in detail["tasks"]))
        self.assertTrue(all(row["auc"] is None for row in detail["tasks"]))

    def test_the_resource_pool_is_keyed_by_device(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        pool = snapshot["resources"]["cuda"]
        self.assertEqual(pool["capacity"], len(snapshot["slots"]))
        self.assertEqual(pool["used"] + pool["available"], pool["capacity"])
        self.assertEqual(
            pool["profile"]["cpu_cores"], self.campaign.snapshot["settings"]["slot_cpu_cores"]
        )

    def test_the_status_key_matches_the_protocol_status(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        for node in snapshot["nodes"]:
            self.assertIn(node["status_key"], {"ok", "buggy", "retryable", "unknown"})
            self.assertEqual(
                node["status"], server.STATUS_LABEL.get(node["status_key"], "UNKNOWN")
            )

    def test_a_node_carries_the_round_of_its_ticket_and_none_without_one(self) -> None:
        held = {ticket["node_id"]: ticket["ticket_id"]
                for ticket in self.campaign.snapshot["tickets"].values() if ticket.get("node_id")}
        snapshot = server.collect_snapshot(self.repo, "view")
        self.assertTrue(held)
        for node in snapshot["nodes"]:
            if node["id"] in held:
                self.assertEqual(node["ticket_id"], held[node["id"]])
                self.assertEqual(node["round"], int(held[node["id"]][1:5]))
            else:
                self.assertIsNone(node["round"])
                self.assertEqual(node["tickets"], [])

    def test_provenance_keeps_the_creating_ticket_and_the_exploration_window(self) -> None:
        root = server.policy_root(self.repo, "view")
        events = root / "events.jsonl"
        with events.open("a", encoding="utf-8") as handle:
            for ticket in ("r0033-00-improve-L01", "r0035-00-replication-L01"):
                handle.write(json.dumps({"event": "ticket_recorded", "round": 34,
                    "detail": {"node_id": "n-0000000000aa", "ticket_id": ticket}}) + "\n")
        lineages = {"L01": {
            "exploration_history": [{"window_id": 1, "tickets": {
                "r0033-00-improve-L01": {"node_id": "n-0000000000aa"}}}],
            "exploration_window": {"window_id": 2, "tickets": {}},
        }}
        origin = server.node_provenance(root, {"lineages": lineages})["n-0000000000aa"]
        self.assertEqual(origin["ticket_id"], "r0033-00-improve-L01")
        self.assertEqual(origin["tickets"], ["r0033-00-improve-L01", "r0035-00-replication-L01"])
        self.assertEqual(origin["round"], 33)
        self.assertEqual(origin["window_id"], 1)

    def test_an_unknown_node_is_absent_rather_than_invented(self) -> None:
        self.assertIsNone(server.collect_node_detail(self.repo, "view", "n-000000000000"))


    def test_the_finding_a_person_reads_is_the_summary_not_the_receipt(self) -> None:
        """The receipt is provenance. It is carried, but it is not the finding."""
        snapshot = server.collect_snapshot(self.repo, "view")
        analysed = [node for node in snapshot["nodes"] if node["finding_summary"]]
        self.assertTrue(analysed)
        node = analysed[0]
        self.assertIn("headline", node["finding_summary"])
        self.assertIn("Batch entropy rose", node["finding"])
        self.assertNotIn("acquisition.py line 88", node["finding"])
        self.assertIn("acquisition.py line 88", node["implementation_receipt"])

    def test_the_finding_carries_the_outcome_and_not_the_change(self) -> None:
        """The approach states the change; repeating it in the finding is waste."""
        snapshot = server.collect_snapshot(self.repo, "view")
        node = next(item for item in snapshot["nodes"] if item["finding_summary"])
        self.assertEqual(
            sorted(node["finding_summary"]), ["headline", "insights", "results"]
        )

    def test_the_approach_is_projected_beside_the_pre_registered_mechanism(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        node = next(item for item in snapshot["nodes"] if item["approach"])
        self.assertIn("Gaussian-process surrogate", node["approach"]["method_basis"])
        self.assertIn("how much they would teach", node["approach"]["novelty"])
        # The protocol's own wording is kept, but it is no longer the headline.
        self.assertIn("information-gain", node["hypothesis"])

    def test_a_node_analysed_before_the_summary_existed_shows_no_finding(self) -> None:
        """Passing a hash trail off as a finding is worse than showing nothing."""
        self.assertEqual(server.finding_text({"implementation_receipt": "sha256 abc"}), "")
        self.assertEqual(server.finding_text({}), "")
        self.assertEqual(
            server.finding_text({"finding_summary": {"headline": "only a headline"}}), ""
        )

    def test_the_molecular_assessment_reaches_the_node_projection(self) -> None:
        node_path = next((self.campaign.ledger.nodes_dir).glob("n-*.json"))
        record = json.loads(node_path.read_text())
        record["molecular_assessment"] = fixtures.molecular_report(record["node_id"])
        node_path.write_text(json.dumps(record))

        snapshot = server.collect_snapshot(self.repo, "view")
        projected = next(
            node for node in snapshot["nodes"] if node["id"] == record["node_id"]
        )
        self.assertEqual(
            projected["molecular"]["chemistry_quality"]["aromaticity"], "absent"
        )
        self.assertTrue(projected["molecular"]["transferable_gaps"])

    def test_a_node_without_a_molecular_assessment_projects_none(self) -> None:
        snapshot = server.collect_snapshot(self.repo, "view")
        self.assertTrue(all("molecular" in node for node in snapshot["nodes"]))


    def seeded_detail(self, *, extra_seed: int | None = None) -> dict:
        """A node with published evaluator output on every counted seed."""
        node, replicas = self.scored_node()
        for seed, replica in replicas.items():
            publish_evaluator_summary(
                self.repo, "view", node["id"], seed, replica["per_task_scores"]
            )
        if extra_seed is not None:
            publish_evaluator_summary(
                self.repo,
                "view",
                node["id"],
                extra_seed,
                {task: 0.99 for task in fixtures.TASKS},
            )
        return server.collect_node_detail(self.repo, "view", node["id"])

    def test_each_task_row_carries_every_seed_beside_the_mean(self) -> None:
        """A multi-seed mean hides disagreement, so each seed stays visible."""
        detail = self.seeded_detail()
        rows = [row for row in detail["tasks"] if row["per_seed"]]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(len(row["per_seed"]), row["seeds_recorded"])
            for entry in row["per_seed"]:
                self.assertIn("seed", entry)
                self.assertIn("final_top1", entry)
                self.assertIn(entry["seed_kind"], {"search", "confirmation"})

    def test_the_task_mean_averages_exactly_the_counted_seeds(self) -> None:
        """The row's mean must reproduce from the seeds the row itself shows."""
        detail = self.seeded_detail(extra_seed=99)
        for row in detail["tasks"]:
            counted = [item for item in row["per_seed"] if item["counted"]]
            self.assertEqual(len(counted), row["seeds_scored"])
            values = [item["final_top1"] for item in counted if item["final_top1"] is not None]
            self.assertTrue(values)
            self.assertAlmostEqual(row["final_top1"], sum(values) / len(values), places=9)

    def test_a_seed_the_mean_excluded_is_still_listed(self) -> None:
        """Hiding a rejected replica would hide evidence the campaign recorded."""
        detail = self.seeded_detail(extra_seed=99)
        for row in detail["tasks"]:
            listed = {item["seed"] for item in row["per_seed"]}
            self.assertEqual(row["uncounted_seeds"], [99])
            self.assertIn(99, listed)
            excluded = next(item for item in row["per_seed"] if item["seed"] == 99)
            self.assertFalse(excluded["counted"])
