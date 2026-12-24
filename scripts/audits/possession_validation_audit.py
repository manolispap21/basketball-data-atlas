"""Offline possession quality audit; recomputes from processed PBP."""
import argparse
from pathlib import Path
from collections import Counter
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR, RAW_DIR
from collectors.raw_storage import raw_path, read_raw, validate_identity
from reconstruction.possessions import reconstruct_possessions
from reconstruction.possession_validation import validate_possessions
from reconstruction.free_throws import normalize_free_throws


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition',type=int);parser.add_argument('--game',type=int)
    parser.add_argument('--output',type=Path,default=DATA_DIR/'reconstruction'/'possession_validation')
    args=parser.parse_args();paths=sorted(PROCESSED_DIR.glob(f'{args.competition or "*"}/{args.game or "*"}/pbp.csv'))
    if not paths:parser.error('No local games matched')
    games=[];teams=[];periods=[];pos=[];contexts=[];unknown=[]
    for path in paths:
        comp,game=map(int,(path.parent.parent.name,path.parent.name));ids=dict(competition_id=comp,game_id=game)
        try:
            p=pd.read_csv(path,dtype={'action_id':'string'})
            if p.empty:games.append(dict(**ids,status='SKIP',detail='NO_PBP'));continue
            a,b,c=reconstruct_possessions(p);box,q=(pd.read_csv(path.with_name(n+'.csv')) for n in ('box_teams','period_scores'))
            metadata=None;raw=raw_path(RAW_DIR/str(comp)/str(game))
            if raw.exists():
                obj=read_raw(raw);validate_identity(obj,comp,game);metadata=obj['game']
            g,t,r,z=validate_possessions(p,a,b,c,box,q,metadata)
            local_contexts=[]
            # Source windows, one per issue, including those with no possession ID.
            # They are review material, not human-annotated truth.
            index={int(v):i for i,v in enumerate(p.event_index)}
            for v in c.itertuples(index=False):
                if pd.isna(v.event_index):continue
                i=index[int(v.event_index)];window=p.iloc[max(0,i-4):i+5];window=window[window.period_number.eq(v.period_number)]
                for x in window.itertuples(index=False):local_contexts.append(dict(**ids,period_number=v.period_number,issue=v.issue,issue_event_index=v.event_index,issue_possession_id=v.possession_id,source_event_index=x.event_index,clock=x.clock_seconds,action_code=x.action_code,team_side=x.team_side,player_id=x.player_id,description=x.description,made_effective=x.made_effective))
            trips=normalize_free_throws(p)
            unknown.extend(trips[trips.penalty_type.eq('UNKNOWN')].to_dict('records'))
            games.append(dict(**ids,statistic_system=p.statistic_system.iloc[0],**g))
            for dest,records in ((teams,t),(periods,r),(pos,z)):dest.extend(dict(**ids,**v) for v in records)
            contexts.extend(local_contexts)
        except Exception as exc:games.append(dict(**ids,status='ERROR',detail=f'{type(exc).__name__}: {exc}'))
    args.output.mkdir(parents=True,exist_ok=True)
    suffix='' if args.competition is None and args.game is None else f'_{args.competition or "all"}_{args.game or "all"}'
    g,t,r,z,u,x=map(pd.DataFrame,(games,teams,periods,pos,unknown,contexts))
    for name,f in [('game_quality',g),('team_quality',t),('period_quality',r),('possession_quality',z),('unknown_ft_trips',u),('issue_context',x)]:f.to_csv(args.output/f'{name}{suffix}.csv',index=False,encoding='utf-8-sig')
    print('Games:',len(g),'| statuses:',dict(Counter(g.status)))
    if not z.empty:
        print('Candidate possessions:',len(z),'| direct review:',int(z.confidence.eq('REVIEW').sum()),'| conservative candidates:',int(z.conservative_candidate.sum()))
        print('Periods:',len(r),'| alternation alerts:',int(r.alternation_alert.sum()),'| abs side difference > 1:',int(r.side_difference.abs().gt(1).sum()),'| periods with unlinked issues:',int(r.unlinked_issue_rows.gt(0).sum()))
        print('Empty tails:',int(z.empty_tail.sum()),'| without tails:',int((~z.empty_tail).sum()),'| unknown FT trips:',len(u))
        print('Team TO mismatches:',int(t.turnover_difference.ne(0).sum()),'| max PPP sensitivity (per 100):',round(float((t.ppp_excluding_tails-t.ppp_including_tails).max()*100),3))
    bad=g.status.isin(['FAIL','ERROR'])
    if bad.any():print(g.loc[bad,['game_id','status','detail']].to_string(index=False))
    print('Output:',args.output);return int(bad.any())

if __name__=='__main__':raise SystemExit(main())
