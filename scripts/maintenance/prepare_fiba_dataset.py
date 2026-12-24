"""Prepare a new, offline FIBA data tree; never alter the source or active project data.
Resume a prepared output directory with the same arguments and unchanged code/plan.
Only a complete, error-free run writes READY.json. No network calls.
"""
import argparse
import csv
import hashlib
import json
import shutil
import sqlite3
import time
from collections import Counter
from pathlib import Path

from collectors.raw_storage import read_raw, validate_identity, list_raw_paths
from processing.parsers import parse_game
from processing.validation import validate_game
from processing.event_order import inspect_event_order
from config import BASE_DIR, DATA_DIR
from scripts.maintenance.pilot_reprocess_quality import gate

COLLECTED = {'COLLECTED', 'COLLECTED_REVIEW'}
TABLES = ('box_players', 'box_teams', 'pbp', 'period_scores')
LEGACY = 'LEGACY_BOX_ONLY'
GAMEPLAY = {'P2','P3','FT','REB','TO','SUBST','FOUL','RFOUL','ASS','ST','BS'}


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def key(r):
    return (str(int(r['competition_id'])), str(int(r['game_id'])))


def write_csv(path, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader(); w.writerows(rows)
    tmp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_plan(cloud, recovery_dirs):
    report = read_csv(cloud/'metadata/catalog_audit/cloud_full/collection_report.csv')
    prior = {key(r): r for r in report}
    if len(prior) != len(report): raise ValueError('Duplicate cloud report keys')
    raw_files = {(p.parent.parent.name,p.parent.name):p for p in list_raw_paths(cloud/'raw')}
    plan = {}
    def add(k, path, source, old, old_fail, events, recovery_url=''):
        if k in plan: raise ValueError(f'Duplicate active game: {k}')
        if not path.is_file(): raise FileNotFoundError(path)
        plan[k] = dict(competition_id=k[0], game_id=k[1], source=source, source_path=str(path),
                       old_status=old, old_fail=old_fail, expected_events=events, recovery_url=recovery_url,
                       source_sha256=digest(path))
    for k,r in prior.items():
        if r['collection_status'] in COLLECTED:
            add(k, raw_files[k], 'CLOUD', r['collection_status'], r['validation_fail'], r['pbp_rows'])
    # Retain previously processed box-only games, not arbitrary probe caches.
    for p in sorted((cloud/'processed').glob('*/*/pbp.csv')):
        k=(p.parent.parent.name,p.parent.name)
        if k in prior or k in plan: continue
        raw=read_raw(raw_files[k]); validate_identity(raw,*k)
        _, order = inspect_event_order(raw)
        if order['events'] != 0: raise ValueError(f'Unexpected processed game outside report: {k}')
        add(k, raw_files[k], 'LEGACY', LEGACY, '', 0)
    seen_recovery=set()
    for directory in recovery_dirs:
        for r in read_csv(directory/'recovery_report.csv'):
            k=key(r)
            if k in seen_recovery: raise ValueError(f'Duplicate recovery report key: {k}')
            seen_recovery.add(k)
            if r['status']!='PBP_PRESENT': continue
            if k not in prior or prior[k]['collection_status']!='FETCH_ERROR':
                raise ValueError(f'Recovery does not correspond to a cloud fetch failure: {k}')
            path=directory/'raw'/k[0]/k[1]/'raw.json.gz'
            raw=read_raw(path); validate_identity(raw,*k)
            _, order=inspect_event_order(raw)
            if order['events'] != int(r['raw_events']): raise ValueError(f'Recovery event count mismatch: {k}')
            add(k,path,directory.name,'FETCH_ERROR','',r['raw_events'],r['url'])
    return plan, raw_files


def run_one(row, out):
    cid,gid=row['competition_id'],row['game_id']
    result={k:v for k,v in row.items() if k!='source_path'}
    start=time.perf_counter()
    source=out/'raw'/cid/gid/Path(row['source_path']).name
    folder=out/'processed'/cid/gid
    try:
        if digest(source)!=row['source_sha256']: raise ValueError('Raw hash mismatch')
        raw=read_raw(source); validate_identity(raw,cid,gid)
        _,order=inspect_event_order(raw)
        tables=parse_game(raw)
        if set(tables)!=set(TABLES): raise ValueError('Unexpected parsed table set')
        if len(tables['pbp'])!=order['events'] or len(tables['pbp'])!=int(float(row['expected_events'])):
            raise ValueError('Unexpected event count')
        if row['source']!='LEGACY' and not tables['pbp']['action_code'].isin(GAMEPLAY).any():
            raise ValueError('No gameplay events')
        # Only the unpublished output tree is writable. An interrupted game is rebuilt.
        folder.mkdir(parents=True,exist_ok=True)
        for name,df in tables.items():
            tmp=folder/f'{name}.tmp'; df.to_csv(tmp,index=False,encoding='utf-8-sig'); tmp.replace(folder/f'{name}.csv')
        tmp=folder/'game_metadata.tmp'; tmp.write_text(json.dumps(raw['game'],ensure_ascii=False),encoding='utf-8'); tmp.replace(folder/'game_metadata.json')
        checks=validate_game(folder)
        counts=Counter(c['status'] for c in checks)
        result.update({name+'_rows':len(df) for name,df in tables.items()})
        result.update({'validation_'+s.lower():counts[s] for s in ('PASS','WARN','FAIL','MISSING','SKIP','ERROR')})
        fields=['fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted']
        result.update(team_score_gate=gate(checks,['team_box_row','team_box_score']),player_points_gate=gate(checks,['player_points']),
                      pbp_score_gate=gate(checks,['pbp_final_score']),player_shot_gate=gate(checks,['player_sum_'+s for s in fields]),
                      pbp_shot_gate=gate(checks,['pbp_'+s for s in fields]), order_status=order['order_status'])
        import pandas as pd
        q=tables['period_scores']; nums=pd.to_numeric(q['period_number'],errors='coerce')
        result['pbp_period_gate']='UNVERIFIED'
        if len(nums) and nums.notna().all() and nums.mod(1).eq(0).all() and nums.max()>=4:
            expected=list(range(1,int(nums.max())+1))
            if all(sorted(nums[q.team_side.eq(s)].tolist())==expected for s in ('A','B')):
                result['pbp_period_gate']=gate(checks,['period_points']+[f'pbp_period_points_{n}' for n in expected])
        result['new_status']=LEGACY if row['source']=='LEGACY' else ('COLLECTED_REVIEW' if any(counts[s] for s in ('FAIL','MISSING','ERROR')) or result['pbp_score_gate']!='PASS' or any(df.empty for df in tables.values()) else 'COLLECTED')
        result['validation_issues']=json.dumps([c for c in checks if c['status'] in {'FAIL','MISSING','ERROR','WARN'}],ensure_ascii=False,default=str)
        result['run_status']='OK'
    except Exception as exc:
        result.update(run_status='ERROR',error=f'{type(exc).__name__}: {exc}')
    result['elapsed_seconds']=round(time.perf_counter()-start,3)
    return result


def prepare(cloud, recoveries, out, expected_cloud, expected_recovered, expected_legacy, active):
    cloud=cloud.resolve(); out=out.resolve(); recoveries=[p.resolve() for p in recoveries]; active=active.resolve()
    for src in [cloud,active,*recoveries]:
        if out==src or out.is_relative_to(src) or src.is_relative_to(out): raise ValueError('Output and source trees must be separate')
    plan,raw_files=make_plan(cloud,recoveries)
    counts=Counter(r['source'] for r in plan.values()); ncloud=counts['CLOUD']; nlegacy=counts['LEGACY']; nrec=len(plan)-ncloud-nlegacy
    print('Plan:',len(plan),'| cloud:',ncloud,'| recovered:',nrec,'| legacy box-only:',nlegacy,flush=True)
    if (ncloud,nrec,nlegacy)!=(expected_cloud,expected_recovered,expected_legacy): raise ValueError('Unexpected plan counts; no data published')
    if len({k[1] for k in plan})!=len(plan): raise ValueError('Duplicate global game IDs')
    code_files=[Path(__file__), Path(__file__).with_name('pilot_reprocess_quality.py'), *sorted((BASE_DIR/'processing').glob('*.py')),BASE_DIR/'collectors/raw_storage.py']
    token=hashlib.sha256(json.dumps({'plan':list(plan.values()),'code':[(p.name,digest(p)) for p in code_files]},sort_keys=True).encode()).hexdigest()
    audit=out/'metadata/catalog_audit/reprocessed'
    marker=audit/'prepared.json'; ready=audit/'READY.json'
    if out.exists():
        if not marker.is_file() or json.loads(marker.read_text(encoding='utf-8'))['fingerprint']!=token:
            raise ValueError('Output already exists without matching completed preparation. Use a fresh output directory.')
        print('Resuming existing prepared dataset',flush=True)
    else:
        need=sum(p.stat().st_size for p in raw_files.values())+sum(Path(r['source_path']).stat().st_size for r in plan.values() if r['source'] not in {'CLOUD','LEGACY'})+sum(p.stat().st_size for p in (cloud/'metadata').rglob('*') if p.is_file())+sum(p.stat().st_size for p in (cloud/'processed').rglob('*') if p.is_file())
        if not out.parent.is_dir(): raise FileNotFoundError(out.parent)
        if shutil.disk_usage(out.parent).free < need*2: raise OSError('Insufficient free disk space for separate dataset (2x estimated size required)')
        out.mkdir(); shutil.copytree(cloud/'metadata',out/'metadata')
        audit.mkdir(parents=True,exist_ok=False)
        for directory in recoveries:
            shutil.copy2(directory/'recovery_report.csv',audit/(directory.name+'_report.csv'))
        for k,path in raw_files.items():
            row=plan.get(k)
            # Keep all excluded probes and any superseded cloud raw outside active raw discovery.
            if row and Path(row['source_path'])==path: continue
            dest=out/'archive/raw'/k[0]/k[1]/path.name
            dest.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(path,dest)
        for k,row in plan.items():
            source=Path(row['source_path']); dest=out/'raw'/k[0]/k[1]/source.name
            dest.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(source,dest)
        write_csv(audit/'plan.csv',list(plan.values()))
        marker.write_text(json.dumps({'fingerprint':token,'games':len(plan)},indent=2),encoding='utf-8')
        print('Raw files and metadata staged. Original data untouched.',flush=True)
    ready.unlink(missing_ok=True)
    with sqlite3.connect(audit/'reprocess.sqlite3') as db:
        db.execute('CREATE TABLE IF NOT EXISTS results (competition_id TEXT,game_id TEXT,run_status TEXT,detail TEXT,PRIMARY KEY(competition_id,game_id))')
        done={(c,g) for c,g in db.execute("SELECT competition_id,game_id FROM results WHERE run_status='OK'")}
        if not done<=set(plan): raise ValueError('Unexpected checkpoint keys')
        for i,(k,row) in enumerate(plan.items(),1):
            folder=out/'processed'/k[0]/k[1]
            if k in done and all((folder/n).is_file() and (folder/n).stat().st_size for n in [*(t+'.csv' for t in TABLES),'game_metadata.json']): continue
            r=run_one(row,out)
            with db: db.execute('INSERT OR REPLACE INTO results VALUES (?,?,?,?)',(*k,r['run_status'],json.dumps(r,ensure_ascii=False,default=str)))
            if i%100==0 or i==len(plan) or r['run_status']!='OK':
                print(f'[{i}/{len(plan)}] {k[0]}/{k[1]} {r["run_status"]} {r.get("error", "")}',flush=True)
        results=[json.loads(r[0]) for r in db.execute('SELECT detail FROM results ORDER BY competition_id,game_id')]
    write_csv(audit/'reprocess_report.csv',results)
    status=Counter(r.get('new_status',r['run_status']) for r in results)
    print('--- REPROCESS SUMMARY ---',flush=True); print(dict(status),flush=True)
    print('PBP events:',sum(r.get('pbp_rows',0) for r in results)); print('Report:',audit/'reprocess_report.csv')
    if len(results)!=len(plan) or any(r['run_status']!='OK' for r in results): raise SystemExit('Not ready: errors remain; existing project data unchanged.')
    active_keys={(p.parent.parent.name,p.parent.name) for p in list_raw_paths(out/'raw')}
    processed_keys={(p.parent.parent.name,p.parent.name) for p in (out/'processed').glob('*/*/pbp.csv')}
    if active_keys!=set(plan) or processed_keys!=set(plan): raise ValueError('Final key sets differ from plan')
    # Check every raw and every expected table after resume too.
    for k,row in plan.items():
        if digest(out/'raw'/k[0]/k[1]/Path(row['source_path']).name)!=row['source_sha256']: raise ValueError(f'Final raw hash mismatch: {k}')
        if not all((out/'processed'/k[0]/k[1]/name).is_file() and (out/'processed'/k[0]/k[1]/name).stat().st_size for name in [*(t+'.csv' for t in TABLES),'game_metadata.json']): raise ValueError(f'Missing final table: {k}')
    ready.write_text(json.dumps({'fingerprint':token,'games':len(plan),'status_counts':dict(status),'report_sha256':digest(audit/'reprocess_report.csv')},indent=2),encoding='utf-8')
    print('READY:',ready,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cloud',type=Path,required=True); p.add_argument('--recovery',type=Path,action='append',required=True); p.add_argument('--output',type=Path,required=True)
    p.add_argument('--expected-cloud',type=int,default=18014); p.add_argument('--expected-recovered',type=int,default=71); p.add_argument('--expected-legacy',type=int,default=3)
    a=p.parse_args(); prepare(a.cloud,a.recovery,a.output,a.expected_cloud,a.expected_recovered,a.expected_legacy,DATA_DIR)

if __name__=='__main__': main()
