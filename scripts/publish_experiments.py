#!/usr/bin/env python3
"""Publish finalized archives to experiments without modifying or evaluating runs."""
from __future__ import annotations
import argparse
import concurrent.futures
import fcntl
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO=Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:sys.path.insert(0,str(REPO))
from scripts.policy_core import ProtocolError,read_json,write_json
from scripts.policy_core import publication

COMMIT_BYTES=175*1024*1024
LARGE_COMMIT_BYTES=256*1024*1024
PUSH_BYTES=200*1024*1024


def git(root,*args,check=True):
    done=subprocess.run(['git','-C',str(root),*args],text=True,capture_output=True)
    if check and done.returncode:
        raise ProtocolError(f'git {args[0]} failed: {done.stderr.strip()}')
    return done.stdout.strip() if check else done


def ensure_repo(repo,work,remote):
    export=work/'repository';export.mkdir(parents=True,exist_ok=True)
    if not (export/'.git').exists():
        git(export,'init','-b','experiments')
        for key,default in [('user.name','SPIRAL archive publisher'),('user.email','spiral-archive@users.noreply.github.com')]:
            configured=git(repo,'config','--get',key,check=False)
            git(export,'config',key,configured.stdout.strip() or default)
        git(export,'config','gc.auto','0')
        git(export,'config','pack.threads','2')
        git(export,'config','pack.windowMemory','128m')
        git(export,'config','pack.packSizeLimit','256m')
        # Most bytes are already compressed logs. Avoid expensive binary
        # delta searches and a second high-compression pass over these blobs.
        git(export,'config','core.compression','1')
        git(export,'config','pack.compression','1')
        git(export,'config','pack.window','0')
    if git(export,'symbolic-ref','--short','HEAD')!='experiments':
        raise ProtocolError('publication worktree must be on experiments')
    configured=git(repo,'remote','get-url',remote,check=False)
    url=configured.stdout.strip() if configured.returncode==0 else remote
    if not git(export,'remote','get-url','origin',check=False).returncode:
        if git(export,'remote','get-url','origin')!=url:raise ProtocolError('publication remote differs; use a separate work directory')
    else:git(export,'remote','add','origin',url)
    return export


def _commit_group(export,paths,message,stored_bytes=0):
    git(export,'add','--',*paths)
    if git(export,'diff','--cached','--quiet',check=False).returncode==0:return None
    git(export,'commit','--quiet','-m',message+f'\n\nPublished-bytes: {stored_bytes}')
    return git(export,'rev-parse','HEAD')


def commit(export,paths,message,stored_bytes=0):
    # A single failed node can contain several GB of logs. File-size limits
    # alone are insufficient: keep each new commit small enough to push too.
    if stored_bytes<=LARGE_COMMIT_BYTES:
        return _commit_group(export,paths,message,stored_bytes)
    groups=[];size=0;last=None
    for relative in paths:
        path=export/relative
        files=sorted(p for p in path.rglob('*') if p.is_file()) if path.is_dir() else [path]
        for file in files:
            length=file.stat().st_size
            if groups and size+length>COMMIT_BYTES:
                last=_commit_group(export,groups,message,size) or last
                groups=[];size=0
            groups.append(str(file.relative_to(export)));size+=length
    if groups:last=_commit_group(export,groups,message,size) or last
    return last


