#!/usr/bin/env python3
"""Audit probes only. All campaign writes target a new directory under /tmp.
No candidate, evaluator, GPU, oracle, package manager, real git operation, or publication launcher runs.
"""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import traceback

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(tempfile.mkdtemp(prefix='spiral-handoff-probes-', dir='/tmp'))
sys.path.insert(0, str(ROOT))
from scripts import graph_policy as gp, node_archive
from unittest.mock import patch
from scripts.policy_core import agents, campaign, catalog, contexts, evidence, execution, read_json, write_json, validate_payload
from tests import fixtures
from tests.test_campaign_end_to_end import EndToEndCampaignTest
from tests.test_research_campaign_integration import ManagedCampaignTest

RESULTS = {}
BRIEFS = {}

def case(name):
    def decorate(fn):
        try:
            RESULTS[name] = {'status': 'verified', **fn()}
        except Exception as exc:
            RESULTS[name] = {'status': 'probe_error', 'error': repr(exc), 'traceback': traceback.format_exc()}
        print(name, json.dumps(RESULTS[name], ensure_ascii=False), flush=True)
        write_json(OUT/'results.json', RESULTS)
        return fn
    return decorate

def harness(label):
    h = EndToEndCampaignTest()
    h.repo = OUT/label
    h.repo.mkdir()
    h.paths = gp.Paths(h.repo, 'campaign')
    write_json(h.repo/'settings.json', fixtures.settings(run_tag='campaign'))
    gp.init_command(h.paths, h.repo/'settings.json')
    h.sources, h.serial = {}, 0
    h.answer_requests = lambda: serve_requests(h)
    for name in ['contract.md', 'agent_contracts/research_agents.md']:
        dst=h.repo/name; dst.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(ROOT/name,dst)
    return h

def serve_requests(h):
    served=0
    for folder in [h.paths.root/'requests', h.paths.root/'catalog/reviews/requests']:
        for path in sorted(folder.glob('*.json')):
            request=read_json(path)
            if request.get('role') not in {'search_policy','curate','anchor_selector','catalog_review'}:
                continue
            target=Path(request['response_path'])
            if not target.is_file():
                write_json(target,h.decide(request['role'],request['context']));served+=1
    return served

def bind(h, slot=0):
    ticket=read_json(h.paths.slots/f'slot-{slot}.ticket.json')['ticket']
    ip=h.repo/f'intent-{slot}.json'
    layer=ticket.get('layer_id')
    intent=fixtures.intent(mechanism=f'repair allocation for audit slot {slot}',
        observables=(f'{layer}_entropy' if layer else 'acquisition_entropy',),
        batch_size=read_json(h.paths.slots/f'slot-{slot}.ticket.json')['stage_profile']['suggestion_batch_size'])
    intent['parallel_rationale']='Fixture interventions have distinct slot labels for handoff testing.'
    write_json(ip,intent)
    gp.bind_intent_command(h.paths,ticket['ticket_id'],ip)
    return read_json(h.paths.slots/f'slot-{slot}.ticket.json')

def staging(h,reservation,source=b'variant = 77\n',smiles=None,macro=.5):
    t=reservation['ticket']; slot=t['slot']; wt=h.repo/'.worktrees'/f'slot-{slot}'
    stage=wt/'runs/staging'; stage.mkdir(parents=True,exist_ok=True)
    (wt/'optimize.py').write_bytes(source); (stage/'requirements.lock').write_bytes(b'lock')
    for seed in t['seeds']:
        d=stage/f'seed-{seed}'; d.mkdir(exist_ok=True)
        write_json(d/'summary.json',fixtures.summary(seed=seed,macro=macro,batch_size=reservation['stage_profile']['suggestion_batch_size']))
        (d/'run.log').write_text(f'fixture seed {seed}\n')
        traj=d/'trajectories/drd2_docking.jsonl'; traj.parent.mkdir(exist_ok=True)
        traj.write_text(''.join(json.dumps({'smiles':s,'score':.01*i,'evaluation':i,'source':'optimizer'})+'\n'
                                for i,s in enumerate(smiles or fixtures.CITABLE_SMILES,1)))
    return wt,stage

