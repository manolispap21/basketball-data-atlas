"""Resumable FIBA game collection from the audited catalog (no reconstruction)."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import pandas as pd

KEY = ['competition_id', 'game_id']
ERRORS = {'FETCH_ERROR', 'RAW_REVIEW', 'PROCESS_ERROR', 'VALIDATION_ERROR'}
COLLECTED = {'COLLECTED', 'COLLECTED_REVIEW'}
EMPTY = {'PBP_EMPTY', 'PBP_NON_GAMEPLAY'}
TABLES = ['box_players', 'box_teams', 'pbp', 'period_scores']


def build_plan(games, competitions, probes):
    for frame, keys in [(games, ['game_id']), (competitions, ['competition_id']), (probes, ['game_id'])]:
        if frame[keys].isna().any().any() or frame.duplicated(keys).any():
            raise ValueError(f'Missing or duplicate IDs: {keys}')
    g = games.merge(competitions[['competition_id','family','scope','season','gender']],
                    on='competition_id', how='left', validate='many_to_one', indicator=True)
    if not g['_merge'].eq('both').all():
        raise ValueError('Missing competition metadata')
    g = g.drop(columns='_merge')
    g['year'] = pd.to_datetime(g['game_date_time_utc'], errors='raise').dt.year
    if g.year.isna().any():
        raise ValueError('Missing game date')
    if len(probes.merge(g[KEY], on=KEY)) != len(probes):
        raise ValueError('Probe IDs absent from game index')
    prior = probes[KEY+['probe_status','raw_events','error']].rename(columns={'error':'probe_error'})
    g = g.merge(prior, on=KEY, how='left', validate='one_to_one')
    g['probe_status'] = g.probe_status.fillna('NOT_PROBED')
    early = set(g.loc[g.year.lt(2017) & g.probe_status.eq('PBP_PRESENT'),'competition_id'])
    g['selected'] = g.year.ge(2017) | g.competition_id.isin(early) | g.probe_status.eq('PBP_PRESENT') | g.game_play_by_play_status_code.eq('VALID')
    g['selection_reason'] = 'HISTORICAL_NO_POSITIVE_EVIDENCE'
    g.loc[g.game_play_by_play_status_code.eq('VALID'),'selection_reason'] = 'DECLARED_VALID'
    g.loc[g.competition_id.isin(early),'selection_reason'] = 'HISTORICAL_POSITIVE_EDITION'
    g.loc[g.year.ge(2017),'selection_reason'] = '2017_ONWARD'
    g['initial_status'] = 'PENDING'
    g.loc[g.probe_status.isin(EMPTY | ERRORS),'initial_status'] = g.probe_status
    return g.sort_values(['year','competition_id','game_date_time_utc','game_id']).reset_index(drop=True)


def write_csv(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    df.to_csv(tmp,index=False,encoding='utf-8-sig')
    for i in range(20):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if i == 19:
                raise
            time.sleep(.5)


def open_state(path, plan):
    db = sqlite3.connect(path, timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS results (competition_id INTEGER NOT NULL, game_id INTEGER PRIMARY KEY, status TEXT NOT NULL, attempts INTEGER NOT NULL, detail TEXT NOT NULL)')
    fingerprint = hashlib.sha256(plan.to_csv(index=False).encode()).hexdigest()
    stored = db.execute("SELECT value FROM metadata WHERE key='plan_hash'").fetchone()
    if stored and stored[0] != fingerprint:
        db.close()
        raise ValueError('Collection plan changed. Preserve existing state and use a new --output directory.')
    with db:
        db.execute("INSERT OR IGNORE INTO metadata VALUES ('plan_hash',?)",(fingerprint,))
        db.executemany('INSERT OR IGNORE INTO results VALUES (?,?,?,?,?)',[
            (int(r.competition_id),int(r.game_id),r.initial_status,0,json.dumps({'error':str(r.probe_error) if pd.notna(r.probe_error) else ''}))
            for r in plan.itertuples(index=False)])
    return db


def save_result(db, cid, gid, status, detail):
    with db:
        db.execute('UPDATE results SET status=?, attempts=attempts+1, detail=? WHERE competition_id=? AND game_id=?',
                   (status,json.dumps(detail,ensure_ascii=False,default=str),cid,gid))


def read_state(db):
    return {gid:(status,attempts,json.loads(detail)) for gid,status,attempts,detail in db.execute('SELECT game_id,status,attempts,detail FROM results')}


def process_one(cid,gid,download,read,identity,inspect,process,validate,processed_root):
    stage = 'FETCH_ERROR'
    detail = {}
    try:
        path = download(cid,gid)
        stage = 'RAW_REVIEW'
        raw = read(path)
        identity(raw,cid,gid)
        detail.update(inspect(raw))
        if detail['probe_status'] != 'PBP_PRESENT':
            return detail['probe_status'],detail
        stage = 'PROCESS_ERROR'
        tables = process(cid,gid)
        detail.update({f'{name}_rows':len(tables[name]) for name in TABLES})
        stage = 'VALIDATION_ERROR'
        checks = validate(processed_root/str(cid)/str(gid))
        counts = Counter(x['status'] for x in checks)
        detail.update({f'validation_{k.lower()}':counts[k] for k in ['PASS','WARN','FAIL','MISSING','SKIP','ERROR']})
        scores = [x for x in checks if x['check']=='pbp_final_score']
        detail['score_checks_pass'] = len(scores)==2 and all(x['status']=='PASS' for x in scores)
        detail['validation_issues'] = [x for x in checks if x['status'] in {'FAIL','MISSING','ERROR','WARN'}]
        review = (not all(detail[f'{n}_rows'] for n in TABLES) or not detail['score_checks_pass'] or any(counts[k] for k in ['FAIL','MISSING','ERROR']))
        return ('COLLECTED_REVIEW' if review else 'COLLECTED'),detail
    except Exception as exc:
        detail['error'] = f'{type(exc).__name__}: {exc}'
        return stage,detail


def export_report(plan, db, out):
    state = read_state(db)
    rows = []
    for gid,(status,attempts,detail) in state.items():
        row = dict(game_id=gid,collection_status=status,attempts=attempts)
        row.update({('observed_pbp_status' if k=='probe_status' else k):v if not isinstance(v,(list,dict)) else json.dumps(v,ensure_ascii=False,default=str) for k,v in detail.items()})
        rows.append(row)
    report = plan.merge(pd.DataFrame(rows),on='game_id',validate='one_to_one')
    write_csv(report,out/'collection_report.csv')
    print('\n--- COLLECTION SUMMARY ---')
    print(report.collection_status.value_counts().to_string())
    print('Output:',out)


def main():
    from config import METADATA_DIR, PROCESSED_DIR, RAW_DIR
    from collectors.games import download_game
    from collectors.raw_storage import read_raw, validate_identity, raw_path
    from processing.parsers import process_game
    from processing.validation import validate_game
    from scripts.audits.audit_pbp_availability import inspect_payload
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pilot',action='store_true')
    p.add_argument('--limit',type=int)
    p.add_argument('--retry-errors',action='store_true',help='Include previously failed games once this run')
    p.add_argument('--output',type=Path,default=METADATA_DIR/'catalog_collection')
    args = p.parse_args()
    if args.limit is not None and args.limit < 1:
        p.error('--limit must be positive')
    src=METADATA_DIR/'catalog_audit'
    universe=build_plan(pd.read_csv(src/'full'/'completed_game_index.csv'),pd.read_csv(src/'full'/'schedule_audit.csv'),pd.read_csv(src/'pbp_probe'/'probe_results.csv'))
    plan=universe[universe.selected].copy()
    out=args.output
    out.mkdir(parents=True,exist_ok=True)
    db=open_state(out/'collection.sqlite3',plan)
    try:
        write_csv(universe,out/'catalog_selection.csv')
        write_csv(plan,out/'collection_plan.csv')
        state=read_state(db)
        tasks=[]
        for r in plan.itertuples(index=False):
            cid,gid=int(r.competition_id),int(r.game_id)
            status=state[gid][0]
            folder=PROCESSED_DIR/str(cid)/str(gid)
            missing= status in COLLECTED and (not raw_path(RAW_DIR/str(cid)/str(gid)).exists() or not all((folder/f'{n}.csv').exists() for n in TABLES) or not (folder/'game_metadata.json').exists())
            if status=='PENDING' or missing or (args.retry_errors and status in ERRORS | {'NO_PBP_FIELD'}):
                tasks.append(r)
        if args.pilot:
            # Select cases across years, including some known positive payloads.
            known=[r for r in tasks if r.probe_status=='PBP_PRESENT']
            other=[r for r in tasks if r.probe_status!='PBP_PRESENT']
            def spread(seq,n):
                return [seq[i] for i in sorted({round(k*(len(seq)-1)/max(1,n-1)) for k in range(min(n,len(seq)))})] if seq else []
            tasks=spread(known,4)+spread(other,8)
        if args.limit is not None:
            tasks=tasks[:args.limit]
        print(f'Candidates: {len(plan)} | this run: {len(tasks)} | existing statuses: {dict(Counter(s[0] for s in state.values()))}',flush=True)
        for i,r in enumerate(tasks,1):
            cid,gid=int(r.competition_id),int(r.game_id)
            print(f'[{i}/{len(tasks)}] {cid}/{gid} {r.year}',flush=True)
            status,detail=process_one(cid,gid,download_game,read_raw,validate_identity,inspect_payload,process_game,validate_game,PROCESSED_DIR)
            save_result(db,cid,gid,status,detail)
            print(f'[{status}] events={detail.get("raw_events")} fail={detail.get("validation_fail")} {detail.get("error", "")}',flush=True)
    except KeyboardInterrupt:
        print('\nInterrupted; committed game results retained.')
    finally:
        try:
            export_report(plan,db,out)
        finally:
            db.close()


if __name__=='__main__':
    main()