def build(args,work):
    export=ensure_repo(args.repo,work,args.remote)
    inventory=publication.inventory(args.repo,args.run_tag)
    write_json(work/'inventory.json',inventory)
    report=read_json(export/'index.json',{'format_version':publication.FORMAT_VERSION,'runs':{}})
    rows=[row for run in inventory['runs'].values() for row in run['nodes']]
    built={};errors=[];pending_paths=[];pending_bytes=0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending={pool.submit(publication.build_node,args.repo,row,export,work/'cache',
                             refresh_docs=getattr(args,'refresh_docs',False)):row for row in rows}
        for future in concurrent.futures.as_completed(pending):
            row=pending[future];key=(row['run_tag'],row['node_id'])
            try:
                done=future.result();built[key]=done
                # A prior process may have finished exporting and caching a
                # node but died before committing it. Always stage completed
                # paths; commit() is a no-op for an already committed export.
                size=done['stored_bytes']
                if pending_paths and pending_bytes+size>COMMIT_BYTES:
                    commit(export,pending_paths,'Publish finalized node archives',pending_bytes)
                    pending_paths=[];pending_bytes=0
                pending_paths.append(f'runs/{row["run_tag"]}/nodes/{row["node_id"]}')
                pending_bytes+=size
                if len(pending_paths)>=32 or pending_bytes>=COMMIT_BYTES:
                    commit(export,pending_paths,'Publish finalized node archives',pending_bytes)
                    pending_paths=[];pending_bytes=0
                print(f'{len(built)+len(errors)}/{len(rows)} {row["run_tag"]}/{row["node_id"]}: '
                      f'{"unchanged" if done["unchanged"] else "built"} ({done["stored_bytes"]:,} stored bytes)',flush=True)
            except Exception as exc:
                errors.append({**row,'reason':str(exc)})
                print(f'EXPORT FAILED {key}: {exc}',file=sys.stderr,flush=True)
    if pending_paths:commit(export,pending_paths,'Publish finalized node archives',pending_bytes)
    for tag,run in inventory['runs'].items():
        result={**run,'nodes':[row for row in run['nodes'] if (tag,row['node_id']) in built],
                'unpublished':run['unpublished']+[{'node_id':r['node_id'],'reason':r['reason']} for r in errors if r['run_tag']==tag]}
        report['runs'][tag]=result
    publication.write_indexes(export,report,args.repository_url)
    shutil.copyfile(REPO/'scripts/restore_experiments.py',export/'restore_archives.py')
    index_paths=['README.md','index.json','restore_archives.py']
    index_paths += [f'runs/{tag}/{file}' for tag in report['runs'] for file in ('README.md','index.json')]
    for tag in report['runs']:
        review=args.repo/'catalog_reviews'/(tag+'.review.json')
        if review.is_file():
            directory=export/'runs'/tag/'research-catalog'
            directory.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(review,directory/'review.json')
            (directory/'README.md').write_text(
                '# Historical semantic review\n\n'
                '[review.json](review.json) preserves the additive mechanism identities, evidence '
                'interpretations and source hashes. Original node reports remain unchanged.\n')
            index_paths.append(f'runs/{tag}/research-catalog')
    commit(export,index_paths,'Update run and node indexes')
    summary={'runs':{tag:{'published_nodes':len(run['nodes']),'unpublished':run['unpublished']} for tag,run in report['runs'].items()},
             'export_repository':str(export),'head':git(export,'rev-parse','HEAD'),
             'source_bytes':sum(r['bytes'] for run in report['runs'].values() for r in run['nodes']),
             'stored_bytes':sum(read_json(export/'runs'/tag/'nodes'/r['node_id']/'publication.json')['stored_bytes']
                                for tag,run in report['runs'].items() for r in run['nodes']),
             'errors':errors}
    write_json(work/'build-report.json',summary)
    if errors:raise ProtocolError('some archives could not be exported; inspect '+str(work/'build-report.json'))
    return summary


def push(export,work,*,replace=False):
    remote=git(export,'ls-remote','origin','refs/heads/experiments')
    old=remote.split()[0] if remote else ''
    head=git(export,'rev-parse','HEAD')
    if old==head:
        result={'head':head,'remote_head':old,'pushes':0}
        write_json(work/'push-report.json',result)
        return result
    if old:
        if git(export,'cat-file','-e',old,check=False).returncode:
            git(export,'fetch','--no-tags','origin','experiments')
        if git(export,'merge-base','--is-ancestor',old,head,check=False).returncode and not replace:
            raise ProtocolError('remote experiments diverged; inspect it before using explicit --replace')
    history=git(export,'log','--reverse','--format=%H%x09%B%x00',head,*(['^'+old] if old else [])).split('\0')
    batch=[];total=0;checkpoints=[]
    for record in history:
        record=record.strip()
        if not record:continue
        sha,body=record.split('\t',1);match=re.search(r'Published-bytes: (\d+)',body);size=int(match[1]) if match else 0
        if batch and total+size>PUSH_BYTES:
            checkpoints.append(batch[-1]);batch=[];total=0
        batch.append(sha);total+=size
    if batch:checkpoints.append(batch[-1])
    pushed=0
    for sha in checkpoints:
        git(export,'push',f'--force-with-lease=refs/heads/experiments:{old}','origin',f'{sha}:refs/heads/experiments')
        old=sha;pushed+=1
        write_json(work/'push-progress.json',{'last_remote_head':old,'target_head':head})
        print(f'Pushed checkpoint {pushed}/{len(checkpoints)} {sha}',flush=True)
    actual=git(export,'ls-remote','origin','refs/heads/experiments').split()[0]
    if actual!=head:raise ProtocolError('remote experiments head changed during verification')
    result={'head':head,'remote_head':actual,'pushes':pushed}
    write_json(work/'push-report.json',result);return result


