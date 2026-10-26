"""Production handoff regressions, using temporary campaigns and no evaluator."""
import copy
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from src.protocol import graph_policy as gp

from gitpush import node_archive

from server import slot_receipts
from src.protocol.policy_core import ProtocolError, read_json, write_json, canonical_hash
from src.protocol.policy_core import agents, evidence, handoffs
from tests import fixtures
from tests import test_campaign_end_to_end as campaign_fixture
from tests import test_research_process as research_fixture

ROOT = Path(__file__).resolve().parents[1]


class ResearchHandoffTest(unittest.TestCase):
    def setUp(self):
        self.h = campaign_fixture.EndToEndCampaignTest(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.paths = self.h.paths

    def reserve(self, slot=0):
        gp.plan_command(self.paths)
        return gp.next_command(self.paths, slot)

    def bind(self, slot=0, supplied=None):
        r = read_json(self.paths.slots / f'slot-{slot}.ticket.json')
        lineage = gp.load_snapshot(self.paths)['lineages'][r['ticket']['lineage_id']]
        if r['ticket']['kind'] == 'draft' and not lineage.get('method_proposal'):
            # A draft derives its root design from the bound method proposal.
            from tests.test_shared_handoffs import PROPOSAL
            idea = self.h.repo / f'idea-{slot}.json'; write_json(idea, PROPOSAL)
            gp.bind_idea_command(self.paths, r['ticket']['ticket_id'], idea)
        layer = r['ticket'].get('layer_id')
        intent = supplied or fixtures.intent(
            observables=(f'{layer}_entropy' if layer else 'acquisition_entropy',),
            batch_size=r['stage_profile']['suggestion_batch_size'])
        intent['parallel_rationale'] = 'Independent fixture slots test distinct handoffs.'
        path = self.h.repo / f'intent-{slot}.json'; write_json(path, intent)
        gp.bind_intent_command(self.paths, r['ticket']['ticket_id'], path)
        return read_json(self.paths.slots / f'slot-{slot}.ticket.json')

    def stage(self, r, *, source=b'variant = 197\n', status='ok', macro=.5):
        ticket = r['ticket']; wt = self.h.repo / '.worktrees' / f"slot-{ticket['slot']}"
        st = wt / 'runs/staging'; st.mkdir(parents=True, exist_ok=True)
        (wt / 'optimize.py').write_bytes(source); (st / 'requirements.lock').write_bytes(b'lock')
        for seed in ticket['seeds']:
            directory = st / f'seed-{seed}'; directory.mkdir(exist_ok=True)
            write_json(directory / 'summary.json', fixtures.evaluator_summary(seed=seed,
                macro=macro, status=status, batch_size=r['stage_profile']['suggestion_batch_size']))
            (directory / 'run.log').write_text(f'Synthetic seed {seed} log.\n')
            trajectory = directory / 'trajectories/drd2_docking.jsonl'
            trajectory.parent.mkdir(exist_ok=True)
            trajectory.write_text(''.join(json.dumps({'smiles':smiles, 'score':.1*i, 'evaluation':i})+'\n'
                                           for i,smiles in enumerate(fixtures.CITABLE_SMILES,1)))
        return wt, st

    def brief(self, role, slot=0):
        return read_json(Path(gp.brief_command(self.paths, slot, role)['brief']))

    def finish(self, slot=0):
        def local_git(repo, *args):
            if args[:2] == ('worktree','remove'):
                path = Path(args[-1]).resolve()
                self.assertTrue(path.is_relative_to(self.h.repo))
                shutil.rmtree(path)
            return 'fixture-source'
        with patch.object(node_archive, 'git', side_effect=local_git):
            return node_archive._finalize(self.paths, slot)

    def test_bind_refreshes_apply_and_keeps_original_request(self):
        self.reserve()
        before = self.brief('draft'); saved = Path(before['request_path']).read_bytes()
        r = self.bind()
        current = read_json(self.paths.slots / 'slot-0.brief.json')
        self.assertEqual(current['phase'], 'apply')
        self.assertEqual(current['context']['bound_intent'], r['ticket']['research_intent'])
        self.assertEqual(current['intent_hash'], canonical_hash(r['ticket']['research_intent']))
        self.assertNotEqual(current['request_path'], before['request_path'])
        self.assertEqual(Path(before['request_path']).read_bytes(), saved)

    def test_full_bound_method_is_available_to_first_root(self):
        r = self.reserve(); proposal = {
            'method_name':'Fixture method', 'method_thesis':'Research detail. '*150+'KEEP_FINAL_REQUIREMENT',
            'method_tags':{'paradigm':'bayesian-optimization','representation':'selfies','proposal_mechanism':'latent-diffusion'},
            'differentiation':'Distinct proposal construction.', 'first_improvement_direction':'Check allocation under a matched control.'}
        p = self.h.repo / 'idea.json'; write_json(p, proposal)
        gp.bind_idea_command(self.paths, r['ticket']['ticket_id'], p)
        self.assertEqual(self.brief('draft')['focus']['method_proposal'], proposal)

    def test_response_only_reports_reach_analyze_and_assemble(self):
        self.reserve(); r = self.bind(); wt, st = self.stage(r)
        mb = self.brief('molecular'); report = fixtures.molecular_report(mb['context']['node_id'])
        write_json(Path(mb['response_path']), report)
        ab = self.brief('analyze')
        self.assertEqual(ab['context']['molecular_assessment']['node_id'], report['node_id'])
        self.assertEqual(read_json(Path(ab['context']['molecular_report_path'])), report)
        analysis = fixtures.analysis(ab['context']['node_id'])
        write_json(Path(ab['response_path']), analysis)
        gp.assemble_command(self.paths, 0)
        result = read_json(st / 'result.json')
        self.assertEqual(result['analysis'], analysis); self.assertEqual(result['molecular'], report)
        outcome = self.finish()
        replica = read_json(self.paths.root / 'replicas' / outcome['node_id'] / 'seed-0.json')
        self.assertTrue(Path(replica['logs_and_artifacts']).is_dir())
        self.assertFalse(wt.exists())

    def test_legacy_staging_molecular_is_shared_and_conflicting_copies_rejected(self):
        self.reserve(); r = self.bind(); _, st = self.stage(r)
        mb = self.brief('molecular'); report = fixtures.molecular_report(mb['context']['node_id'])
        write_json(st / 'molecular.json', report)
        self.assertEqual(self.brief('analyze')['context']['molecular_assessment']['node_id'], report['node_id'])
        other = {**report, 'headline':'A conflicting report.'}; write_json(Path(mb['response_path']), other)
        with self.assertRaisesRegex(ProtocolError, 'conflicting molecular'):
            self.brief('analyze')
        with self.assertRaisesRegex(ProtocolError, 'conflicting molecular'):
            gp.assemble_command(self.paths, 0)

    def test_record_rejects_wrong_ticket_intent_seeds_and_profile_before_writes(self):
        r0 = self.reserve(); r0 = self.bind(0); r1 = gp.next_command(self.paths, 1); self.bind(1)
        _, st = self.stage(r0); ab = self.brief('analyze')
        write_json(Path(ab['response_path']), fixtures.analysis(ab['context']['node_id']))
        gp.assemble_command(self.paths, 0); original = read_json(st / 'result.json')
        snapshot = self.paths.snapshot.read_bytes()
        with self.assertRaisesRegex(ProtocolError, 'ticket_id'):
            gp.record_command(self.paths, r1['ticket']['ticket_id'], st / 'result.json')
        variants = []
        for field,value in [('lineage_id','L99'),('stage','development'),('parent_node_id','n-ffffffffffff'),
                            ('profile_epoch',99),('run_tag','another')]:
            variants.append({**original,field:value})
        x=copy.deepcopy(original);x['research_intent']['mechanism']='Unbound mechanism.';variants.append(x)
        x=copy.deepcopy(original);x['replicas'].append(copy.deepcopy(x['replicas'][0]));variants.append(x)
        x=copy.deepcopy(original);x['replicas'][0]['resource_receipt']['cpu_cores']+=1;variants.append(x)
        for i, bad in enumerate(variants):
            p=self.h.repo/'bad.json';write_json(p,bad)
            with self.subTest(i=i), self.assertRaises(ProtocolError):
                gp.record_command(self.paths,r0['ticket']['ticket_id'],p)
            self.assertEqual(self.paths.snapshot.read_bytes(),snapshot)
            self.assertFalse(list((self.paths.root/'nodes').glob('*.json')))

    def test_identical_record_retry_does_not_recount_replica(self):
        self.reserve(); r=self.bind();_,st=self.stage(r)
        ab=self.brief('analyze');write_json(Path(ab['response_path']),fixtures.analysis(ab['context']['node_id']))
        outcome=self.finish(); result=self.paths.run/'nodes'/outcome['node_id']/'result.json'
        snapshot=self.paths.snapshot.read_bytes()
        self.assertTrue(gp.record_command(self.paths,r['ticket']['ticket_id'],result)['already_recorded'])
        self.assertEqual(self.paths.snapshot.read_bytes(),snapshot)
        replica=read_json(self.paths.root/'replicas'/outcome['node_id']/'seed-0.json')
        self.assertEqual(replica['attempt'],1)
        bad=read_json(result);bad['source_complexity']+=1;p=self.h.repo/'different.json';write_json(p,bad)
        with self.assertRaises(ProtocolError):gp.record_command(self.paths,r['ticket']['ticket_id'],p)

    def test_record_resumes_after_ledger_write_without_recounting(self):
        self.reserve(); r=self.bind();_,st=self.stage(r)
        ab=self.brief('analyze');write_json(Path(ab['response_path']),fixtures.analysis(ab['context']['node_id']))
        gp.assemble_command(self.paths,0)
        with patch.object(gp,'commit',side_effect=OSError('interrupted commit')):
            with self.assertRaisesRegex(OSError,'interrupted commit'):
                gp.record_command(self.paths,r['ticket']['ticket_id'],st/'result.json')
        result=gp.record_command(self.paths,r['ticket']['ticket_id'],st/'result.json')
        replica=read_json(self.paths.root/'replicas'/result['node_id']/'seed-0.json')
        self.assertEqual(replica['attempt'],1)
        self.assertEqual(gp.load_snapshot(self.paths)['tickets'][r['ticket']['ticket_id']]['status'],'completed')

    def test_late_binding_and_foreign_run_cannot_overwrite_a_slot(self):
        r=self.reserve();oldid=r['ticket']['ticket_id'];self.h.evaluate(0,.4)
        new=gp.next_command(self.paths,0);before=(self.paths.slots/'slot-0.ticket.json').read_bytes()
        p=self.h.repo/'late.json';write_json(p,fixtures.intent(mechanism='A late, different mechanism.'))
        with self.assertRaisesRegex(ProtocolError,'active reserved'):gp.bind_intent_command(self.paths,oldid,p)
        # Replaying the response it already accepted writes nothing either.
        self.assertTrue(gp.bind_intent_command(self.paths,oldid,self.h.repo/'intent.json')['already_bound'])
        self.assertEqual((self.paths.slots/'slot-0.ticket.json').read_bytes(),before)
        self.assertFalse((self.paths.slots/'slot-0.brief.json').exists())
        other=gp.Paths(self.h.repo,'other');settings=self.h.repo/'other.json';write_json(settings,fixtures.settings(run_tag='other'))
        gp.init_command(other,settings)
        with self.assertRaisesRegex(ProtocolError,'another run'):gp.brief_command(other,0,'idea')
        with self.assertRaisesRegex(ProtocolError,'another run'):gp.assemble_command(other,0)
        with self.assertRaisesRegex(ProtocolError,'another run'):slot_receipts.inspect_slot(self.h.repo,'other',0)
        self.assertEqual((self.paths.slots/'slot-0.ticket.json').read_bytes(),before)

    def test_replication_focus_and_digest_both_use_current_ticket_seeds(self):
        self.h.run_rounds(2);gp.plan_command(self.paths);r=gp.next_command(self.paths,0)
        self.assertEqual(r['ticket']['kind'],'replication')
        self.stage(r,source=self.h.sources[r['ticket']['node_id']])
        ab=self.brief('analyze');mb=self.brief('molecular')
        expected={f'seed-{s}' for s in r['ticket']['seeds']}
        self.assertEqual({Path(p).name for p in ab['focus']['artifacts']['this_node_evaluations']},expected)
        self.assertTrue(all('/staging/' in p for p in ab['focus']['artifacts']['this_node_evaluations']))
        self.assertEqual(set(mb['context']['molecular_digest']['tasks'][0]['seeds']),{str(s) for s in r['ticket']['seeds']})
        self.assertEqual(set(mb['focus']['artifacts']['this_node_trajectories']),set(mb['context']['citation_trajectory_paths']))

    def test_recovery_selects_accepted_attempt_and_preserves_first_archive(self):
        self.reserve();r=self.bind();wt,st=self.stage(r,status='retryable')
        source=(wt/'optimize.py').read_bytes();first=self.finish();nid=first['node_id'];self.h.sources[nid]=source
        original=(self.paths.run/'nodes'/nid/'seed-0/summary.json').read_bytes()
        while any(t['status']=='pending' for t in gp.load_snapshot(self.paths)['tickets'].values()):
            gp.next_command(self.paths,0);self.h.evaluate(0,.4)
        self.h.settle(gp.close_round_command);gp.plan_command(self.paths);r=gp.next_command(self.paths,0)
        while r['ticket']['kind']!='recovery':
            self.h.evaluate(0,.4);r=gp.next_command(self.paths,0)
        r=self.bind();self.stage(r,source=source,macro=.6)
        ab=self.brief('analyze');write_json(Path(ab['response_path']),fixtures.analysis(nid))
        self.finish()
        entries=gp._seed_artifacts(self.paths,nid,[])
        self.assertEqual(read_json(Path(entries[0]['summary']))['status'],'ok')
        self.assertIn('/attempts/',entries[0]['summary'])
        self.assertTrue(all('/attempts/' in p for p in gp._trajectory_files(self.paths,nid)))
        self.assertEqual((self.paths.run/'nodes'/nid/'seed-0/summary.json').read_bytes(),original)
        self.assertEqual(read_json(self.paths.root/'replicas'/nid/'seed-0.json')['attempt'],2)

    def test_timeout_without_summary_is_recordable_with_unknown_consumption(self):
        self.reserve();r=self.bind();_,st=self.stage(r)
        (st/'seed-0/summary.json').unlink()
        receipt=slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,exit_code=124)
        self.assertEqual(receipt['status'],'retryable')
        self.assertEqual(slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,exit_code=124),receipt)
        gp.assemble_command(self.paths,0);raw=read_json(st/'result.json')['replicas'][0]
        self.assertIsNone(raw['macro_score']);self.assertNotIn('total_calls',raw['oracle_receipt'])
        outcome=self.finish()
        self.assertEqual(outcome['execution_status'],'retryable')
        self.assertEqual(gp.load_snapshot(self.paths)['tickets'][r['ticket']['ticket_id']]['status'],'failed')
        self.assertTrue((self.paths.run/'nodes'/outcome['node_id']/'seed-0/execution.json').is_file())

    def test_failure_receipt_cannot_be_reused_for_other_ticket_or_seed(self):
        self.reserve();r=self.bind();_,st=self.stage(r);(st/'seed-0/summary.json').unlink()
        slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,exit_code=137)
        p=st/'seed-0/execution.json';receipt=read_json(p);receipt['ticket_id']='foreign';write_json(p,receipt)
        with self.assertRaisesRegex(ProtocolError,'different ticket'):gp.assemble_command(self.paths,0)
        with self.assertRaisesRegex(ProtocolError,'earlier slot ticket'):
            slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,exit_code=137,ticket_id='foreign')

    def test_truncated_summary_is_a_failed_replica_not_a_score(self):
        self.reserve();r=self.bind();_,st=self.stage(r)
        (st/'seed-0/summary.json').write_text('{"status":')
        slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,exit_code=124)
        self.assertFalse(self.brief('analyze')['context']['comparison']['child_complete'])
        gp.assemble_command(self.paths,0)
        replica=read_json(st/'result.json')['replicas'][0]
        self.assertEqual(replica['execution_status'],'retryable')
        self.assertIsNone(replica['macro_score'])
        self.assertNotIn('total_calls',replica['oracle_receipt'])

    def test_exit_and_identity_receipts_also_apply_to_valid_summaries(self):
        self.reserve();r=self.bind();_,st=self.stage(r)
        slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,exit_code=137)
        comparison=self.brief('analyze')['context']['comparison']
        self.assertEqual(comparison['child_seeds'],[])
        self.assertIsNone(comparison['child_mean'])
        gp.assemble_command(self.paths,0)
        self.assertEqual(read_json(st/'result.json')['replicas'][0]['execution_status'],'retryable')
        path=st/'seed-0/execution.json';raw=read_json(path);raw['ticket_id']='foreign';write_json(path,raw)
        with self.assertRaisesRegex(ProtocolError,'different ticket'):gp.assemble_command(self.paths,0)

    def test_intent_is_required_before_run_and_cannot_change_after_execution(self):
        self.reserve()
        with self.assertRaisesRegex(ProtocolError,'bind the Research Intent'):
            slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,ready=True)
        r=self.bind();self.stage(r)
        slot_receipts.inspect_slot(self.h.repo,'campaign',0,seed=0,ready=True)
        changed=copy.deepcopy(r['ticket']['research_intent']);changed['mechanism']='A retrospective mechanism change.'
        with self.assertRaisesRegex(ProtocolError,'after evaluation evidence'):
            self.bind(supplied=changed)

    def test_legacy_slot_cannot_be_claimed_by_another_run(self):
        r=self.reserve();r.pop('run_tag');write_json(self.paths.slots/'slot-0.ticket.json',r)
        other=gp.Paths(self.h.repo,'other');path=self.h.repo/'other.json';write_json(path,fixtures.settings(run_tag='other'))
        gp.init_command(other,path);gp.plan_command(other)
        with self.assertRaisesRegex(ProtocolError,'another run'):gp.next_command(other,0)

    def test_blueprint_setup_and_completion_leave_no_worktree(self):
        self.h.run_rounds(3);self.h.settle(gp.plan_command);r=gp.next_command(self.paths,0)
        self.assertEqual(r['ticket']['kind'],'blueprint')
        subprocess.run(['git','init','-q',str(self.h.repo)],check=True,capture_output=True)
        script=self.h.repo/'server/slot_receipts.py';script.parent.mkdir()
        script.write_text('import sys\nsys.path.insert(0,'+repr(str(ROOT))+')\n'
                          'from server.slot_receipts import main\n'
                          'sys.argv.extend(["--repo",'+repr(str(self.h.repo))+'])\nmain()\n')
        evaluator=self.h.repo/'.evaluator-venv/bin/python'
        evaluator.parent.mkdir(parents=True)
        evaluator.symlink_to(sys.executable)
        done=subprocess.run(['bash',str(ROOT/'server/slot_setup.sh'),'0','campaign'],cwd=self.h.repo,text=True,capture_output=True)
        self.assertEqual(done.returncode,0,done.stderr)
        wt=self.h.repo/'.worktrees/slot-0';self.assertFalse(wt.exists())
        wt.mkdir(parents=True)  # A pre-fix setup worktree also has a cleanup path.
        (wt/'optimize.py').write_text('old Blueprint setup\n')
        self.h.evaluate(0,.5)
        self.assertFalse(wt.exists());self.assertFalse((self.paths.slots/'slot-0.ticket.json').exists())
        gp.next_command(self.paths,0)

    def test_blueprint_retry_recovers_after_cleanup_before_commit(self):
        self.h.run_rounds(3);self.h.settle(gp.plan_command);r=gp.next_command(self.paths,0)
        self.assertEqual(r['ticket']['kind'],'blueprint')
        wt=self.h.repo/'.worktrees/slot-0';wt.mkdir(parents=True)
        path=self.h.repo/'blueprint.json';write_json(path,fixtures.blueprint(r['ticket']['lineage_id']))
        with patch.object(gp,'commit',side_effect=OSError('interrupted Blueprint commit')):
            with self.assertRaisesRegex(OSError,'interrupted Blueprint'):
                gp.bind_blueprint_command(self.paths,r['ticket']['ticket_id'],path)
        self.assertFalse(wt.exists())
        with self.assertRaisesRegex(ProtocolError,'interrupted Blueprint'):gp.next_command(self.paths,0)
        result=gp.bind_blueprint_command(self.paths,r['ticket']['ticket_id'],path)
        self.assertEqual(result['blueprint_version'],1)
        self.assertTrue(gp.bind_blueprint_command(self.paths,r['ticket']['ticket_id'],path)['already_bound'])
        new=gp.next_command(self.paths,0)
        gp.bind_blueprint_command(self.paths,r['ticket']['ticket_id'],path)
        self.assertEqual(read_json(self.paths.slots/'slot-0.ticket.json'),new)

    def test_optional_search_field_is_optional_in_both_validators(self):
        payload=self.h.depth_policy('n-000000000001');payload.pop('curate_findings_used')
        agents.validate('search_policy',payload,{'evidence_view':{'nodes':{'n-000000000001':{}},'clusters':{'c-fixture':{}}}})

    def test_empty_digest_rejects_unsupported_chemistry(self):
        with self.assertRaisesRegex(ProtocolError,'digest does not cover'):
            agents.validate('molecular',fixtures.molecular_report('n-000000000001'),
                {'node_id':'n-000000000001','molecular_digest':{'tasks':[]},'task_ids':fixtures.TASKS})

    def test_backfill_accepts_a_molecule_from_its_trusted_full_trajectory(self):
        self.h.run_rounds(1);nid=next(iter(self.h.sources));node=self.paths.run/'nodes'/nid
        trajectory=node/'seed-0/trajectories/drd2_docking.jsonl';trajectory.parent.mkdir()
        trajectory.write_text(''.join(json.dumps({'smiles':'C'*i,'score':i/100,'evaluation':i})+'\n' for i in range(1,41)))
        gp.backfill_brief_command(self.paths,nid)
        req=read_json(self.paths.root/'backfill'/f'{nid}.request.json')
        report=fixtures.molecular_report(nid);report['per_task'][0]['cited_smiles']=['C'*20]
        write_json(Path(req['response_path']),{'molecular':report})
        self.assertEqual(gp.backfill_apply_command(self.paths,nid)['count'],1)

    def test_current_curate_report_reaches_same_round_selector(self):
        seen=[];ordinary=self.h.decide
        def decide(role,context):
            if role=='anchor_selector':seen.append(context.get('current_curate_report'))
            result=ordinary(role,context)
            if role=='curate':result['open_questions']=['CURRENT_ROUND_QUESTION']
            return result
        self.h.decide=decide;self.h.run_rounds(5)
        self.assertTrue(seen)
        self.assertTrue(all('CURRENT_ROUND_QUESTION' in r['open_questions'] for r in seen))

    def test_unknown_consumption_does_not_refund_research_budget(self):
        h=research_fixture.ResearchProcessTest();h.setUp();self.addCleanup(h.doCleanups);h.start()
        h.store.admit([h.ticket()],oracle_per_ticket=300)
        state=h.store.absorb({'t1':{'status':'failed','node_id':'n-aaaaaaaaaaaa','seeds':[0]}},
            {'n-aaaaaaaaaaaa':{'oracle_usage':0}},
            {'n-aaaaaaaaaaaa':{'0':{'oracle_receipt':{'compliant':False},'accepted_ticket_id':'t1'}}})
        self.assertEqual(state['account']['oracle_spent'],300)
        self.assertEqual(state['account']['oracle_reserved'],0)
