"""Replica identity, the two-part result, receipts, and the Curate ledger."""
from __future__ import annotations

import unittest

from src.protocol.policy_core import campaign, evidence, execution, read_json
from src.protocol.policy_core.evidence import EvidenceError
from tests import fixtures


class ReplicaIdentityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)
        self.ticket = self.campaign.plan()["tickets"][0]
        self.campaign.bind_proposal(self.ticket)

    def test_one_code_hash_on_three_seeds_is_one_node_with_three_replicas(self) -> None:
        development = dict(self.ticket, seeds=[0, 1, 2], stage="development")
        node_id = self.campaign.complete(development, macro=0.5)
        node = self.campaign.node(node_id)
        self.assertEqual(node["evaluations"], [0, 1, 2])
        self.assertEqual(node["aggregate_score"]["seed_count"], 3)
        self.assertTrue(node["aggregate_score"]["complete"])
        self.assertEqual(node["code_hash"], node["code_hash"])

    def test_comments_do_not_change_the_code_hash(self) -> None:
        plain = evidence.compute_code_hash(b"import optimizer\nrun()\n", b"lock")
        noisy = evidence.compute_code_hash(b"# a note\nimport optimizer\n\nrun()\n", b"lock")
        self.assertEqual(plain, noisy)

    def test_a_different_dependency_lock_is_a_different_algorithm(self) -> None:
        first = evidence.compute_code_hash(b"import optimizer\n", b"numpy==1.26.4")
        second = evidence.compute_code_hash(b"import optimizer\n", b"numpy==2.0.0")
        self.assertNotEqual(first, second)

    def test_recovery_replaces_a_replica_without_double_counting(self) -> None:
        development = dict(self.ticket, seeds=[0, 1, 2], stage="development")
        source = b"import optimizer\nfixed()\n"
        node_id = self.campaign.complete(development, macro=0.4, source=source)
        repeat = dict(development, node_id=node_id)
        again = self.campaign.complete(repeat, macro=0.45, seeds=[1], source=source)
        self.assertEqual(again, node_id)
        node = self.campaign.node(node_id)
        self.assertEqual(node["evaluations"], [0, 1, 2], "a rerun seed is recovery, not a fourth seed")
        self.assertEqual(node["aggregate_score"]["seed_scores"]["1"], 0.45)

    def test_a_replication_ticket_may_not_evaluate_different_code(self) -> None:
        development = dict(self.ticket, seeds=[0, 1, 2], stage="development")
        node_id = self.campaign.complete(development, macro=0.4, source=b"import a\n")
        with self.assertRaises(EvidenceError) as raised:
            self.campaign.complete(
                dict(development, node_id=node_id), seeds=[1], source=b"import b\n"
            )
        self.assertIn("additional independent seed", str(raised.exception))

    def test_the_same_code_under_a_new_profile_epoch_is_a_new_node(self) -> None:
        source = b"import optimizer\nrun()\n"
        code_hash = evidence.compute_code_hash(source, b"numpy==1.26.4")
        self.assertNotEqual(
            evidence.node_id_for(code_hash, None), evidence.node_id_for(code_hash, 1)
        )


class TwoPartResultTest(unittest.TestCase):
    """The four cells of the mechanism-result and anchor-eligibility matrix."""

    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)
        self.campaign.run_discovery()
        for ticket in self.campaign.plan()["tickets"]:
            self.campaign.bind_blueprint(ticket)
        self.campaign.close()
        self.tickets = self.campaign.plan()["tickets"]
        self.parent_mean = self.campaign.node(self.tickets[0]["parent_node_id"])["aggregate_score"]["macro_mean"]

    def test_refuted_mechanism_is_ineligible(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], macro=0.9, mechanism_result="refuted")
        node = self.campaign.node(node_id)
        self.assertEqual(node["mechanism_result"], "refuted")
        self.assertEqual(node["anchor_eligibility"], "ineligible")

    def test_confirmed_but_materially_inferior_is_knowledge_only(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], macro=self.parent_mean - 0.2)
        node = self.campaign.node(node_id)
        self.assertEqual(node["mechanism_result"], "confirmed")
        self.assertEqual(node["anchor_eligibility"], "rejected")

    def test_confirmed_and_non_inferior_competes_for_anchor(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], macro=self.parent_mean + 0.05)
        node = self.campaign.node(node_id)
        self.assertEqual(node["mechanism_result"], "confirmed")
        self.assertEqual(node["anchor_eligibility"], "candidate")

    def test_a_statistically_equivalent_simplification_stays_eligible(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], macro=self.parent_mean)
        self.assertEqual(self.campaign.node(node_id)["anchor_eligibility"], "candidate")

    def test_inconclusive_evidence_is_inconclusive_on_both_axes(self) -> None:
        node_id = self.campaign.complete(
            self.tickets[0], macro=self.parent_mean, mechanism_result="inconclusive"
        )
        node = self.campaign.node(node_id)
        self.assertEqual(node["mechanism_result"], "inconclusive")
        self.assertEqual(node["anchor_eligibility"], "inconclusive")

    def test_a_failed_execution_is_never_a_candidate(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], status="buggy")
        node = self.campaign.node(node_id)
        self.assertEqual(node["execution_status"], "buggy")
        self.assertEqual(node["anchor_eligibility"], "inconclusive")