def brief(h,role,slot=0,label=None):
    p=gp.brief_command(h.paths,slot,role)
    b=read_json(Path(p['brief']))
    label=label or role
    BRIEFS[label]={'role':role,'ticket_kind':b['ticket']['kind'],'stage':b['ticket']['stage'],
       'context_keys':sorted(b['context']),'focus_keys':sorted(b['focus']),
       'artifact_keys':sorted(b['focus']['artifacts']), 'response_path':b['response_path']}
    write_json(OUT/'brief-samples'/f'{label}.json',b)
    return b

def local_finalize(h):
    def git_stub(repo,*args):
        if args[:2]==('worktree','remove'):
            path=Path(args[-1]).resolve()
            assert path.is_relative_to(h.repo.resolve())
            shutil.rmtree(path)
            return ''
        if args==('hash-object','optimize.py') or args==('rev-parse','HEAD:optimize.py'):
            return 'fixture-blob'
        return 'fixture-source'
    with patch.object(node_archive,'git',side_effect=git_stub):
        return node_archive._finalize(h.paths,0)

@case('R01_bound_intent_refresh')
def _():
    h=harness('intent-refresh');gp.plan_command(h.paths);gp.next_command(h.paths,0)
    before=brief(h,'draft',label='draft-plan-root')
    reservation=bind(h)
    after_without_refresh=read_json(h.paths.slots/'slot-0.brief.json')
    refreshed=brief(h,'draft',label='draft-apply-refreshed')
    assert 'bound_intent' not in after_without_refresh['context']
    assert reservation['ticket']['research_intent']==refreshed['context']['bound_intent']
    assert before==after_without_refresh
    return {'old_brief_unchanged':True,'old_brief_has_bound_intent':False,
        'reservation_has_intent':True,'explicit_rebrief_repairs_it':True}

@case('R02_postrun_output_locations')
def _():
    h=harness('outputs');gp.plan_command(h.paths);gp.next_command(h.paths,0);r=bind(h)
    wt,s=staging(h,r)
    mb=brief(h,'molecular',label='molecular-root')
    mr=fixtures.molecular_report(mb['context']['node_id'],headline='STAGING REPORT')
    write_json(s/'molecular.json',mr)
    ab=brief(h,'analyze',label='analyze-root-staging-molecular')
    assert ab['context']['molecular_assessment'] is None
    mr2=copy.deepcopy(mr);mr2['headline']='RESPONSE REPORT'
    write_json(Path(mb['response_path']),mr2)
    ab2=brief(h,'analyze',label='analyze-root-response-molecular')
    write_json(Path(ab2['response_path']),fixtures.analysis(ab2['context']['node_id']))
    gp.assemble_command(h.paths,0);assembled=read_json(s/'result.json')
    assert assembled['analysis'] is None
    assert ab2['context']['molecular_assessment']['headline']=='RESPONSE REPORT'
    assert assembled['molecular']['headline']=='STAGING REPORT'
    try: gp.record_command(h.paths,r['ticket']['ticket_id'],s/'result.json')
    except Exception as exc: rejected=str(exc)
    else: raise AssertionError('Expected missing-analysis rejection')
    return {'analyze_reads_staging_molecular':False,'analyze_reads_response_molecular':True,
        'assemble_reads_analyze_response':False,'record_rejection':rejected,
        'molecular_disagreement':{'shown_to_analyze':'RESPONSE REPORT','recorded':'STAGING REPORT'},
        'analyze_evidence_keys':list(ab2['context']['evidence_view']),
        'analyze_development_blueprint_present': 'blueprint' in ab2['context']}

