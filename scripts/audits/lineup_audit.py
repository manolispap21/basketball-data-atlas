"""Offline period reconstruction audit and event state export."""
import argparse
from dataclasses import asdict
from collections import Counter
from pathlib import Path
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR
from reconstruction.lineups import reconstruct_lineups

RESOLVED = {'STARTERS','CONTINUITY','INFERRED'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition',type=int)
    parser.add_argument('--game',type=int)
    parser.add_argument('--output',type=Path,default=DATA_DIR/'reconstruction'/'lineups')
    args=parser.parse_args()
    pattern=f'{args.competition or "*"}/{args.game or "*"}/pbp.csv'
    paths=sorted(PROCESSED_DIR.glob(pattern))
    if not paths: parser.error('No local games matched')
    args.output.mkdir(parents=True,exist_ok=True)
    games,periods=[],[]
    for path in paths:
        comp,game=map(int,(path.parent.parent.name,path.parent.name))
        rec=dict(competition_id=comp,game_id=game,statistic_system=None,status='SKIP',resolved_periods=0,total_periods=0,detail='')
        target=args.output/str(comp)/str(game)/'event_lineups.csv'
        # Remove stale output from a previous run if current input fails/skips.
        if target.exists(): target.unlink()
        try:
            p=pd.read_csv(path,dtype={'action_id':'string'})
            if not p.empty:
                rec['statistic_system']=p.statistic_system.iloc[0]
                b=pd.read_csv(path.with_name('box_players.csv'))
                results,events=reconstruct_lineups(p,b)
                n=sum(r.status in RESOLVED for r in results)
                rec.update(status='RESOLVED' if n==len(results) else 'PARTIAL',resolved_periods=n,total_periods=len(results))
                for r in results:
                    periods.append(dict(competition_id=comp,game_id=game,statistic_system=rec['statistic_system'],**asdict(r)))
                target.parent.mkdir(parents=True,exist_ok=True)
                events.to_csv(target,index=False,encoding='utf-8-sig')
            else: rec['detail']='No play-by-play'
        except Exception as exc:
            rec.update(status='ERROR',detail=f'{type(exc).__name__}: {exc}')
        games.append(rec)
    g=pd.DataFrame(games); q=pd.DataFrame(periods)
    # Filter-specific report names avoid overwriting the full audit.
    suffix='' if args.competition is None and args.game is None else f'_{args.competition or "all"}_{args.game or "all"}'
    g.to_csv(args.output/f'game_audit{suffix}.csv',index=False,encoding='utf-8-sig')
    q.to_csv(args.output/f'period_audit{suffix}.csv',index=False,encoding='utf-8-sig')
    print('Games:',len(g),'| statuses:',dict(Counter(g.status)))
    if not q.empty:
        print('Team-periods:',len(q),'| statuses:',dict(Counter(q.status)))
        print(pd.crosstab(q.statistic_system,q.status).to_string())
    print('Output:',args.output)
    return int(g.status.eq('ERROR').any())

if __name__=='__main__':
    raise SystemExit(main())
