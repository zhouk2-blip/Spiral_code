"""A slot may run several of a ticket's formal seeds together, inside its one resource lease."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from src.protocol import graph_policy as gp
from src.protocol.policy_core import campaign, loop, read_json
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests.test_advance_loop import Operator

REPO = Path(__file__).resolve().parent.parent
GROUP = REPO / 'server' / 'seed_group.sh'


def seed_items(result):
    return [item for item in result['work'] if item.get('step') == 'seed']


class SeedConcurrencyTest(unittest.TestCase):
    def campaign(self, **settings):
        harness = campaign_fixture.EndToEndCampaignTest()
        with mock.patch.dict(fixtures.SETTINGS, settings):
            harness.setUp()
        self.addCleanup(harness.doCleanups)
        return harness

    def panel(self, h, item):
        return gp.load_snapshot(h.paths)['tickets'][item['ticket_id']]['seeds']

    def first_panel_work(self, h, operator):
        """Advance until a ticket with a whole seed panel is due; Discovery screens on one seed."""
        result = operator.drive_until(
            lambda result: any(len(self.panel(h, item)) >= 3 for item in seed_items(result)))
        return [item for item in seed_items(result) if len(self.panel(h, item)) >= 3]

    def state(self, h, slot):
        return (h.paths.slots / f'slot-{slot}.state').read_text().strip()

    def test_a_campaign_without_the_setting_runs_one_seed_at_a_time(self):
        h = self.campaign()
        self.assertEqual(loop.seed_concurrency(gp.load_snapshot(h.paths)), 1)
        self.assertNotIn('slot_seed_concurrency', gp.load_snapshot(h.paths)['settings'],
                         'an absent setting leaves the frozen settings as they were')
        for item in self.first_panel_work(h, Operator(h)):
            first = self.panel(h, item)[0]
            self.assertEqual(item['seeds'], [first])
            self.assertEqual((item['seed'], item['id']), (first, f"{item['ticket_id']}:seed-{first}"))
            self.assertEqual(item['commands'], [f"bash server/slot_run.sh {item['slot']} campaign {first}"])
            self.assertEqual(item['receipts'], [item['done_when']])

    def test_a_slot_is_handed_all_its_seeds_at_once(self):
        h = self.campaign(slot_seed_concurrency=3)
        self.assertEqual(loop.seed_concurrency(gp.load_snapshot(h.paths)), 3)
        operator = Operator(h)
        for item in self.first_panel_work(h, operator):
            staging, seeds = operator.staging(item), self.panel(h, item)
            self.assertEqual(len(seeds), 3)
            self.assertEqual(item['seeds'], seeds)
            self.assertIsNone(item['seed'])
            self.assertEqual(item['id'], f"{item['ticket_id']}:seed-" + '-'.join(map(str, seeds)))
            self.assertEqual(item['commands'],
                             [f"bash server/slot_run.sh {item['slot']} campaign " + ','.join(map(str, seeds))])
            self.assertEqual(item['receipts'], [str(staging / f'seed-{seed}/execution.json') for seed in seeds])

    def test_a_seed_that_ends_first_leaves_the_others_running_and_none_due_again(self):
        h = self.campaign(slot_seed_concurrency=3)
        operator = Operator(h)
        item = self.first_panel_work(h, operator)[0]
        slot, ticket_id = item['slot'], item['ticket_id']
        first, second, third = item['seeds']
        (h.paths.slots / f'slot-{slot}.state').write_text(f'running seeds={first},{second},{third}\n')

        operator.finish_seed(item, second)
        self.assertEqual(self.state(h, slot), f'running seeds={first},{third}')
        result = operator.advance()
        self.assertFalse([i for i in seed_items(result) if i['ticket_id'] == ticket_id],
                         'the seeds still running must not be launched a second time')
        self.assertIn(f'{ticket_id}:seed-{first}-{third}', [wait['id'] for wait in result['waiting']])

        operator.finish_seed(item, first)
        self.assertEqual(self.state(h, slot), f'running seed={third}')
        operator.finish_seed(item, third)
        self.assertEqual(self.state(h, slot), f'parsed seed={third}')
        for receipt in item['receipts']:
            self.assertEqual(read_json(Path(receipt))['status'], 'ok')
        result = operator.advance()
        self.assertFalse([i for i in seed_items(result) if i['ticket_id'] == ticket_id],
                         'with every receipt in, no seed of this ticket is due')

    def test_a_smaller_concurrency_hands_the_seeds_out_in_groups(self):
        h = self.campaign(slot_seed_concurrency=2)
        operator = Operator(h)
        item = self.first_panel_work(h, operator)[0]
        first, second, third = self.panel(h, item)
        self.assertEqual((item['seeds'], item['id']), ([first, second], f"{item['ticket_id']}:seed-{first}-{second}"))
        operator.slot_seed(item)
        following = [i for i in seed_items(operator.advance()) if i['ticket_id'] == item['ticket_id']]
        self.assertEqual([(i['seeds'], i['seed']) for i in following], [([third], third)])

    def test_the_whole_campaign_still_reaches_its_gate(self):
        h = self.campaign(slot_seed_concurrency=3)
        launches = []

        class Recording(Operator):
            def slot_seed(self, item):
                launches.append((item['seeds'], gp.load_snapshot(self.paths)['tickets'][item['ticket_id']]['seeds']))
                super().slot_seed(item)

        gate = Recording(h).drive({'human'})
        self.assertEqual(gate['campaign_status'], 'awaiting_human_selection')
        self.assertTrue(any(len(seeds) == 3 for seeds, _ in launches), 'whole panels ran as one launch')
        for seeds, panel in launches:
            self.assertEqual(seeds, panel, 'a panel is never split')

    def test_the_setting_must_be_a_positive_integer(self):
        campaign.normalize_settings(fixtures.settings(slot_seed_concurrency=3))
        for bad in (0, -1, 1.5, 'all'):
            with self.assertRaises(campaign.CampaignError, msg=repr(bad)):
                campaign.normalize_settings(fixtures.settings(slot_seed_concurrency=bad))


class SlotStateTest(unittest.TestCase):
    def test_a_running_state_names_one_seed_or_several(self):
        self.assertEqual(loop.running_seeds('running seed=4'), [4])
        self.assertEqual(loop.running_seeds('running seeds=0,1,2'), [0, 1, 2])
        for other in (None, '', 'parsed seed=2', 'smoke_passed', 'running seeds=', 'running seeds=0,'):
            self.assertEqual(loop.running_seeds(other), [], repr(other))
        self.assertEqual(loop.running_state([4]), 'running seed=4')
        self.assertEqual(loop.running_state([0, 1, 2]), 'running seeds=0,1,2')


EVALUATE = '''\
#!/usr/bin/env bash
# Stands in for the evaluator: record the arguments, take a while, exit as told.
out=""; seed=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  case "${args[i]}" in
    --output-dir) out="${args[i+1]}" ;;
    --seed) seed="${args[i+1]}" ;;
  esac
done
date +%s.%N > "$out/started"
printf '%s\\n' "$*" > "$out/args"
echo "evaluating seed $seed"
sleep "${STUB_SECONDS:-1}"
date +%s.%N > "$out/ended"
[ "$seed" = 1 ] && exit 7
exit 0
'''

#: Stands in for run_with_lease.sh: the same arguments, a time limit, no Slurm.
LEASE = '''\
#!/usr/bin/env bash
printf '%s\\n' "$1 $2 $3 $4" >> "$(dirname "$0")/../.slots/leases.log"
limit="$4"; shift 4
exec timeout "$limit" "$@"
'''

#: Stands in for slot_receipts.py: record the parse and write the receipt it names.
RECEIPTS = '''\
import argparse, json
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument('command')
for name in ('--slot', '--run-tag', '--ticket', '--seed', '--exit-code'):
    parser.add_argument(name)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
with (root / '.slots' / 'parses.log').open('a') as handle:
    handle.write(f'{args.command} {args.slot} {args.run_tag} {args.ticket} {args.seed} {args.exit_code}\\n')
(root / 'staging' / f'seed-{args.seed}' / 'execution.json').write_text(json.dumps({'exit_code': int(args.exit_code)}))
print(f'parsed seed={args.seed}')
'''


class SeedGroupScriptTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        server = self.root / 'server'
        server.mkdir()
        shutil.copy(GROUP, server / 'seed_group.sh')
        (server / 'run_with_lease.sh').write_text(LEASE)
        (server / 'slot_receipts.py').write_text(RECEIPTS)
        self.evaluate = self.root / 'evaluate.sh'
        self.evaluate.write_text(EVALUATE)
        self.evaluate.chmod(0o750)
        self.slots = self.root / '.slots'
        self.slots.mkdir()
        self.staging = self.root / 'staging'
        for seed in (0, 1, 2):
            (self.staging / f'seed-{seed}').mkdir(parents=True)

    def launch(self, seeds='0,1,2', limit='30', seconds='1') -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ['bash', str(self.root / 'server' / 'seed_group.sh'), '3', 'TAG', 'r0002-00-replication-L01', seeds,
             '6', '16000', '1', limit, sys.executable, str(self.staging), str(self.root / 'session'),
             str(self.evaluate), '--budget', '300'],
            cwd=self.root, env={**os.environ, 'STUB_SECONDS': seconds}, capture_output=True, text=True, timeout=120)

    def lines(self, name: str) -> list[str]:
        return (self.slots / name).read_text().splitlines()

    def test_every_seed_runs_at_once_in_one_lease_and_ends_with_its_own_receipt(self):
        started = time.monotonic()
        done = self.launch()
        elapsed = time.monotonic() - started
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertLess(elapsed, 2.8, 'three one-second seeds in sequence would take three seconds')
        self.assertEqual(self.lines('leases.log'), ['6 16000 1 30'], 'one lease with the slot\'s own resources')
        for seed in (0, 1, 2):
            directory = self.staging / f'seed-{seed}'
            self.assertEqual((directory / 'args').read_text().strip(),
                             f"--budget 300 --seed {seed} --session-root {self.root / 'session'}-{seed} "
                             f'--output-dir {directory}')
            self.assertEqual((directory / 'run.log').read_text(), f'evaluating seed {seed}\nparsed seed={seed}\n')
            self.assertTrue((self.root / f'session-{seed}').is_dir())
        begins = [float((self.staging / f'seed-{seed}/started').read_text()) for seed in (0, 1, 2)]
        ends = [float((self.staging / f'seed-{seed}/ended').read_text()) for seed in (0, 1, 2)]
        self.assertLess(max(begins), min(ends), 'every seed started before any seed ended')
        # A failed seed is its own result; its siblings still finish and keep their own exit codes.
        self.assertEqual(self.lines('parses.log'), [f'parse 3 TAG r0002-00-replication-L01 {seed} {code}'
                                                    for seed, code in ((0, 0), (1, 7), (2, 0))])
        self.assertEqual(self.lines('events.log'), [f'run_tag=TAG slot=3 ticket=r0002-00-replication-L01 seed={seed} exit={code}'
                                                    for seed, code in ((0, 0), (1, 7), (2, 0))])
        self.assertEqual(sorted(path.name for path in self.slots.iterdir()),
                         ['events.log', 'leases.log', 'parses.log', 'slot-3.lease.log'], 'no exit file is left behind')

    def test_seeds_the_time_limit_ended_take_the_exit_code_of_the_lease(self):
        done = self.launch(seeds='0,2', limit='1', seconds='20')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lines('parses.log'), [f'parse 3 TAG r0002-00-replication-L01 {seed} 124' for seed in (0, 2)])
        for seed in (0, 2):
            self.assertEqual(read_json(self.staging / f'seed-{seed}/execution.json'), {'exit_code': 124})

    def test_a_stale_exit_code_from_an_earlier_ticket_is_never_read(self):
        (self.slots / 'slot-3.exit-0').write_text('0\n')
        self.launch(seeds='0,2', limit='1', seconds='20')
        self.assertEqual(self.lines('parses.log')[0], 'parse 3 TAG r0002-00-replication-L01 0 124')

    def test_it_needs_a_command(self):
        for arguments in (['--inside', str(self.staging), 's', 'e', '0,1'],
                          ['3', 'TAG', 'ticket', '0,1', '6', '16000', '1', '30', sys.executable, str(self.staging), 's']):
            done = subprocess.run(['bash', str(self.root / 'server' / 'seed_group.sh'), *arguments],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 2)
            self.assertIn('no command', done.stderr)


class SlotRunArgumentsTest(unittest.TestCase):
    """slot_run.sh refuses a malformed seed list before it touches a slot."""

    def run_slot(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {key: value for key, value in os.environ.items() if not key.startswith('SLURM_')}
        return subprocess.run(['bash', str(REPO / 'server' / 'slot_run.sh'), *args], cwd=REPO, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_malformed_seed_lists_are_refused(self):
        for seeds, message in (('0,,1', 'integers separated by commas'), ('a', 'integers separated by commas'),
                               ('0,1,0', 'listed twice')):
            done = self.run_slot('97', 'no-such-campaign', seeds)
            self.assertEqual(done.returncode, 2, seeds)
            self.assertIn(message, done.stderr)

    def test_a_smoke_run_takes_one_seed(self):
        done = self.run_slot('97', 'no-such-campaign', '0,1', '--smoke')
        self.assertEqual(done.returncode, 2)
        self.assertIn('a smoke run takes one seed', done.stderr)


if __name__ == '__main__':
    unittest.main()
