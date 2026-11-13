"""The seed driver: each slot advances on its own, with no barrier between them."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

DRIVER = Path(__file__).resolve().parent.parent / "server" / "slot_seeds.sh"

#: Seconds each stub seed takes. Slot 1's first seed is the slow one, so a
#: driver that waits for every slot before advancing cannot start slot 0's
#: second seed until it finishes.
DURATIONS = {("0", "0"): 0.2, ("0", "1"): 0.2, ("1", "0"): 4.0, ("1", "1"): 0.2}

ADVANCE = '''\
import json, os, sys
from pathlib import Path
# A stand-in protocol: two slots of two seeds each, handed out one per slot,
# in the shape `loop._slot_work` produces.
root = Path(os.environ["STUB_ROOT"])
work = []
for slot in ("0", "1"):
    for seed in ("0", "1"):
        receipt = root / f"receipt-{slot}-{seed}.json"
        if receipt.exists():
            continue
        work.append({
            "id": f"t{slot}:seed-{seed}", "kind": "slot", "step": "seed",
            "ticket_id": f"t{slot}", "slot": int(slot), "seed": int(seed),
            "commands": [f"bash server/slot_run.sh {slot} TAG {seed}"],
            "done_when": str(receipt),
        })
        break
json.dump({"status": "work" if work else "idle", "work": work}, sys.stdout)
'''

RUN = '''\
#!/usr/bin/env bash
# Launch a stub seed and return at once, the way slot_run.sh does.
set -u
slot=$1; seed=$3
python3 - "$slot" "$seed" <<'PY' &
import json, os, sys, time
from pathlib import Path
slot, seed = sys.argv[1], sys.argv[2]
time.sleep(float(os.environ[f"DURATION_{slot}_{seed}"]))
receipt = Path(os.environ["STUB_ROOT"]) / f"receipt-{slot}-{seed}.json"
receipt.write_text(json.dumps({"slot": slot, "seed": seed}))
PY
disown
echo "slot_run launched: slot=$slot seed=$seed"
'''


class SlotSeedDriverTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        server = self.repo / "server"
        server.mkdir()
        shutil.copy(DRIVER, server / "slot_seeds.sh")
        self.policy = self.repo / "src" / "protocol" / "graph_policy.py"
        self.policy.parent.mkdir(parents=True)
        self.policy.write_text(ADVANCE)
        run = server / "slot_run.sh"
        run.write_text(RUN)
        run.chmod(0o750)
        self.stub = self.repo / "stub"
        self.stub.mkdir()
        self.env = {
            **os.environ,
            "STUB_ROOT": str(self.stub),
            **{f"DURATION_{s}_{d}": str(value) for (s, d), value in DURATIONS.items()},
        }

    def drive(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.repo / "server" / "slot_seeds.sh"), "TAG", *args],
            cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=120,
        )

    def receipt(self, slot: str, seed: str) -> Path:
        return self.stub / f"receipt-{slot}-{seed}.json"

    def test_a_slot_that_finishes_early_starts_its_next_seed_at_once(self) -> None:
        done = self.drive("1")
        self.assertEqual(done.returncode, 0, done.stderr)
        for slot in ("0", "1"):
            for seed in ("0", "1"):
                self.assertTrue(self.receipt(slot, seed).is_file(), f"slot {slot} seed {seed}")
        # The whole point: slot 0's second seed ran while slot 1's first was
        # still going. Under a barrier it could only start after it.
        self.assertLess(
            self.receipt("0", "1").stat().st_mtime,
            self.receipt("1", "0").stat().st_mtime,
            "slot 0 waited for slot 1 instead of advancing on its own",
        )

    def test_it_stops_at_work_that_is_not_a_seed(self) -> None:
        """Setup, smoke and finalize stay with the orchestrator."""
        self.policy.write_text(textwrap.dedent('''\
            import json, sys
            json.dump({"status": "work", "work": [
                {"id": "t0:finalize", "kind": "slot", "step": "finalize", "slot": 0,
                 "commands": ["bash server/slot_finalize.sh 0 TAG"],
                 "done_when": "the ticket is recorded and the slot is clean"}]}, sys.stdout)
            '''))
        done = self.drive("1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("is not a seed", done.stdout)

    def test_a_failing_advance_stops_the_driver(self) -> None:
        self.policy.write_text(
            'import sys\nprint("the campaign is locked", file=sys.stderr)\nraise SystemExit(1)\n'
        )
        done = self.drive("1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("advance failed", done.stderr)
        self.assertIn("the campaign is locked", done.stderr)

    def test_an_agent_request_is_not_an_error(self) -> None:
        """Exit 3 means a role owes an answer, which is the orchestrator's business."""
        self.policy.write_text(
            'import json, sys\njson.dump({"status": "work", "work": []}, sys.stdout)\n'
            'raise SystemExit(3)\n'
        )
        done = self.drive("1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("no seed work due", done.stdout)

    def test_a_receipt_that_does_not_move_the_protocol_on_stops_the_driver(self) -> None:
        """A seed due again after its own receipt landed would otherwise respawn forever."""
        self.policy.write_text(textwrap.dedent('''\
            import json, os, sys
            from pathlib import Path
            receipt = Path(os.environ["STUB_ROOT"]) / "receipt-0-0.json"
            json.dump({"status": "work", "work": [
                {"id": "t0:seed-0", "kind": "slot", "step": "seed", "slot": 0, "seed": 0,
                 "commands": ["bash server/slot_run.sh 0 TAG 0"],
                 "done_when": str(receipt)}]}, sys.stdout)
            '''))
        done = self.drive("1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("due again", done.stderr)
        # It relaunched nothing: one receipt, written once.
        self.assertTrue(self.receipt("0", "0").is_file())

    def test_seeds_launched_together_are_one_item_done_when_every_receipt_landed(self) -> None:
        """A slot that runs its seeds at once hands them out as one item with several receipts."""
        self.policy.write_text(textwrap.dedent('''\
            import json, os, sys
            from pathlib import Path
            root = Path(os.environ["STUB_ROOT"])
            receipts = [root / f"receipt-0-{seed}.json" for seed in (0, 1)]
            work = [] if all(r.exists() for r in receipts) else [
                {"id": "t0:seed-0-1", "kind": "slot", "step": "seed", "slot": 0, "seed": None, "seeds": [0, 1],
                 "commands": ["bash server/slot_run.sh 0 TAG 0,1"],
                 "done_when": "every path in receipts exists", "receipts": [str(r) for r in receipts]}]
            json.dump({"status": "work" if work else "idle", "work": work}, sys.stdout)
            '''))
        (self.repo / "server" / "slot_run.sh").write_text(textwrap.dedent('''\
            #!/usr/bin/env bash
            # Launch both seeds of the list at once and return, the way slot_run.sh does.
            echo "$3" >> "$STUB_ROOT/launches.log"
            for seed in ${3//,/ }; do
              ( sleep "$(( seed * 2 + 1 ))e-1"; sleep "$seed"; echo "{}" > "$STUB_ROOT/receipt-$1-$seed.json" ) &
            done
            disown -a
            echo "slot_run launched: slot=$1 seeds=$3"
            '''))
        done = self.drive("1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.receipt("0", "0").is_file() and self.receipt("0", "1").is_file())
        self.assertLess(self.receipt("0", "0").stat().st_mtime, self.receipt("0", "1").stat().st_mtime)
        # The first receipt alone finished nothing: the item was launched once and never asked for again.
        self.assertEqual((self.stub / "launches.log").read_text().split(), ["0,1"])
        self.assertEqual(done.stdout.count("t0:seed-0-1 finished"), 1)


if __name__ == "__main__":
    unittest.main()