@case('R03_record_wrong_ticket_and_intent')
def _():
    h=harness('wrong-record');gp.plan_command(h.paths)
    gp.next_command(h.paths,0);r0=bind(h,0)
    gp.next_command(h.paths,1);r1=bind(h,1)
    wt,s=staging(h,r0)
    nid=evidence.node_id_for(evidence.compute_code_hash((wt/'optimize.py').read_bytes(),b'lock'))
    write_json(s/'analysis.json',fixtures.analysis(nid));gp.assemble_command(h.paths,0)
    payload=read_json(s/'result.json')
    gp.record_command(h.paths,r1['ticket']['ticket_id'],s/'result.json')
    snap=gp.load_snapshot(h.paths);t=snap['tickets'][r1['ticket']['ticket_id']]
    node=read_json(h.paths.root/'nodes'/f'{nid}.json')
    assert t['status']=='completed' and t['lineage_id']!=node['lineage_id']
    assert node['research_intent']!=r1['ticket']['research_intent']
    return {'result_ticket':payload['ticket_id'],'command_ticket':t['ticket_id'],
        'result_lineage':node['lineage_id'],'completed_ticket_lineage':t['lineage_id'],
        'wrong_intent_accepted':True,'status': 'verified'}

@case('R04_slot_reuse_and_foreign_run')
def _():
    h=harness('slot-reuse');gp.plan_command(h.paths);gp.next_command(h.paths,0)
    old=brief(h,'draft',label='old-slot-brief');oldid=old['ticket']['ticket_id']
    h.evaluate(0,.4)
    gp.next_command(h.paths,0)
    new=read_json(h.paths.slots/'slot-0.ticket.json')['ticket']
    assert read_json(h.paths.slots/'slot-0.brief.json')['ticket']['ticket_id']==oldid!=new['ticket_id']
    ip=h.repo/'late-intent.json';write_json(ip,fixtures.intent())
    gp.bind_intent_command(h.paths,oldid,ip)
    after=read_json(h.paths.slots/'slot-0.ticket.json')['ticket']['ticket_id']
    snap=gp.load_snapshot(h.paths)
    assert after==oldid and snap['slot_reservations']['0']==new['ticket_id']
    other=gp.Paths(h.repo,'other');write_json(h.repo/'other-settings.json',fixtures.settings(run_tag='other'))
    gp.init_command(other,h.repo/'other-settings.json')
    foreign=read_json(Path(gp.brief_command(other,0,'idea')['brief']))
    assert '/runs/other/' in foreign['response_path']
    return {'stale_brief_after_next':True,'late_binding_overwrites_reused_slot':True,
        'slot_reservation_disagrees_with_snapshot':True,'foreign_run_brief_accepted':True,
        'foreign_ticket_exists_in_target_snapshot':foreign['ticket']['ticket_id'] in gp.load_snapshot(other)['tickets']}

