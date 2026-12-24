"""Audit free-throw inputs offline; does not yet count possessions."""
import argparse
import json
from collections import Counter
from pathlib import Path
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR
from reconstruction.free_throws import normalize_free_throws


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--competition',type=int); ap.add_argument('--game',type=int)
    ap.add_argument('--output',type=Path,default=DATA_DIR/'reconstruction'/'possession_inputs')
    args=ap.parse_args(); paths=sorted(PROCESSED_DIR.glob(f'{args.competition or "*"}/{args.game or "*"}/pbp.csv'))
    if not paths: ap.error('No local games matched')
    args.output.mkdir(parents=True,exist_ok=True); games=[]; trips=[]; action_rows=[]
    for path in paths:
        c,g=map(int,(path.parent.parent.name,path.parent.name)); rec=dict(competition_id=c,game_id=g,status='SKIP',detail='No PBP')
        target=args.output/str(c)/str(g)/'free_throw_trips.csv'
        if target.exists(): target.unlink()
        try:
            p=pd.read_csv(path,dtype={'action_id':'string'})
            if not p.empty:
                f=normalize_free_throws(p); ft=p.loc[p.action_code.eq('FT')]; b=pd.read_csv(path.with_name('box_teams.csv'))
                observed=[i for s in f.source_event_indices for i in json.loads(s)]
                if observed!=ft.event_index.astype(int).tolist(): raise ValueError('FT event conservation failed')
                if int(f.made.sum())!=int(ft.made_effective.sum()): raise ValueError('FT points conservation failed')
                mismatches=[]
                for side in ('A','B'):
                    z=f[f.team_side.eq(side)]; ref=b[b.team_side.eq(side)]
                    if len(ref)!=1 or pd.isna(ref.ft_attempted.iloc[0]) or pd.isna(ref.ft_made.iloc[0]): mismatches.append(f'{side}: missing FT reference')
                    elif (int(z.attempts.sum()),int(z.made.sum()))!=(int(ref.ft_attempted.iloc[0]),int(ref.ft_made.iloc[0])): mismatches.append(f'{side}: FT reference mismatch')
                rec.update(status='REVIEW_REFERENCE' if mismatches else 'PASS',detail='; '.join(mismatches),statistic_system=p.statistic_system.iloc[0],events=len(p),ft_rows=len(ft),ft_description_missing=int(ft.description.isna().sum()),trips=len(f),unknown_penalty=int(f.penalty_type.eq('UNKNOWN').sum()),and_one_candidates=int(f.and_one_shot_event_index.notna().sum()))
                target.parent.mkdir(parents=True,exist_ok=True); f.to_csv(target,index=False,encoding='utf-8-sig');trips.append(f)
                for (code,desc),n in p.groupby(['action_code','description'],dropna=False).size().items(): action_rows.append(dict(statistic_system=p.statistic_system.iloc[0],action_code=code,description=desc,count=n))
        except Exception as exc: rec.update(status='ERROR',detail=f'{type(exc).__name__}: {exc}')
        games.append(rec)
    a=pd.DataFrame(games); f=pd.concat(trips,ignore_index=True) if trips else pd.DataFrame()
    suffix='' if args.competition is None and args.game is None else f'_{args.competition or "all"}_{args.game or "all"}'
    a.to_csv(args.output/f'game_audit{suffix}.csv',index=False,encoding='utf-8-sig')
    if action_rows:
        pd.DataFrame(action_rows).groupby(['statistic_system','action_code','description'],dropna=False)['count'].sum().reset_index().to_csv(args.output/f'action_catalog{suffix}.csv',index=False,encoding='utf-8-sig')
    print('Games:',len(a),'| statuses:',dict(Counter(a.status)))
    if not f.empty:
        print('Events:',int(a.events.sum()),'| FT rows:',int(a.ft_rows.sum()),'| missing descriptions:',int(a.ft_description_missing.sum()))
        print('Trips:',len(f),'| numbering:',dict(Counter(f.numbering_status)))
        print('Penalty types:',dict(Counter(f.penalty_type)))
        print('And-one candidates:',int(f.and_one_shot_event_index.notna().sum()))
    if a.status.isin(['ERROR','REVIEW_REFERENCE']).any(): print(a.loc[a.status.isin(['ERROR','REVIEW_REFERENCE']),['competition_id','game_id','status','detail']].to_string(index=False))
    print('Output:',args.output);return int(a.status.eq('ERROR').any())

if __name__=='__main__': raise SystemExit(main())
