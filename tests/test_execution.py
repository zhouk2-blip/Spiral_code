"""Slots, the replica queue, the Slurm boundary, and stage profiles."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import campaign, execution
from src.protocol.policy_core.execution import ExecutionError
from tests import fixtures

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "server"
SHELL_DIRS = (REPO_ROOT / "server", REPO_ROOT / "gitpush", REPO_ROOT / "src" / "candidate")


class SlotPoolTest(unittest.TestCase):
    def setUp(self) -> None:
        self._handle = tempfile.TemporaryDirectory(prefix="haco-slots-")
        self.addCleanup(self._handle.cleanup)
        self.root = Path(self._handle.name)

    def test_assigned_gpus_produce_the_same_number_of_slots(self) -> None:
        for gpu_ids in ([0], [0, 1], [0, 1, 2, 3], list(range(8))):
            pool = execution.SlotPool(self.root / f"g{len(gpu_ids)}", gpu_ids)
            self.assertEqual(len(pool.register()), len(gpu_ids))
            self.assertEqual(pool.count, len(gpu_ids))

    def test_a_slot_runs_at_most_one_replica(self) -> None:
        pool = execution.SlotPool(self.root, [0, 1])
        pool.register()
        pool.claim(0, "r0001-00-improve-L01", 0)
        with self.assertRaises(ExecutionError):
            pool.claim(0, "r0001-01-improve-L02", 0)
        self.assertEqual(pool.idle(), [1])
        pool.release(0)
        self.assertEqual(pool.idle(), [0, 1])

    def test_duplicate_gpu_assignment_is_refused(self) -> None:
        with self.assertRaises(ExecutionError):
            execution.SlotPool(self.root, [0, 0])

    def test_recovery_frees_a_slot_left_busy_by_a_crash(self) -> None:
        pool = execution.SlotPool(self.root, [0, 1])
        pool.register()
        pool.claim(1, "r0001-00-improve-L01", 2)
        recovered = execution.recover(pool, self.root)
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]["slot"], 1)
        self.assertFalse(recovered[0]["finalizable"])
        self.assertEqual(pool.idle(), [0, 1])

    def test_a_published_marker_makes_a_crashed_slot_finalizable(self) -> None:
        pool = execution.SlotPool(self.root, [0])
        pool.register()
        pool.claim(0, "r0001-00-improve-L01", 0)
        marker = self.root / "slot-0.finalized.json"
        execution.begin_marker(
            marker, {"run_tag": "t", "slot": 0, "ticket_id": "r0001-00-improve-L01", "seed": 0}
        )
        execution.advance_marker(marker, "artifact_published")
        self.assertTrue(execution.recover(pool, self.root)[0]["finalizable"])

    def test_a_marker_never_moves_backwards(self) -> None:
        marker = self.root / "slot-0.finalized.json"
        execution.begin_marker(marker, {"run_tag": "t", "slot": 0, "ticket_id": "x", "seed": 0})
        execution.advance_marker(marker, "artifact_published")
        execution.advance_marker(marker, "prepared")
        self.assertTrue(execution.marker_ready(marker))


class ReplicaQueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)
        self.campaign.run_discovery()
        for ticket in self.campaign.plan()["tickets"]:
            self.campaign.bind_blueprint(ticket)
        self.campaign.close()
        self.work_plan = self.campaign.plan()

    def test_one_child_produces_one_job_per_search_seed(self) -> None:
        queue = execution.build_queue(self.work_plan)
        self.assertEqual(len(queue), len(self.work_plan["tickets"]) * 3)
        self.assertTrue(all(job["suggestion_batch_size"] == 10 for job in queue))

    def test_a_blueprint_ticket_produces_no_replica_job(self) -> None:
        blueprint_plan = dict(self.work_plan, tickets=[dict(self.work_plan["tickets"][0], seeds=[])])
        self.assertEqual(execution.build_queue(blueprint_plan), [])

    def test_one_slot_runs_the_whole_queue_sequentially(self) -> None:
        order: list[tuple[str, int]] = []

        def runner(job, slot, gpu_id):
            order.append((job["ticket_id"], slot))
            return {"job_id": job["job_id"], "slot": slot, "gpu_id": gpu_id}

        root = Path(self._handle.name) / "one-slot"
        results = execution.run(
            self.work_plan, {"slots_root": root, "assigned_gpu_ids": [0]}, runner
        )
        self.assertEqual(len(results), len(execution.build_queue(self.work_plan)))
        self.assertEqual({slot for _ticket, slot in order}, {0})

    def test_more_slots_change_throughput_not_the_queue(self) -> None:
        def runner(job, slot, gpu_id):
            return {"job_id": job["job_id"]}

        root = Path(self._handle.name)
        few = execution.run(self.work_plan, {"slots_root": root / "a", "assigned_gpu_ids": [0]}, runner)
        many = execution.run(
            self.work_plan, {"slots_root": root / "b", "assigned_gpu_ids": [0, 1, 2, 3]}, runner
        )
        self.assertEqual([item["job_id"] for item in few], [item["job_id"] for item in many])


class StageProfileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.snapshot = campaign.initial_snapshot(fixtures.settings())

    def test_the_deep_research_task_timeout_is_exactly_twice_the_base(self) -> None:
        base = campaign.stage_profile(self.snapshot, "development")["task_timeout_seconds"]
        deep = campaign.stage_profile(self.snapshot, "research_in_depth", batch_size=2)
        self.assertEqual(deep["task_timeout_seconds"], base * 2)

    def test_the_node_timeout_is_derived_from_the_frozen_task_count(self) -> None:
        settings = self.snapshot["settings"]
        profile = campaign.stage_profile(self.snapshot, "development")
        expected = (
            settings["prepare_timeout_seconds"]
            + len(settings["task_ids"]) * profile["task_timeout_seconds"]
            + settings["node_timeout_grace_seconds"]
        )
        self.assertEqual(profile["node_timeout_seconds"], expected)

    def test_deep_research_needs_a_frozen_profile_epoch(self) -> None:
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.stage_profile(self.snapshot, "research_in_depth")
        self.assertIn("profile epoch", str(raised.exception))

    def test_a_longer_allowance_grants_no_extra_oracle_calls(self) -> None:
        development = campaign.stage_profile(self.snapshot, "development")
        deep = campaign.stage_profile(self.snapshot, "research_in_depth", batch_size=1)
        self.assertEqual(
            development["oracle_budget_per_task"], deep["oracle_budget_per_task"]
        )

    def test_every_replica_receipt_carries_the_settings_hash(self) -> None:
        profile = campaign.stage_profile(self.snapshot, "development")
        receipt = execution.resource_receipt(slot=0, gpu_id=3, profile=profile, wall_seconds=12.5)
        self.assertEqual(receipt["settings_hash"], self.snapshot["settings_hash"])
        self.assertEqual(receipt["gpu_id"], 3)
        self.assertEqual(receipt["resource_enforcement"], "slurm-exclusive-exact")


class SlurmBoundaryTest(unittest.TestCase):
    def test_the_slot_boundary_matches_the_specified_srun_step(self) -> None:
        snapshot = campaign.initial_snapshot(
            fixtures.settings(slot_cpu_cores=6, slot_memory_mb=16000)
        )
        profile = campaign.stage_profile(snapshot, "development")
        command = execution.srun_command(profile, ["evaluate.py"])
        self.assertEqual(
            command,
            [
                "srun",
                "--exclusive",
                "--exact",
                "--nodes=1",
                "--ntasks=1",
                "--cpus-per-task=6",
                "--mem=16000M",
                "--gres=gpu:1",
                "evaluate.py",
            ],
        )

    def test_the_shell_wrapper_uses_the_same_flags_as_the_module(self) -> None:
        """`run_with_lease.sh` and `srun_command` must not drift apart."""
        snapshot = campaign.initial_snapshot(fixtures.settings())
        profile = campaign.stage_profile(snapshot, "development")
        expected = set(execution.srun_command(profile, [])[1:])
        text = (SCRIPTS / "run_with_lease.sh").read_text(encoding="utf-8")
        for flag in ("--exclusive", "--exact", "--nodes=1", "--ntasks=1"):
            self.assertIn(flag, text, f"run_with_lease.sh is missing {flag}")
        for template, name in (
            ("--cpus-per-task=$cpu_cores", "cpus-per-task"),
            ('--mem=${memory_mb}M', "mem"),
            ('--gres=gpu:$gpu_count', "gres"),
        ):
            self.assertIn(template, text, f"run_with_lease.sh does not pass {name} from the profile")
        self.assertTrue(
            any(item.startswith("--cpus-per-task=") for item in expected),
            "srun_command no longer sets cpus-per-task",
        )

    def test_an_unknown_enforcement_mode_is_refused(self) -> None:
        with self.assertRaises(ExecutionError):
            execution.srun_command({"resource_enforcement": "none"}, ["evaluate.py"])


class BootstrapSurfaceTest(unittest.TestCase):
    """The execution scripts carry no stage policy of their own."""

    SHELL = sorted(path for directory in SHELL_DIRS for path in directory.glob("*.sh"))

    def test_no_execution_script_hard_codes_a_stage_constant(self) -> None:
        forbidden = (
            (r"--seed\s+0\b", "a pinned Search Seed"),
            (r"suggestion[_-]batch[_-]size[= ]+\d", "a hard-coded oracle batch"),
            (r"node_timeout_seconds[\"']?\s*[:=]\s*\d", "a hard-coded node timeout"),
            (r"task_timeout_seconds[\"']?\s*[:=]\s*\d", "a hard-coded task timeout"),
        )
        for path in self.SHELL:
            text = path.read_text(encoding="utf-8")
            for pattern, label in forbidden:
                self.assertIsNone(
                    re.search(pattern, text), f"{path.name} contains {label}"
                )

    def test_the_legacy_isolation_probe_is_absent(self) -> None:
        # Inspect shipped and unignored source files, not experiment artifacts,
        # virtual environments or recycled worktrees on the shared filesystem.
        names = subprocess.check_output(
            ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'],
            cwd=REPO_ROOT, text=True).split('\0')
        for pattern in ("probe_candidate_isolation", "isolation_report_cuda", "isolation-cuda"):
            self.assertEqual([name for name in names if any(part.startswith(pattern) for part in Path(name).parts)], [])
        for path in self.SHELL + [REPO_ROOT / "src" / "evaluator" / "evaluate.py", REPO_ROOT / "src" / "evaluator" / "candidate_execution.py"]:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("isolation_report", text, f"{path.name} still references an Isolation Report")
            self.assertNotIn("apptainer", text.lower(), f"{path.name} still references Apptainer")

    def test_the_shipped_settings_validate_and_freeze(self) -> None:
        settings = json.loads((REPO_ROOT / "config" / "campaign_settings.example.json").read_text())
        snapshot = campaign.initial_snapshot(settings)
        self.assertEqual(
            snapshot["settings"]["execution_slot_count"], len(settings["assigned_gpu_ids"])
        )
        self.assertEqual(snapshot["settings_hash"], campaign.settings_hash(snapshot["settings"]))

    def test_a_missing_launch_setting_fails_with_a_precise_error(self) -> None:
        settings = json.loads((REPO_ROOT / "config" / "campaign_settings.example.json").read_text())
        del settings["anchor_equivalence_margin"]
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.normalize_settings(settings)
        self.assertIn("anchor_equivalence_margin", str(raised.exception))

    def test_a_confirmation_seed_may_not_appear_in_the_search_panel(self) -> None:
        settings = json.loads((REPO_ROOT / "config" / "campaign_settings.example.json").read_text())
        settings["confirmation_seeds"] = [0, 907, 1051]
        with self.assertRaises(campaign.CampaignError) as raised:
            campaign.normalize_settings(settings)
        self.assertIn("visible to the search", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