@case('R05_replication_material_and_shell_publication')
def _():
    h=harness('replication');h.run_rounds(2)
    oldsnap=gp.load_snapshot(h.paths)
    plan=gp.plan_command(h.paths);r=gp.next_command(h.paths,0);t=r['ticket']
    assert t['kind']=='replication'
    nid=t['node_id'];nd=h.paths.run/'nodes'/nid
    original=next(x for x in oldsnap['tickets'].values() if x.get('node_id')==nid)
    source=h.sources[nid];wt,s=staging(h,r,source=source,smiles=['CCO','CCN'],macro=.8)
    (nd/'requirements.lock').write_bytes(b'lock')
    (nd/'seed-0/trajectories').mkdir(exist_ok=True)
    (nd/'seed-0/trajectories/drd2_docking.jsonl').write_text(json.dumps({'smiles':'N','score':.2,'evaluation':1})+'\n')
    ab=brief(h,'analyze',label='analyze-replication')
    mb=brief(h,'molecular',label='molecular-replication')
    assert all('/nodes/' in x for x in ab['focus']['artifacts']['this_node_evaluations'])
    focusseeds=[Path(x).name for x in ab['focus']['artifacts']['this_node_evaluations']]
    digestseeds=mb['context']['molecular_digest']['tasks'][0]['seeds']
    assert focusseeds==['seed-0'] and set(digestseeds)=={'1','2'}
    intent=read_json(h.paths.root/'nodes'/f'{nid}.json')['research_intent']
    oldresult=execution.completed_result(original,source=source,dependency_lock=b'lock',research_intent=intent,
        replicas=[execution.replica_from_summary(read_json(nd/'seed-0/summary.json'),seed=0,slot=0,gpu_id=0,
            profile=r['stage_profile'])],analysis=fixtures.analysis(nid))
    write_json(nd/'result.json',oldresult)
    write_json(s/'analysis.json',fixtures.analysis(nid))
    # Exercise the current local finalizer with only Git replaced. Use _finalize
    # so the external publication launcher is never called by this audit.
    finish=local_finalize(h)
    after=gp.load_snapshot(h.paths)['tickets'][t['ticket_id']]
    seeds=read_json(h.paths.root/'nodes'/f'{nid}.json')['evaluations']
    assert seeds==[0,1,2] and after['completed_seeds']==[1,2] and not wt.exists()
    assert (nd/'attempts'/t['ticket_id']/'result.json').is_file()
    return {'ticket_seeds':t['seeds'],'focus_seeds':focusseeds,'digest_seeds':digestseeds,
        'old_publication_defect_fixed':True,'recorded_seeds':seeds,
        'ticket_completed_seeds':after['completed_seeds'],'ticket_status':after['status'],
        'new_staging_deleted':not wt.exists(),'published_seed1_exists':(nd/'seed-1').exists(),
        'attempt_result_exists':True}

@case('R06_failed_seed_without_summary')
def _():
    h=harness('failed');gp.plan_command(h.paths);gp.next_command(h.paths,0);r=bind(h)
    wt,s=staging(h,r);(s/'seed-0/summary.json').unlink()
    (s/'seed-0/parsed.env').write_text('status=retryable\nseed=0\nexit=124\n')
    (s/'seed-0/run.log').write_text('fixture: killed before summary publication\n')
    ab=brief(h,'analyze',label='analyze-no-summary')
    try:gp.assemble_command(h.paths,0)
    except Exception as exc: message=str(exc)
    else:raise AssertionError('Expected no-summary failure')
    return {'parsed_status':'retryable','assemble_error':message,
        'partial_molecules_exist':True,'ticket_still_running':gp.load_snapshot(h.paths)['tickets'][r['ticket']['ticket_id']]['status']}

@case('R07_optional_schema_field')
def _():
    h=harness('schema');payload=h.depth_policy('n-000000000001')
    payload.pop('curate_findings_used')
    validate_payload('search_policy',payload)
    try:agents.validate('search_policy',payload,{'evidence_view':{'nodes':{'n-000000000001':{}},'clusters':{'c-fixture':{}}}})
    except KeyError as exc:return {'schema_accepts':True,'consumer_error':repr(exc)}
    raise AssertionError('Expected missing optional key error')

