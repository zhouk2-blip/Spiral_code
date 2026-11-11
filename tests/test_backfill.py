"""Backfilling a campaign recorded before the reader-facing artifacts existed.

A schema change under a finished campaign leaves nodes that carry every fact the
new artifacts re-present but not the artifacts themselves. Backfill closes that
gap, and it is held to the same contracts the live roles face: an answer that
quotes a molecule nobody generated, or phrases transferable guidance as one
objective's answer, is refused rather than partially applied.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import src.protocol.graph_policy as graph_policy
from src.protocol.policy_core import ProtocolError, read_json, write_json
from tests import fixtures


TRAJECTORY = [
    {"evaluation": 1, "source": "initial", "smiles": "CCCO", "score": 0.01},
    {"evaluation": 2, "source": "optimizer", "smiles": "c1ccccc1N", "score": 0.42},
    {"evaluation": 3, "source": "optimizer", "smiles": "C=C=CCC", "score": 0.03},
]


class BackfillTest(unittest.TestCase):
    def setUp(self) -> None:
        self.campaign, self._handle = fixtures.temporary_campaign(run_tag="back")
        self.addCleanup(self._handle.cleanup)
        self.repo = Path(self._handle.name)
        self.campaign.run_discovery()
        self.campaign.publish_snapshot()
        self.paths = graph_policy.Paths(self.repo, "back")

        self.node_id = sorted(
            path.stem for path in self.campaign.ledger.nodes_dir.glob("n-*.json")
        )[0]
        self.node_path = self.campaign.ledger.nodes_dir / f"{self.node_id}.json"
        # The immutable observation exists before the backfill, exactly as it
        # does in a campaign that already closed a round.
        self.campaign.ledger.observe(self.node_id, self.campaign.snapshot)
        self._strip(self.node_path)
        self._publish_trajectories(self.node_id)

    def _strip(self, path: Path) -> None:
        """Make one node look like a record written before the fields existed."""
        node = read_json(path)
        node["research_intent"].pop("approach", None)
        (node.get("activation_evidence") or {}).pop("finding_summary", None)
        node.pop("molecular_assessment", None)
        write_json(path, node)

    def _publish_trajectories(self, node_id: str) -> None:
        directory = self.repo / "runs" / "back" / "nodes" / node_id / "seed-0" / "trajectories"
        directory.mkdir(parents=True, exist_ok=True)
        for task in fixtures.TASKS:
            (directory / f"{task}.jsonl").write_text(
                "\n".join(json.dumps(item) for item in TRAJECTORY) + "\n"
            )

    def brief(self) -> dict:
        return graph_policy.backfill_brief_command(self.paths, self.node_id)

    def request(self) -> dict:
        return read_json(self.paths.root / "backfill" / f"{self.node_id}.request.json")

    def answer(self, **overrides) -> dict:
        payload = {
            "approach": {
                "method_basis": (
                    "The method evolves a population of scored molecules by breeding "
                    "the highest ranked ones and mutating their graphs."
                ),
                "novelty": (
                    "This root commits to rank-quantile parent sampling and greedy "
                    "survivor retention, which the method statement leaves open."
                ),
            },
            "finding_summary": {
                "headline": "The population loop ran and reached a mid-table score",
                "results": "The run completed every task and recorded a macro mean in the middle of the field.",
                "insights": "Graph evolution is viable here, but the generator's ring chemistry is untested.",
            },
        }
        payload.update(overrides)
        return payload

    def apply(self, answer: dict) -> dict:
        write_json(Path(self.request()["response_path"]), answer)
        return graph_policy.backfill_apply_command(self.paths, self.node_id)

    # -- the brief --------------------------------------------------------

    def test_it_asks_only_for_what_the_record_is_missing(self) -> None:
        payload = self.brief()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(
            payload["requests"][0]["missing"],
            ["approach", "finding_summary"],
        )

    def test_the_request_carries_how_far_the_objective_separated_the_output(self) -> None:
        self.brief()
        reading = self.request()["context"]["objective_response"]
        self.assertEqual({row["task"] for row in reading["tasks"]}, set(fixtures.TASKS))
        first = reading["tasks"][0]
        self.assertEqual(first["scored_molecules"], len(TRAJECTORY))
        self.assertIn("halogen_identified_tied_scores", first)
        # The molecules themselves stay in the archive, not in the request.
        self.assertNotIn("best_molecules", first)

    def test_a_node_that_already_has_the_artifacts_is_not_asked_again(self) -> None:
        self.brief()
        self.apply(self.answer())
        self.assertEqual(graph_policy.backfill_brief_command(self.paths, self.node_id)["count"], 0)

    # -- applying ---------------------------------------------------------

    def test_a_valid_answer_reaches_the_node_and_the_observation(self) -> None:
        self.brief()
        applied = self.apply(self.answer())
        self.assertEqual(applied["count"], 1)

        node = read_json(self.node_path)
        self.assertIn("rank-quantile", node["research_intent"]["approach"]["novelty"])
        self.assertIn(
            "mid-table", node["activation_evidence"]["finding_summary"]["headline"]
        )
        observation = read_json(
            self.campaign.ledger.observations_dir / f"{self.node_id}.json"
        )
        self.assertTrue(observation["finding_summary"])

    def test_it_never_touches_what_the_observation_claims(self) -> None:
        """Backfill re-presents evidence. It may not restate a result."""
        path = self.campaign.ledger.observations_dir / f"{self.node_id}.json"
        before = read_json(path)
        self.brief()
        self.apply(self.answer())
        after = read_json(path)
        for field in ("mechanism_result", "anchor_eligibility", "replica_scores", "round"):
            self.assertEqual(before[field], after[field], field)

    def test_a_malformed_approach_is_refused(self) -> None:
        self.brief()
        answer = self.answer()
        answer["approach"]["novelty"] = "faster"
        with self.assertRaises(ProtocolError):
            self.apply(answer)

    def test_a_finding_restating_the_change_is_refused(self) -> None:
        self.brief()
        answer = self.answer()
        answer["finding_summary"]["what_changed"] = "the population loop was added"
        with self.assertRaises(ProtocolError):
            self.apply(answer)

    def test_a_node_with_no_answer_is_left_alone(self) -> None:
        self.brief()
        self.assertEqual(graph_policy.backfill_apply_command(self.paths, self.node_id)["count"], 0)
        self.assertIsNone((read_json(self.node_path).get("activation_evidence") or {}).get("finding_summary"))


if __name__ == "__main__":
    unittest.main()