class OracleReceiptTest(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = {
            "stage": "research_in_depth",
            "suggestion_batch_size": 5,
            "oracle_budget_per_task": 300,
            "task_timeout_seconds": 7200,
            "prepare_timeout_seconds": 3600,
            "node_timeout_seconds": 40500,
            "cpu_cores": 6,
            "memory_mb": 16000,
            "resource_enforcement": "slurm-exclusive-exact",
            "settings_hash": "a" * 64,
        }

    def test_every_allowed_batch_keeps_the_same_total_budget(self) -> None:
        totals = set()
        for batch in (1, 2, 5, 10):
            profile = dict(self.profile, suggestion_batch_size=batch)
            summary = fixtures.summary(seed=0, macro=0.5, batch_size=batch)
            receipt = execution.oracle_receipt(summary, profile)
            self.assertTrue(receipt["compliant"], receipt["violation"])
            self.assertEqual(receipt["suggestion_batch_size"], batch)
            totals.add(receipt["total_calls"])
        self.assertEqual(totals, {300 * len(fixtures.TASKS)})

    def test_a_mid_epoch_batch_change_is_rejected(self) -> None:
        summary = fixtures.summary(seed=0, macro=0.5, batch_size=10)
        receipt = execution.oracle_receipt(summary, self.profile)
        self.assertFalse(receipt["compliant"])
        self.assertIn("not the frozen 5", receipt["violation"])

    def test_an_oversized_budget_is_rejected(self) -> None:
        summary = fixtures.summary(seed=0, macro=0.5, batch_size=5)
        summary["tasks"][0]["oracle_calls"] = 400
        summary["total_oracle_evaluations"] = 400 + 300 * 4
        receipt = execution.oracle_receipt(summary, self.profile)
        self.assertFalse(receipt["compliant"])
        self.assertIn("exceeded", receipt["violation"])

    def test_a_short_successful_run_cannot_prove_compliance(self) -> None:
        summary = fixtures.summary(seed=0, macro=0.5, batch_size=5)
        summary["tasks"][0]["oracle_calls"] = 120
        summary["total_oracle_evaluations"] = 120 + 300 * 4
        receipt = execution.oracle_receipt(summary, self.profile)
        self.assertFalse(receipt["compliant"])
        self.assertIn("did not exhaust", receipt["violation"])


class BlueprintStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)

    def test_a_revision_never_rewrites_a_historical_version(self) -> None:
        ledger = self.campaign.ledger
        ledger.store_blueprint(fixtures.blueprint("L01", version=1))
        ledger.store_blueprint(
            fixtures.blueprint("L01", version=2, revision_reason="the generator stage split")
        )
        view = ledger.view("campaign", self.campaign.snapshot)
        self.assertEqual(view["blueprints"]["L01"]["blueprint_version"], 2)
        self.assertEqual(
            [item["blueprint_version"] for item in view["blueprint_history"]["L01"]], [1, 2]
        )
        first = read_json(ledger.blueprint_path("L01", 1))
        self.assertEqual(first["blueprint_version"], 1)
        self.assertIsNone(first.get("revision_reason"))

    def test_each_lineage_keeps_its_own_blueprint(self) -> None:
        ledger = self.campaign.ledger
        ledger.store_blueprint(fixtures.blueprint("L01"))
        ledger.store_blueprint(fixtures.blueprint("L02"))
        view = ledger.view("campaign", self.campaign.snapshot)
        self.assertEqual(sorted(view["blueprints"]), ["L01", "L02"])


class CurateLedgerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign()
        self.addCleanup(self._handle.cleanup)
        self.campaign.run_discovery()
        for ticket in self.campaign.plan()["tickets"]:
            self.campaign.bind_blueprint(ticket)
        self.campaign.close()
        self.tickets = self.campaign.plan()["tickets"]

    def test_observations_are_immutable_once_written(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], macro=0.6)
        first = self.campaign.ledger.observe(node_id, self.campaign.snapshot)
        second = self.campaign.ledger.observe(node_id, self.campaign.snapshot)
        self.assertEqual(first, second)

    def test_cluster_summaries_are_append_only(self) -> None:
        definition = "information-gain acquisition"
        node_id = self.campaign.complete(self.tickets[0], macro=0.6)
        observation = self.campaign.ledger.observe(node_id, self.campaign.snapshot)
        self.campaign.ledger.apply_curate_report(
            fixtures.curate_report(definition, node_ids=[node_id]), [observation], 1
        )
        second = self.campaign.complete(self.tickets[1], macro=0.61)
        observation_two = self.campaign.ledger.observe(second, self.campaign.snapshot)
        clusters = self.campaign.ledger.apply_curate_report(
            fixtures.curate_report(definition, node_ids=[second]), [observation_two], 2
        )
        cluster = clusters[0]
        self.assertEqual(cluster["attempts"], 2)
        self.assertEqual([item["round"] for item in cluster["summary"]], [1, 2])
        self.assertEqual(cluster["first_seen_round"], 1)
        self.assertEqual(cluster["last_seen_round"], 2)

    def test_a_reworded_definition_creates_a_separate_cluster(self) -> None:
        self.assertNotEqual(
            evidence.cluster_id_for("information-gain acquisition"),
            evidence.cluster_id_for("information gain in the acquisition rule"),
        )
        self.assertEqual(
            evidence.cluster_id_for("Information-Gain Acquisition"),
            evidence.cluster_id_for("  information-gain   acquisition "),
        )

    def test_each_cluster_claims_its_own_observations(self) -> None:
        first = self.campaign.complete(self.tickets[0], macro=0.60)
        second = self.campaign.complete(self.tickets[1], macro=0.61)
        observations = [
            self.campaign.ledger.observe(node, self.campaign.snapshot) for node in (first, second)
        ]
        report = fixtures.curate_report("acquisition family", "generator family")
        report["cluster_updates"][0]["node_ids"] = [first]
        report["cluster_updates"][1]["node_ids"] = [second]
        clusters = self.campaign.ledger.apply_curate_report(report, observations, 1)
        self.assertEqual(clusters[0]["node_ids"], [first])
        self.assertEqual(clusters[1]["node_ids"], [second])

    def test_a_cluster_may_not_claim_an_observation_from_another_round(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], macro=0.60)
        observation = self.campaign.ledger.observe(node_id, self.campaign.snapshot)
        report = fixtures.curate_report("acquisition family", node_ids=["n-000000000000"])
        with self.assertRaises(EvidenceError) as raised:
            self.campaign.ledger.apply_curate_report(report, [observation], 1)
        self.assertIn("did not produce", str(raised.exception))

    def test_a_settled_cluster_cannot_be_reopened_without_a_rationale(self) -> None:
        definition = "latent interpolation"
        node_id = self.campaign.complete(self.tickets[0], macro=0.6, mechanism_result="refuted")
        observation = self.campaign.ledger.observe(node_id, self.campaign.snapshot)
        self.campaign.ledger.apply_curate_report(
            fixtures.curate_report(definition, node_ids=[node_id]), [observation], 1
        )
        cluster_id = evidence.cluster_id_for(definition)
        with self.assertRaises(EvidenceError):
            self.campaign.ledger.may_reopen(cluster_id, fixtures.intent())
        self.campaign.ledger.may_reopen(
            cluster_id,
            fixtures.intent(
                revisited_cluster=cluster_id,
                revisit_rationale="the parent now exposes calibrated variance, which the earlier attempt lacked",
            ),
        )

    def test_curate_records_the_round_injection_disposition(self) -> None:
        node_id = self.campaign.complete(self.tickets[0], macro=0.6)
        observation = self.campaign.ledger.observe(
            node_id,
            self.campaign.snapshot,
            injection={
                "injection_id": "inj-0001",
                "status": "partially_used",
                "reason": "the suggested probe informed the observable but not the mechanism",
            },
        )
        self.assertEqual(observation["round_injection_disposition"]["status"], "partially_used")


if __name__ == "__main__":
    unittest.main()