@case('R08_stage_role_mapping_and_curate_handoff')
def _():
    h=harness('global');h.run_rounds(3)
    plan=h.settle(gp.plan_command)
    for i,t in enumerate(plan['tickets']):
        r=gp.next_command(h.paths,i%2)
        brief(h,'blueprint',i%2,label='blueprint-development')
        h.evaluate(i%2,.5)
    h.settle(gp.close_round_command)
    store=catalog.CatalogStore(h.paths.root);store.publish(store.stage(store.build()))
    m=ManagedCampaignTest();m.h=h;m.original_decide=h.decide
    managed_decide=m.decide
    sentinel='THIS_ROUND_CURATE_HANDOFF_SENTINEL'
    def decide(role,context):
        p=managed_decide(role,context)
        if role=='curate':
            p['lessons']=[{'statement':sentinel,'source_node_ids':[o['node_id'] for o in context['new_observations']],
                'conditions':['frozen fixture conditions'],'status':'open'}]
        return p
    h.decide=decide;h.answer_requests=lambda: serve_requests(h)
    plan=h.settle(gp.plan_command)
    for i,t in enumerate(plan['tickets']):
        gp.next_command(h.paths,i%2)
        if i==0:
            b=brief(h,'improve',i%2,label='improve-development')
            # A post-run Analyze brief receives scope through focus, but not context.blueprint.
            r=bind(h,i%2); wt,s=staging(h,r)
            ab=brief(h,'analyze',i%2,label='analyze-development')
            assert ab['focus']['active_layer'] is not None
            assert 'blueprint' not in ab['context']
        h.evaluate(i%2,.55)
    h.settle(gp.close_round_command)
    requests=[read_json(p) for p in (h.paths.root/'requests').glob('anchor_selector-*.json')]
    last=[q for q in requests if q['context']['catalog']['version']]
    assert last and all(sentinel not in json.dumps(q['context']) for q in last)
    assert sentinel in json.dumps(store.current()['handoffs'])
    for role in ['curate','anchor_selector']:
        req=next(read_json(p) for p in (h.paths.root/'requests').glob(role+'-*.json')
                 if read_json(p)['context'].get('catalog',{}).get('version'))
        write_json(OUT/'request-samples'/f'{role}.json',req)
    for p in (h.paths.root/'catalog/reviews/requests').glob('*.json'):
        write_json(OUT/'request-samples'/'catalog_review.json',read_json(p));break
    return {'current_curate_reaches_selector':False,'handoff_published_after_selector':True,
        'development_analyze_has_context_blueprint':False,'development_analyze_has_focus_layer':True}

@case('R09_deep_baseline_context')
def _():
    h=harness('deep');h.run_rounds(12,until='awaiting_human_selection')
    store=catalog.CatalogStore(h.paths.root);store.publish(store.stage(store.build()))
    m=ManagedCampaignTest();m.h=h;m.original_decide=h.decide;h.decide=m.decide;h.answer_requests=lambda: serve_requests(h)
    lineage=gp.dossiers_command(h.paths)['dossiers'][0]
    action=h.repo/'human.json';write_json(action,{'action':'select_lineage','selected_lineage':lineage,'selection_rationale':'AUDIT_ONLY_DO_NOT_DISCLOSE'})
    gp.human_command(h.paths,action)
    h.settle(gp.plan_command);r=gp.next_command(h.paths,0);t=r['ticket']
    assert t['kind']=='baseline'
    wt,s=staging(h,r,source=h.sources[t['parent_node_id']])
    b=brief(h,'analyze',label='analyze-baseline')
    assert b['context']['research_intent'] and b['context']['comparison']['baseline_type']=='same_code_profile_baseline'
    assert b['focus']['active_layer'] is None and 'blueprint' not in b['context']
    h.evaluate(0,.6);h.settle(gp.close_round_command)
    plan=h.settle(gp.plan_command);r=gp.next_command(h.paths,0)
    b=brief(h,'improve',label='improve-deep')
    assert b['context']['blueprint'] is None and b['focus']['active_layer'] is None
    assert 'AUDIT_ONLY_DO_NOT_DISCLOSE' not in json.dumps(b)
    for p in (h.paths.root/'requests').glob('search_policy-*.json'):
        write_json(OUT/'request-samples'/'search_policy.json',read_json(p));break
    return {'baseline_inherits_intent':True,'baseline_comparison_is_explicit':True,
        'deep_has_no_blueprint_or_layer':True,'deep_has_research_state':bool(b['context'].get('research_state')),
        'human_selection_rationale_absent':True,'task_research':b['context']['task_research']}

