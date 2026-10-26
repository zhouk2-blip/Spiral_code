"""The molecular digest: what the agent is shown, and what it may quote."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.protocol.policy_core import molecules


def write_trajectory(directory: Path, task: str, records: list[dict]) -> None:
    path = directory / "trajectories" / f"{task}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(item) for item in records) + "\n")


def trajectory(count: int = 12) -> list[dict]:
    records = [
        {
            "evaluation": index + 1,
            "source": "initial",
            "smiles": f"CCC{'C' * index}O",
            "score": 0.001 * (index + 1),
        }
        for index in range(2)
    ]
    records += [
        {
            "evaluation": index + 3,
            "source": "optimizer",
            "smiles": f"c1ccccc1{'C' * index}N",
            "canonical_smiles": f"c1ccccc1{'C' * index}N",
            "score": 0.01 * (index + 1),
        }
        for index in range(count - 2)
    ]
    return records


class StringCounterTest(unittest.TestCase):
    def test_two_letter_elements_are_not_read_as_aromatic_atoms(self) -> None:
        """The lowercase in ``Cl`` and ``Br`` is an element, not an aromatic atom."""
        counters = molecules.string_level_counters(["CCC(C)(C)Br", "ClCCCl"])
        self.assertEqual(counters["aromatic_atom_rate"], 0.0)
        self.assertEqual(counters["halogen_rate"], 1.0)

    def test_bracket_atoms_do_not_create_false_aromaticity(self) -> None:
        counters = molecules.string_level_counters(["[NH4+]", "[Na+].[Cl-]"])
        self.assertEqual(counters["aromatic_atom_rate"], 0.0)

    def test_a_real_aromatic_ring_is_counted(self) -> None:
        counters = molecules.string_level_counters(["c1ccccc1", "CCCC"])
        self.assertEqual(counters["aromatic_atom_rate"], 0.5)
        self.assertEqual(counters["ring_closure_rate"], 0.5)

    def test_cumulated_double_bonds_are_visible(self) -> None:
        """Allene-rich output is the failure this counter exists to expose."""
        counters = molecules.string_level_counters(["C=C=CC", "CCCC"])
        self.assertEqual(counters["cumulated_double_bond_rate"], 0.5)

    def test_an_empty_set_counts_nothing_rather_than_dividing_by_zero(self) -> None:
        self.assertEqual(molecules.string_level_counters([]), {})


class DigestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        for seed in (0, 1):
            write_trajectory(self.root / f"seed-{seed}", "deco_hop", trajectory())
        self.addCleanup(self.temporary.cleanup)

    def test_it_reads_every_seed_it_is_given(self) -> None:
        digest = molecules.node_digest(
            [self.root / "seed-0", self.root / "seed-1"], tasks=["deco_hop"]
        )
        task = digest["tasks"][0]
        self.assertEqual(task["seeds"], ["0", "1"])
        self.assertEqual(task["molecules_read"], 24)

    def test_the_best_molecules_lead_and_the_worst_follow(self) -> None:
        digest = molecules.node_digest([self.root / "seed-0"], tasks=["deco_hop"])
        task = digest["tasks"][0]
        self.assertGreater(
            task["best_molecules"][0]["score"], task["worst_molecules"][0]["score"]
        )

    def test_initial_molecules_are_kept_apart_from_proposals(self) -> None:
        """The ten fixed molecules are given, not generated, and never count as output."""
        digest = molecules.node_digest([self.root / "seed-0"], tasks=["deco_hop"])
        task = digest["tasks"][0]
        self.assertEqual(task["proposed_by_optimizer"], 10)
        self.assertTrue(
            all(item["source"] == "initial" for item in task["initial_molecules"])
        )

    def test_a_task_with_no_trajectory_is_reported_not_dropped(self) -> None:
        digest = molecules.node_digest(
            [self.root / "seed-0"], tasks=["deco_hop", "median_2"]
        )
        self.assertEqual(digest["tasks_without_trajectories"], ["median_2"])

    def test_the_task_order_follows_the_frozen_benchmark_order(self) -> None:
        write_trajectory(self.root / "seed-0", "zaleplon_mpo", trajectory())
        digest = molecules.node_digest(
            [self.root / "seed-0"], tasks=["zaleplon_mpo", "deco_hop"]
        )
        self.assertEqual([item["task"] for item in digest["tasks"]], ["zaleplon_mpo", "deco_hop"])

    def test_citable_molecules_are_exactly_what_the_digest_showed(self) -> None:
        digest = molecules.node_digest([self.root / "seed-0"], tasks=["deco_hop"])
        quoted = molecules.citable_smiles(digest)
        self.assertIn(digest["tasks"][0]["best_molecules"][0]["smiles"], quoted)
        self.assertNotIn("c1ccccc1NCCOCCO", quoted)

    def test_a_directory_without_trajectories_is_skipped_quietly(self) -> None:
        digest = molecules.node_digest([self.root / "seed-9"], tasks=["deco_hop"])
        self.assertEqual(digest["tasks"], [])


if __name__ == "__main__":
    unittest.main()
