"""Allocation changes affect the next plan, never frozen work or its evidence."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.protocol import graph_policy as gp
from src.protocol.policy_core import ProtocolError, agents, campaign, execution, read_json, transactions, write_json
from tests import fixtures
from tests import test_exploration_windows as window_fixture


def allocation(count, job_id='123'):
    return {'job_id': job_id, 'cluster': 'test', 'node_list': 'gpu01',
            'assigned_gpu_ids': list(range(count)), 'execution_slot_count': count}


class SlurmAllocationTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {'SLURM_JOB_ID': '123', 'SLURM_CLUSTER_NAME': 'test',
                               'SLURM_GPUS': '99', 'CUDA_VISIBLE_DEVICES': '0,1,2,3'}, clear=True).start()
        self.run = patch.object(execution.subprocess, 'run').start()

    def respond(self, tres='cpu=12,mem=32G,gres/gpu=2,gres/gpu:a40=2', state='RUNNING', uid=None):
        line = (f'JobId=123 UserId=user({os.getuid() if uid is None else uid}) '
                f'JobState={state} NodeList=gpu01 AllocTRES={tres}')
        self.run.return_value = subprocess.CompletedProcess([], 0, stdout=line + '\n', stderr='')

    def test_live_total_wins_over_stale_environment_and_typed_subtotal(self):
        self.respond()
        self.assertEqual(execution.slurm_allocation(), allocation(2))
        self.assertEqual(self.run.call_args.args[0],
                         ['scontrol', '--oneliner', '--clusters', 'test', 'show', 'job', '123'])
        self.assertEqual(self.run.call_args.kwargs['timeout'], 15)

    def test_typed_only_counts_are_supported(self):
        self.respond(tres='cpu=24,gres/gpu:a40=2,gres/gpu:a100=1')
        self.assertEqual(execution.slurm_allocation()['execution_slot_count'], 3)

    def test_missing_job_environment_leaves_offline_planning_alone(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(execution.slurm_allocation())
        self.run.assert_not_called()

    def test_legacy_job_id_is_supported(self):
        self.respond()
        with patch.dict(os.environ, {'SLURM_JOBID': '123'}, clear=True):
            self.assertEqual(execution.slurm_allocation()['execution_slot_count'], 2)

    def test_pending_ended_cpu_only_and_other_users_jobs_are_refused(self):
        for kwargs in ({'state': 'PENDING'}, {'state': 'NODE_FAIL'}, {'state': 'COMPLETED'},
                       {'tres': 'cpu=12,mem=32G'}, {'uid': os.getuid() + 1},
                       {'tres': 'gres/gpu=unknown'}):
            with self.subTest(kwargs=kwargs):
                self.respond(**kwargs)
                with self.assertRaises(ProtocolError):
                    execution.slurm_allocation()

    def test_controller_failures_do_not_fall_back_to_four_gpus(self):
        self.run.return_value = subprocess.CompletedProcess([], 1, stdout='', stderr='Invalid job id specified')
        with self.assertRaisesRegex(ProtocolError, 'cannot verify Slurm allocation'):
            execution.slurm_allocation()
        for failure in (FileNotFoundError('scontrol'), subprocess.TimeoutExpired('scontrol', 15)):
            self.run.side_effect = failure
            with self.assertRaisesRegex(ProtocolError, 'cannot verify Slurm allocation'):
                execution.slurm_allocation()


class ResourceSyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='spiral-resources-')
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.paths = gp.Paths(self.repo, 'resources')
        self.source = self.repo / 'settings.json'
        write_json(self.source, fixtures.settings(run_tag='resources', assigned_gpu_ids=[0, 1, 2, 3]))
        mock_allocation = patch.object(execution, 'slurm_allocation', return_value=None)
        self.live = mock_allocation.start()
        self.addCleanup(mock_allocation.stop)

    def init(self, count=None):
        self.live.return_value = allocation(count) if count else None
        return gp.init_command(self.paths, self.source)

    def depth(self):
        self.init(4)
        fixture = window_fixture.ExplorationWindowTest()
        fixture.setUp()
        snapshot = fixture.snapshot
        snapshot['run_tag'] = self.paths.run_tag
        snapshot['settings']['run_tag'] = self.paths.run_tag
        snapshot = campaign.update_execution_resources(snapshot, [0, 1, 2, 3])
        snapshot['slurm_allocation'] = allocation(4)
        write_json(self.paths.snapshot, snapshot)
        write_json(self.paths.settings, snapshot['settings'])
        for node_id, node in fixture.view['nodes'].items():
            write_json(self.paths.ledger().nodes_dir / f'{node_id}.json', node)
        return fixture

    def test_init_uses_actual_allocation_and_allows_gpu_ids_to_be_omitted(self):
        raw = read_json(self.source)
        raw.pop('assigned_gpu_ids')
        write_json(self.source, raw)
        result = self.init(2)
        self.assertEqual(result['execution_slot_count'], 2)
        self.assertEqual(read_json(self.paths.settings)['assigned_gpu_ids'], [0, 1])
        self.assertEqual(gp.load_snapshot(self.paths)['slurm_allocation'], allocation(2))
        self.assertEqual(len(list(self.paths.slots.glob('slot-[0-9].json'))), 2)

    def test_plan_and_advance_resize_the_pool_in_both_directions(self):
        fixture = self.depth()
        before = gp.load_snapshot(self.paths)
        node_bytes = {p: p.read_bytes() for p in self.paths.ledger().nodes_dir.glob('*.json')}
        for count in (2, 4, 1, 3):
            with self.subTest(count=count):
                self.live.return_value = allocation(count, job_id=str(100 + count))
                # advance must synchronize before asking Search Policy for work.
                result = gp.advance_command(self.paths)
                request = read_json(Path(result['work'][0]['request_path']))
                self.assertEqual(request['context']['execution_slot_count'], count)
                self.assertIn('sync_resources', [step['step'] for step in result['performed']])
                snapshot = gp.load_snapshot(self.paths)
                self.assertEqual(snapshot['settings']['execution_slot_count'], count)
                self.assertEqual(snapshot['settings_hash'], campaign.settings_hash(snapshot['settings']))
                self.assertEqual(read_json(self.paths.settings), snapshot['settings'])
                self.assertEqual(len(list(self.paths.slots.glob('slot-[0-9].json'))), count)
                # The deterministic planner admits the new width and all three seeds.
                policy = fixture.policy([fixture.anchor] * count)
                with patch.object(agents, 'request', return_value=policy):
                    plan = gp.plan_command(self.paths)
                self.assertEqual(len(plan['tickets']), count)
                self.assertEqual(plan['execution_slot_count'], count)
                self.assertTrue(all(ticket['seeds'] == [0, 1, 2] for ticket in plan['tickets']))
                # Finish this synthetic round through the protocol, then repeat.
                current = gp.load_snapshot(self.paths)
                for ticket in plan['tickets']:
                    current = campaign.complete_ticket(current, ticket['ticket_id'], fixture.anchor, 'ok')
                current = campaign.close_round(current, [], evidence_view=fixture.view)
                write_json(self.paths.snapshot, current)
        after = gp.load_snapshot(self.paths)
        for field in ('oracle_budget_per_task', 'search_seeds', 'slot_cpu_cores', 'slot_memory_mb',
                      'task_timeout_seconds_by_stage', 'development_wave_size'):
            self.assertEqual(before['settings'][field], after['settings'][field])
        self.assertEqual(node_bytes, {p: p.read_bytes() for p in node_bytes})

    def test_direct_plan_sends_updated_capacity_to_search_policy(self):
        self.depth()
        self.live.return_value = allocation(2)
        with self.assertRaises(agents.PendingAgentDecision) as pending:
            gp.plan_command(self.paths)
        request = read_json(Path(pending.exception.request_path))
        self.assertEqual(request['context']['execution_slot_count'], 2)

    def test_pending_policy_for_four_slots_is_not_reused_after_shrinking(self):
        fixture = self.depth()
        with self.assertRaises(agents.PendingAgentDecision) as original:
            gp.plan_command(self.paths)
        old_request = Path(original.exception.request_path)
        old = read_json(old_request)
        write_json(Path(old['response_path']), fixture.policy([fixture.anchor] * 4))
        self.live.return_value = allocation(2)
        with self.assertRaises(agents.PendingAgentDecision) as resized:
            gp.plan_command(self.paths)
        new_request = Path(resized.exception.request_path)
        self.assertNotEqual(old_request, new_request)
        fresh = read_json(new_request)
        self.assertEqual(fresh['context']['execution_slot_count'], 2)
        write_json(Path(fresh['response_path']), fixture.policy([fixture.anchor] * 2))
        plan = gp.plan_command(self.paths)
        self.assertEqual(len(plan['tickets']), 2)

    def test_interruption_after_snapshot_commit_repairs_settings_and_slots(self):
        self.init(4)
        self.live.return_value = allocation(2)
        original_write = gp.write_json

        def interrupted_write(path, payload):
            if path == self.paths.settings:
                raise OSError('interrupted settings mirror')
            return original_write(path, payload)

        with patch.object(gp, 'write_json', side_effect=interrupted_write):
            with self.assertRaisesRegex(OSError, 'interrupted settings mirror'):
                gp.plan_command(self.paths)
        self.assertEqual(gp.load_snapshot(self.paths)['settings']['execution_slot_count'], 2)
        self.assertEqual(read_json(self.paths.settings)['execution_slot_count'], 4)
        plan = gp.plan_command(self.paths)
        self.assertEqual(plan['execution_slot_count'], 2)
        self.assertEqual(read_json(self.paths.settings), gp.load_snapshot(self.paths)['settings'])
        self.assertEqual(len(list(self.paths.slots.glob('slot-[0-9].json'))), 2)
        events = [json.loads(line) for line in self.paths.events.read_text().splitlines()]
        self.assertEqual(sum(event['event'] == 'execution_resources_synced' for event in events), 1)

    def test_an_existing_plan_and_reserved_ticket_keep_their_hashes(self):
        self.init(4)
        plan = gp.plan_command(self.paths)
        reservation = gp.next_command(self.paths, 3)
        before = self.paths.snapshot.read_bytes()
        self.live.return_value = allocation(2)
        self.assertEqual(gp.plan_command(self.paths), plan)
        gp.sync_resources_command(self.paths, allocation(2))
        self.assertEqual(self.paths.snapshot.read_bytes(), before)
        self.assertEqual(read_json(self.paths.slots / 'slot-3.ticket.json'), reservation)
        self.assertEqual(read_json(self.paths.plans / 'round-0001.json'), plan)

    def test_a_saved_unregistered_plan_replays_before_resizing(self):
        self.init(4)
        snapshot = gp.load_snapshot(self.paths)
        plan = campaign.plan(snapshot, self.paths.ledger().view('campaign', snapshot))
        transactions.write(self.paths.root, 'plan', plan['round'],
                           {'base_sequence': snapshot['sequence'], 'plan': plan, 'research_state': None})
        self.live.return_value = allocation(2)
        self.assertEqual(gp.plan_command(self.paths), plan)
        self.assertEqual(gp.load_snapshot(self.paths)['settings']['execution_slot_count'], 4)

    def test_unfinished_slot_work_is_never_removed_by_a_resize(self):
        self.init(4)
        owner = self.paths.slots / 'slot-3.ticket.json'
        write_json(owner, {'run_tag': 'another-run', 'ticket': {'ticket_id': 'other'}})
        before = self.paths.snapshot.read_bytes()
        self.live.return_value = allocation(2)
        with self.assertRaisesRegex(ProtocolError, 'unfinished work'):
            gp.plan_command(self.paths)
        self.assertEqual(self.paths.snapshot.read_bytes(), before)
        self.assertTrue(owner.exists())
        self.assertTrue((self.paths.slots / 'slot-3.json').exists())

    def test_invalid_allocation_never_changes_saved_state(self):
        self.init(4)
        before = self.paths.snapshot.read_bytes()
        self.live.side_effect = execution.ExecutionError('expired allocation')
        with self.assertRaisesRegex(ProtocolError, 'expired allocation'):
            gp.plan_command(self.paths)
        self.assertEqual(self.paths.snapshot.read_bytes(), before)

    def test_offline_plan_uses_saved_settings(self):
        self.init()
        self.assertEqual(gp.plan_command(self.paths)['execution_slot_count'], 4)

    def test_cli_reads_controller_and_syncs_an_existing_campaign(self):
        self.init()
        binary = self.repo / 'bin'
        binary.mkdir()
        stub = binary / 'scontrol'
        stub.write_text('#!/bin/sh\n'
                        f"echo 'JobId=123 UserId=user({os.getuid()}) JobState=RUNNING "
                        "NodeList=gpu01 AllocTRES=cpu=12,mem=32G,gres/gpu=2,gres/gpu:a40=2'\n")
        stub.chmod(0o755)
        env = {**os.environ, 'SLURM_JOB_ID': '123', 'SLURM_GPUS': '4',
               'PATH': str(binary) + os.pathsep + os.environ['PATH']}
        result = subprocess.run([sys.executable, str(Path(gp.__file__)), '--repo', str(self.repo),
                                 'advance', '--run-tag', self.paths.run_tag],
                                env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['status'], 'work')
        self.assertEqual(len(report['work']), 2)
        self.assertEqual(gp.load_snapshot(self.paths)['settings']['execution_slot_count'], 2)
        self.assertIn('sync_resources', [step['step'] for step in report['performed']])


if __name__ == '__main__':
    unittest.main()