@case('R10_empty_digest_citations')
def _():
    report=fixtures.molecular_report('n-000000000001')
    report['per_task'][0]['cited_smiles']=['NOT_IN_ANY_TRAJECTORY']
    agents.validate('molecular',report,{'node_id':'n-000000000001','task_ids':list(fixtures.TASKS),
         'molecular_digest':{'tasks':[],'tasks_without_trajectories':list(fixtures.TASKS)}})
    return {'empty_digest_accepts_uncited_molecules':True}

@case('R11_idea_to_draft_long_method')
def _():
    h=harness('idea');gp.plan_command(h.paths);gp.next_command(h.paths,0)
    ib=brief(h,'idea',label='idea-discovery')
    proposal={'method_name':'Audit fixture generator',
        'method_thesis':'A de novo generator with a precisely defined update. '*30+'ESSENTIAL_TAIL_REQUIREMENT',
        'method_tags':{'paradigm':'bayesian-optimization','representation':'selfies','proposal_mechanism':'latent-diffusion'},
        'differentiation':'Distinct fixture method for context transport only.',
        'first_improvement_direction':'Measure calibration before changing acquisition.'}
    ip=h.repo/'manually-supplied-idea.json';write_json(ip,proposal)
    gp.bind_idea_command(h.paths,ib['ticket']['ticket_id'],ip)
    db=brief(h,'draft',label='draft-with-bound-method')
    assert 'ESSENTIAL_TAIL_REQUIREMENT' not in json.dumps(db)
    assert db['focus']['parent'] is None
    assert db['context']['evidence_index']['known_node_ids']==[]
    return {'bound_proposal_length':len(proposal['method_thesis']),
        'brief_proposal_length':len(db['focus']['method_proposal']['method_thesis']),
        'tail_requirement_missing':True,'known_nodes':[],
        'proposal_input_path_in_brief':str(ip) in json.dumps(db),
        'snapshot_path_in_brief':str(h.paths.snapshot) in json.dumps(db)}

@case('R12_recovery_debug_context')
def _():
    h=harness('recovery');gp.plan_command(h.paths);gp.next_command(h.paths,0);r=bind(h)
    wt,s=staging(h,r);summary=read_json(s/'seed-0/summary.json');summary['status']='buggy'
    write_json(s/'seed-0/summary.json',summary)
    result=gp.assemble_command(h.paths,0);nid=result['node_id']
    nd=h.paths.run/'nodes'/nid;shutil.copytree(s,nd);shutil.copyfile(wt/'optimize.py',nd/'optimize.py')
    gp.record_command(h.paths,r['ticket']['ticket_id'],s/'result.json')
    h.sources[nid]=(wt/'optimize.py').read_bytes()
    while any(t['status']=='pending' for t in gp.load_snapshot(h.paths)['tickets'].values()):
        gp.next_command(h.paths,0);h.evaluate(0,.4)
    h.settle(gp.close_round_command)
    plan=gp.plan_command(h.paths);rr=gp.next_command(h.paths,0)
    while rr['ticket']['kind']!='recovery':
        h.evaluate(0,.4)
        rr=gp.next_command(h.paths,0)
    b=brief(h,'debug',label='debug-recovery')
    assert b['context']['parent_intent']
    assert Path(b['focus']['artifacts']['parent_evaluations'][0]['run']).is_file()
    return {'failed_summary_can_record':True,'recovery_parent':rr['ticket']['parent_node_id'],
        'full_parent_intent_present':True,'parent_logs_reachable':True,
        'blueprint_is_null':b['context']['blueprint'] is None}