def verify(export,work,repo):
    report=read_json(export/'index.json');counts={};files=0;source_changes=[];size=0
    tracked=set(git(export,'ls-tree','-r','--name-only','HEAD').splitlines())
    if any(Path(name).parts[0] not in {'runs','README.md','index.json','restore_archives.py'} for name in tracked):
        raise ProtocolError('experiments contains files outside the publication layout')
    if git(export,'diff','--quiet','HEAD',check=False).returncode:
        raise ProtocolError('publication worktree differs from its commit; complete build before pushing')
    for tag,run in report['runs'].items():
        counts[tag]=len(run['nodes'])
        for row in run['nodes']:
            node=export/'runs'/tag/'nodes'/row['node_id'];manifest=read_json(node/'publication.json')
            for path in node.rglob('*'):
                if path.is_file() and str(path.relative_to(export)) not in tracked:
                    raise ProtocolError('published file was not committed: '+str(path))
            for entry in manifest['files']:
                for stored in entry['stored']:
                    path=node/stored['path']
                    if path.stat().st_size!=stored['size'] or publication.digest(path)!=stored['sha256']:
                        raise ProtocolError('published artifact verification failed: '+str(path))
                    if path.stat().st_size>=100*1024*1024:raise ProtocolError('GitHub file limit exceeded')
                    files+=1;size+=stored['size']
            state=read_json(work/'cache/nodes'/tag/(row['node_id']+'.json'),{})
            for relative,stamp in state.get('sources',{}).items():
                if publication.fingerprint(repo/relative)!=stamp:source_changes.append(relative)
    result={'counts':counts,'verified_artifact_files':files,'stored_bytes':size,'source_changes':sorted(set(source_changes)),
            'head':git(export,'rev-parse','HEAD'),'tracked_runs_in_framework':git(repo,'ls-files','runs').splitlines()}
    write_json(work/'verification.json',result)
    if source_changes or result['tracked_runs_in_framework']:raise ProtocolError('source or framework isolation check failed')
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=REPO)
    parser.add_argument('--run-tag',action='append',help='Omit to publish every existing run.')
    parser.add_argument('--work-dir',type=Path)
    parser.add_argument('--remote',default='origin')
    parser.add_argument('--repository-url',default='https://github.com/zhouk2-blip/SPIRAL_expeiment')
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--refresh-docs',action='store_true',help='Regenerate source-derived documentation without recompressing unchanged archives.')
    parser.add_argument('--replace',action='store_true',help='Explicitly replace a divergent experiments branch, using a lease.')
    parser.add_argument('command',choices=['preview','build','push','publish','verify'])
    args=parser.parse_args(argv);args.repo=args.repo.resolve()
    work=(args.work_dir or args.repo/'.experiment-publish').resolve()
    if work==args.repo or work.is_relative_to(args.repo/'runs') or not work.is_relative_to(args.repo):
        raise ProtocolError('publication work-dir must be a separate directory inside the repo, outside runs')
    if args.workers<1:raise ProtocolError('workers must be positive')
    if args.command=='preview':
        print(json.dumps(publication.inventory(args.repo,args.run_tag),indent=2));return 0
    work.mkdir(parents=True,exist_ok=True)
    with (work/'.lock').open('a+b') as handle:
        fcntl.flock(handle.fileno(),fcntl.LOCK_EX)
        if args.command in {'build','publish'}:result=build(args,work)
        export=work/'repository'
        if args.command=='verify':result=verify(export,work,args.repo)
        if args.command in {'push','publish'}:verify(export,work,args.repo)
        if args.command in {'push','publish'}:
            if read_json(work/'build-report.json',{}).get('errors'):
                raise ProtocolError('last build has errors; complete the build before pushing')
            result=push(export,work,replace=args.replace)
        print(json.dumps(result,indent=2))
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except (ProtocolError,OSError) as exc:print(str(exc),file=sys.stderr);raise SystemExit(1)
