"""Offline batch quality gate. Recomputes lineups/stints from processed data."""
import argparse
from pathlib import Path
from collections import Counter
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR, RAW_DIR
from collectors.raw_storage import raw_path, read_raw, validate_identity
from reconstruction.validation import validate_game


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--competition',type=int)
    ap.add_argument('--game',type=int)
    ap.add_argument('--tolerance-seconds',type=int,default=2)
    ap.add_argument('--output',type=Path,default=DATA_DIR/'reconstruction'/'validation')
    a=ap.parse_args()
    if a.tolerance_seconds<0: ap.error('Tolerance must be non-negative')
    paths=sorted(PROCESSED_DIR.glob(f'{a.competition or "*"}/{a.game or "*"}/pbp.csv'))
    if not paths: ap.error('No local games matched')
    games,teams,players,unresolved=[],[],[],[]
    for path in paths:
        comp,game=map(int,(path.parent.parent.name,path.parent.name))
        ids=dict(competition_id=comp,game_id=game)
        try:
            p=pd.read_csv(path,dtype={'action_id':'string'})
            if p.empty:
                games.append(dict(**ids,status='SKIP',issues='NO_PBP'));continue
            b,t,q=(pd.read_csv(path.with_name(n+'.csv')) for n in ('box_players','box_teams','period_scores'))
            raw=raw_path(RAW_DIR/str(comp)/str(game))
            metadata=None
            if raw.exists():
                obj=read_raw(raw);validate_identity(obj,comp,game);metadata=obj['game']
            g,ts,ps,us=validate_game(p,b,t,q,metadata,a.tolerance_seconds)
            games.append(dict(**ids,statistic_system=p.statistic_system.iloc[0],**g))
            teams.extend(dict(**ids,**r) for r in ts)
            players.append(ps)
            unresolved.extend(dict(**ids,**r) for r in us)
        except Exception as exc:
            games.append(dict(**ids,status='ERROR',issues=f'{type(exc).__name__}: {exc}'))
    a.output.mkdir(parents=True,exist_ok=True)
    suffix='' if a.competition is None and a.game is None else f'_{a.competition or "all"}_{a.game or "all"}'
    g=pd.DataFrame(games); t=pd.DataFrame(teams); p=pd.concat(players,ignore_index=True) if players else pd.DataFrame(); u=pd.DataFrame(unresolved,columns=['competition_id','game_id','period_number','team_side','status','transition_candidates','actor_candidates','min_actor_conflicts','conflict_event_indices'])
    for n,f in [('game_quality',g),('team_quality',t),('player_quality',p),('unresolved_periods',u)]:
        f.to_csv(a.output/f'{n}{suffix}.csv',index=False,encoding='utf-8-sig')
    print('Games:',len(g),'| statuses:',dict(Counter(g.status)))
    if not t.empty:
        print('Teams:',len(t),'| statuses:',dict(Counter(t.status)))
        print('Unresolved team-periods:',len(u),'| statuses:',dict(Counter(u.status)))
        print('Partial teams with residual bound violations:',int((~t.complete&((t.residual_seconds_violations.fillna(0)>0)|(t.residual_pm_violations.fillna(0)>0))).sum()))
        print('Clock flags:',int(g.clock_flags.fillna('').ne('').sum()),'| actual overtime games:',int(g.overtime_periods.gt(0).sum()))
    bad=g.status.isin(['FAIL','ERROR'])
    if bad.any(): print(g.loc[bad,['competition_id','game_id','status','issues']].to_string(index=False))
    print('Output:',a.output)
    return int(bad.any())

if __name__=='__main__': raise SystemExit(main())