def shell_environment(h):
    (h.repo/'scripts').mkdir(exist_ok=True)
    (h.repo/'scripts/graph_policy.py').write_text(
        'import sys\nsys.path.insert(0,'+repr(str(ROOT))+')\nfrom scripts.graph_policy import main\n'
        'raise SystemExit(main(["--repo",'+repr(str(h.repo))+']+sys.argv[1:]))\n')
    binpath=h.repo/'audit-bin';binpath.mkdir(exist_ok=True)
    git=binpath/'git'
    git.write_text('#!'+sys.executable+'\nimport os,sys,shutil\nfrom pathlib import Path\na=sys.argv[1:]\n'
       'if a==["rev-parse","--show-toplevel"]: print(os.environ["AUDIT_REPO"])\n'
       'elif a[:2]==["worktree","remove"]: shutil.rmtree(Path(os.environ["AUDIT_REPO"])/a[-1])\n'
       'elif "rev-parse" in a: print("fixture-source")\n'
       'elif "symbolic-ref" in a: print("fixture-branch")\n')
    git.chmod(0o755)
    uv=binpath/'uv';uv.write_text('#!/bin/sh\nexit 99\n');uv.chmod(0o755)
    return {**os.environ,'PATH':str(binpath)+':'+os.environ['PATH'],'AUDIT_REPO':str(h.repo),'PYTHONDONTWRITEBYTECODE':'1'}

@case('R13_blueprint_slot_cleanup')
def _():
    h=harness('blueprint-cleanup');h.run_rounds(3);h.settle(gp.plan_command)
    r=gp.next_command(h.paths,0);assert r['ticket']['kind']=='blueprint'
    wt,s=staging(h,r,source=h.sources[r['ticket']['parent_node_id']])
    h.evaluate(0,.5)
    completed=gp.load_snapshot(h.paths)['tickets'][r['ticket']['ticket_id']]['status']
    gp.next_command(h.paths,0)
    done=subprocess.run(['bash',str(ROOT/'scripts/slot_setup.sh'),'0','campaign'],
        cwd=h.repo,env=shell_environment(h),capture_output=True,text=True)
    assert completed=='completed' and wt.is_dir() and 'occupied slot 0' in done.stderr
    return {'bound_blueprint_completed':True,'worktree_left':True,
        'next_setup_exit':done.returncode,'next_setup_error':done.stderr.strip()}

@case('R14_published_replica_paths')
def _():
    h=harness('published-paths');gp.plan_command(h.paths);gp.next_command(h.paths,0);r=bind(h)
    wt,s=staging(h,r)
    nid=evidence.node_id_for(evidence.compute_code_hash((wt/'optimize.py').read_bytes(),b'lock'))
    write_json(s/'analysis.json',fixtures.analysis(nid))
    local_finalize(h)
    replica=read_json(h.paths.root/'replicas'/nid/'seed-0.json')
    pointed=Path(replica['logs_and_artifacts'])
    assert not pointed.exists() and (h.paths.run/'nodes'/nid/'seed-0/run.log').is_file()
    return {'persisted_path':str(pointed),'persisted_path_exists':False,
        'correct_published_log_exists':True}

@case('R15_backfill_full_trajectory_citation')
def _():
    h=harness('backfill-citation');h.run_rounds(1)
    nodepath=next((h.paths.root/'nodes').glob('n-*.json'));nid=nodepath.stem
    trajectory=h.paths.run/'nodes'/nid/'seed-0/trajectories/drd2_docking.jsonl'
    trajectory.parent.mkdir(exist_ok=True)
    trajectory.write_text(''.join(json.dumps({'smiles':'C'*i,'score':i/100,'evaluation':i,'source':'optimizer'})+'\n' for i in range(1,41)))
    gp.backfill_brief_command(h.paths,nid)
    req=read_json(h.paths.root/'backfill'/f'{nid}.request.json')
    cited='C'*20
    from scripts.policy_core import molecules
    assert cited not in molecules.citable_smiles(req['context']['molecular_digest'])
    mr=fixtures.molecular_report(nid);mr['per_task'][0]['cited_smiles']=[cited]
    live_context={**req['context'],'citation_trajectory_paths':req['artifacts']['trajectories']}
    agents.validate('molecular',mr,live_context)
    write_json(Path(req['response_path']),{'molecular':mr})
    try:gp.backfill_apply_command(h.paths,nid)
    except Exception as exc: error=str(exc)
    else:raise AssertionError('Expected backfill citation rejection')
    return {'cited_molecule_exists_in_supplied_trajectory':True,
        'live_validator_with_trusted_paths_accepts':True,
        'backfill_context_has_trusted_paths':'citation_trajectory_paths' in req['context'],
        'backfill_rejection':error}

