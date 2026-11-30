"""The CLI adapter wires the modules together and owns no campaign rules."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import evidence, execution
from tests import fixtures, hypothesis_fixtures as science

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI = REPO_ROOT / "src" / "protocol" / "graph_policy.py"


class CliAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self._handle = tempfile.TemporaryDirectory(prefix="haco-cli-")
        self.addCleanup(self._handle.cleanup)
        self.repo = Path(self._handle.name)
        self.run_tag = "cli"
        self.settings_path = self.repo / "settings.json"
        self.settings_path.write_text(json.dumps(fixtures.settings(run_tag=self.run_tag)))

    def run_cli(self, *args: str, expect: int = 0) -> dict:
        result = subprocess.run(
            [sys.executable, str(CLI), "--repo", str(self.repo), *args],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, expect, result.stderr or result.stdout)
        return json.loads(result.stdout) if result.stdout.strip() and expect == 0 else {}

    def policy_dir(self) -> Path:
        return self.repo / "runs" / self.run_tag / "policy"

    def test_init_freezes_settings_and_registers_the_slots(self) -> None:
        payload = self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        self.assertEqual(payload["stage"], "discovery")
        self.assertEqual(payload["execution_slot_count"], 2)
        self.assertEqual(payload["lineage_budget"], 4)
        self.assertTrue((self.policy_dir() / "snapshot.json").is_file())
        self.assertTrue((self.repo / ".slots" / "slot-0.json").is_file())

    def test_init_is_refused_twice(self) -> None:
        self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        self.run_cli(
            "init", "--run-tag", self.run_tag, "--settings", str(self.settings_path), expect=1
        )

    def test_archived_campaign_can_be_read_and_requires_a_new_tag_to_resume_research(self) -> None:
        self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        path = self.policy_dir() / "snapshot.json"
        state = json.loads(path.read_text())
        del state["hypothesis_tree"]
        path.write_text(json.dumps(state))
        archived = path.read_bytes()

        self.run_cli("status", "--run-tag", self.run_tag)
        result = subprocess.run(
            [sys.executable, str(CLI), "--repo", str(self.repo), "plan", "--run-tag", self.run_tag],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Initialize a new run tag", result.stderr)
        self.assertEqual(path.read_bytes(), archived)

    def test_a_missing_launch_setting_names_the_field(self) -> None:
        broken = fixtures.settings(run_tag=self.run_tag)
        del broken["task_regression_margins"]
        path = self.repo / "broken.json"
        path.write_text(json.dumps(broken))
        result = subprocess.run(
            [sys.executable, str(CLI), "--repo", str(self.repo), "init", "--run-tag", self.run_tag,
             "--settings", str(path)],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("task_regression_margins", result.stderr)

    def test_plan_next_bind_record_and_close_drive_one_discovery_round(self) -> None:
        self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        work_plan = self.run_cli("plan", "--run-tag", self.run_tag)
        self.assertEqual(len(work_plan["tickets"]), 4)
        self.assertEqual(work_plan["suggestion_batch_size"], 10)

        reserved = self.run_cli("next", "--run-tag", self.run_tag, "--slot", "0")
        ticket = reserved["ticket"]
        self.assertEqual(ticket["status"], "reserved")
        self.assertEqual(reserved["stage_profile"]["oracle_budget_per_task"], 300)
        self.assertEqual(json.loads((self.repo / ".slots" / "slot-0.json").read_text())["state"], "busy")

        proposal = self.repo / "idea.json"
        proposal.write_text(json.dumps({
            **science.idea(ticket['lineage_id']),
            "method_name": "latent-diffusion-bo",
            "method_thesis": "steer a latent diffusion proposal loop with a calibrated surrogate",
            "method_tags": {"paradigm": "bayesian-optimization", "representation": "selfies",
                            "proposal_mechanism": "latent-diffusion"},
            "differentiation": "differs from the graph-edit lineage by sampling a latent prior",
            "first_improvement_direction": "calibrate the surrogate variance before acquisition",
        }))
        self.run_cli("bind-idea", "--run-tag", self.run_tag, "--ticket", ticket["ticket_id"],
                     "--input", str(proposal))

        intent_path = self.repo / "intent.json"
        intent_path.write_text(json.dumps({**fixtures.intent(), **science.design(['h-' + ticket['lineage_id']])}))
        bound = self.run_cli("bind-intent", "--run-tag", self.run_tag, "--ticket", ticket["ticket_id"],
                             "--input", str(intent_path))
        self.assertEqual(bound["research_intent"]["oracle_suggestion_batch_size"], 10)

        result_path = self.repo / "result.json"
        result_path.write_text(json.dumps(self.completed(ticket, reserved["stage_profile"])))
        recorded = self.run_cli("record", "--run-tag", self.run_tag, "--ticket", ticket["ticket_id"],
                                "--input", str(result_path))
        self.assertEqual(recorded["execution_status"], "ok")
        self.assertEqual(recorded["mechanism_result"], "confirmed")
        self.assertEqual(json.loads((self.repo / ".slots" / "slot-0.json").read_text())["state"], "idle")

        status = self.run_cli("status", "--run-tag", self.run_tag)
        self.assertEqual(status["nodes"], 1)
        self.assertEqual(status["stage"], "discovery")

    def test_close_round_reports_a_pending_agent_decision(self) -> None:
        self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        self.run_cli("plan", "--run-tag", self.run_tag)
        result = subprocess.run(
            [sys.executable, str(CLI), "--repo", str(self.repo), "close-round", "--run-tag", self.run_tag],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("pending, reserved, or running", result.stderr)

    def test_the_agent_chooses_the_oracle_batch_that_opens_the_epoch(self) -> None:
        from src.protocol.policy_core import campaign

        snapshot = campaign.initial_snapshot(fixtures.settings(run_tag=self.run_tag))
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.open_profile_epoch(snapshot, 7, rationale="unsupported batch")
        self.assertIn("must be one of", str(raised.exception))

        opened = campaign.open_profile_epoch(snapshot, 5, rationale="tighter feedback loop")
        self.assertEqual(opened["profile_epoch"]["suggestion_batch_size"], 5)
        self.assertEqual(opened["profile_epoch"]["epoch"], 1)
        self.assertFalse(opened["profile_epoch"]["baselined"])
        self.assertIn("rationale", opened["profile_epoch"])

    def test_sync_recovers_a_slot_left_busy(self) -> None:
        self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        self.run_cli("plan", "--run-tag", self.run_tag)
        self.run_cli("next", "--run-tag", self.run_tag, "--slot", "1")
        payload = self.run_cli("sync", "--run-tag", self.run_tag)
        self.assertEqual([item["slot"] for item in payload["recovered_slots"]], [1])
        self.assertEqual(json.loads((self.repo / ".slots" / "slot-1.json").read_text())["state"], "idle")

    def test_assemble_derives_replicas_and_receipts_from_evaluator_output(self) -> None:
        self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        self.run_cli("plan", "--run-tag", self.run_tag)
        reserved = self.run_cli("next", "--run-tag", self.run_tag, "--slot", "0")
        ticket = reserved["ticket"]

        # A draft derives its root design from the bound method proposal.
        proposal = self.repo / "idea.json"
        from tests.test_agent_outputs import example
        idea = example('idea')
        claim_id = 'h-' + ticket['lineage_id']
        idea['initial_hypothesis']['id'] = claim_id
        proposal.write_text(json.dumps(idea))
        self.run_cli("bind-idea", "--run-tag", self.run_tag, "--ticket", ticket["ticket_id"],
                     "--input", str(proposal))
        intent_path = self.repo / "intent.json"
        design = example('draft')
        design['binding']['hypothesis_ids'] = [claim_id]
        design['test']['score_effect']['minimum_mean_effect'] = .01
        design['test']['observables'] = fixtures.intent()['activation_observables']
        intent_path.write_text(json.dumps(design))
        self.run_cli("bind-intent", "--run-tag", self.run_tag, "--ticket", ticket["ticket_id"],
                     "--input", str(intent_path))

        worktree = self.repo / ".worktrees" / "slot-0"
        staging = worktree / "runs" / "staging"
        staging.mkdir(parents=True)
        (worktree / "optimize.py").write_text("import optimizer\nrun()\n")
        (staging / "requirements.lock").write_text("numpy==1.26.4\n")
        for seed in ticket["seeds"]:
            seed_dir = staging / f"seed-{seed}"
            seed_dir.mkdir()
            (seed_dir / "summary.json").write_text(
                json.dumps(fixtures.evaluator_summary(seed=seed, macro=0.41))
            )
        node_id = evidence.node_id_for(
            evidence.compute_code_hash(b"import optimizer\nrun()\n", b"numpy==1.26.4\n")
        )
        report = example('analyze')
        report['verdict'].update(node_id=node_id, mechanism_result='confirmed')
        report['evidence'].update(observables=fixtures.analysis(node_id)['observable_measurements'],
                                  evidence_interpretation=science.layered_evidence(node_id))
        report['interpretation']['hypotheses'] = science.implications([claim_id])['hypothesis_implications']
        (staging / "analysis.json").write_text(json.dumps(report))

        assembled = self.run_cli("assemble", "--run-tag", self.run_tag, "--slot", "0")
        self.assertEqual(assembled["seeds"], ticket["seeds"])
        result = json.loads((staging / "result.json").read_text())
        self.assertEqual(len(result["replicas"]), len(ticket["seeds"]))
        for replica in result["replicas"]:
            self.assertTrue(replica["oracle_receipt"]["compliant"])
            self.assertEqual(replica["resource_receipt"]["stage"], "discovery")
            self.assertEqual(replica["resource_receipt"]["task_timeout_seconds"], 3600)

        recorded = self.run_cli("record", "--run-tag", self.run_tag, "--ticket",
                                ticket["ticket_id"], "--input", str(staging / "result.json"))
        self.assertEqual(recorded["node_id"], node_id)
        self.assertEqual(recorded["seeds"], ticket["seeds"])
        from src.dashboard import server
        dashboard = server.collect_snapshot(self.repo, self.run_tag)
        row = next(n for n in dashboard['nodes'] if n['id'] == node_id)
        self.assertEqual(row['finding_summary']['headline'], report['verdict']['headline'])
        self.assertEqual(row['approach']['novelty'], design['design']['new_capability'])
        self.assertEqual(row['method_thesis'], idea['method']['principle'])


    def test_assemble_refuses_a_missing_replica(self) -> None:
        self.run_cli("init", "--run-tag", self.run_tag, "--settings", str(self.settings_path))
        self.run_cli("plan", "--run-tag", self.run_tag)
        reserved = self.run_cli("next", "--run-tag", self.run_tag, "--slot", "0")

        # A free-improvement ticket needs all three Search Seeds; supply only one.
        reserved["ticket"]["seeds"] = [0, 1, 2]
        reserved["ticket"]["research_intent"] = fixtures.intent()
        (self.repo / ".slots" / "slot-0.ticket.json").write_text(json.dumps(reserved))
        snapshot_path = self.repo / 'runs' / self.run_tag / 'policy/snapshot.json'
        snapshot = json.loads(snapshot_path.read_text())
        snapshot['tickets'][reserved['ticket']['ticket_id']] = reserved['ticket']
        snapshot_path.write_text(json.dumps(snapshot))

        worktree = self.repo / ".worktrees" / "slot-0"
        staging = worktree / "runs" / "staging"
        (staging / "seed-0").mkdir(parents=True)
        (worktree / "optimize.py").write_text("import optimizer\n")
        (staging / "seed-0" / "summary.json").write_text(
            json.dumps(fixtures.evaluator_summary(seed=0, macro=0.4))
        )
        result = subprocess.run(
            [sys.executable, str(CLI), "--repo", str(self.repo), "assemble",
             "--run-tag", self.run_tag, "--slot", "0"],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing Evaluation Replicas for seeds [1, 2]", result.stderr)

    def completed(self, ticket: dict, profile: dict) -> dict:
        source = b"import optimizer\nrun()\n"
        node_id = evidence.node_id_for(evidence.compute_code_hash(source, b"numpy==1.26.4"))
        replicas = [
            execution.replica_from_summary(
                fixtures.summary(seed=seed, macro=0.42), seed=seed, slot=0, gpu_id=0, profile=profile
            )
            for seed in ticket["seeds"]
        ]
        return execution.completed_result(
            ticket,
            source=source,
            dependency_lock=b"numpy==1.26.4",
            research_intent=json.loads((self.policy_dir() / 'snapshot.json').read_text())['tickets'][ticket['ticket_id']]['research_intent'],
            replicas=replicas,
            analysis={**fixtures.analysis(node_id), 'evidence_interpretation': science.layered_evidence(node_id), **science.implications(['h-' + ticket['lineage_id']])},
        )


if __name__ == "__main__":
    unittest.main()