@case('R16_finalize_resume_after_worktree_cleanup')
def _():
    h=harness('finalize-resume');gp.plan_command(h.paths);gp.next_command(h.paths,0);r=bind(h)
    wt,st=staging(h,r)
    nid=evidence.node_id_for(evidence.compute_code_hash((wt/'optimize.py').read_bytes(),b'lock'))
    write_json(st/'analysis.json',fixtures.analysis(nid))
    local_finalize(h)
    ticket=gp.load_snapshot(h.paths)['tickets'][r['ticket']['ticket_id']]
    write_json(h.paths.slots/'slot-0.ticket.json',r)
    write_json(h.paths.slots/'slot-0.finalized.json',{'run_tag':'campaign','slot':0,
        'ticket_id':ticket['ticket_id'],'node_id':ticket['node_id'],'phase':'artifact_published'})
    assert not (h.repo/'.worktrees/slot-0').exists()
    outcome=local_finalize(h)
    assert outcome['already_recorded'] and not (h.paths.slots/'slot-0.finalized.json').exists()
    return {'old_resume_defect_fixed':True,'already_recorded':True,'cleanup_completed':True}

@case('R17_new_attempt_seed_selection')
def _():
    h=harness('attempt-selection');gp.plan_command(h.paths);gp.next_command(h.paths,0);r=bind(h)
    wt,st=staging(h,r);summary=read_json(st/'seed-0/summary.json');summary['status']='retryable'
    write_json(st/'seed-0/summary.json',summary)
    source=(wt/'optimize.py').read_bytes()
    first=local_finalize(h);nid=first['node_id'];h.sources[nid]=source
    while any(t['status']=='pending' for t in gp.load_snapshot(h.paths)['tickets'].values()):
        gp.next_command(h.paths,0);h.evaluate(0,.4)
    h.settle(gp.close_round_command);gp.plan_command(h.paths);r=gp.next_command(h.paths,0)
    while r['ticket']['kind']!='recovery':
        h.evaluate(0,.4);r=gp.next_command(h.paths,0)
    r=bind(h);wt,st=staging(h,r,source=source,macro=.6)
    write_json(st/'analysis.json',fixtures.analysis(nid))
    local_finalize(h)
    replica=read_json(h.paths.root/'replicas'/nid/'seed-0.json')
    target=next(t for t in gp.load_snapshot(h.paths)['tickets'].values() if t['kind']=='recovery')
    nd=h.paths.run/'nodes'/nid
    files=gp._seed_artifacts(h.paths,nid,[])
    offered=read_json(Path(files[0]['summary']))
    current=read_json(nd/'attempts'/target['ticket_id']/'seed-0/summary.json')
    assert replica['execution_status']=='ok' and offered['status']=='retryable' and current['status']=='ok'
    return {'recorded_replica_status':replica['execution_status'],'offered_parent_summary_status':offered['status'],
        'accepted_attempt_summary_status':current['status'],'accepted_attempt_path_in_parent_listing':
            '/attempts/' in json.dumps(files)}

write_json(OUT/'role-field-map.json',BRIEFS)
write_json(Path('/tmp/spiral-handoff-audit-20260922/latest-probes.json'),{'path':str(OUT),'results':RESULTS})
print('PROBE_OUTPUT',OUT,flush=True)
raise SystemExit(any(v['status']=='probe_error' for v in RESULTS.values()))
