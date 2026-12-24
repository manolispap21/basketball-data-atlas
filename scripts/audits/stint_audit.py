"""Build stints offline and report preliminary, independent box-score comparisons."""
import argparse
from pathlib import Path
from collections import Counter
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR
from reconstruction.stints import build_stints, player_totals, integer


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--competition',type=int)
    ap.add_argument('--game',type=int)
    ap.add_argument('--output',type=Path,default=DATA_DIR/'reconstruction'/'stints')
    args=ap.parse_args()
    paths=sorted(PROCESSED_DIR.glob(f'{args.competition or "*"}/{args.game or "*"}/pbp.csv'))
    if not paths: ap.error('No local games matched')
    args.output.mkdir(parents=True,exist_ok=True)
    games, players, periods = [], [], []
    for path in paths:
        comp,game=map(int,(path.parent.parent.name,path.parent.name))
        rec=dict(competition_id=comp,game_id=game,status='SKIP',detail='No PBP')
        target=args.output/str(comp)/str(game)/'stints.csv'
        if target.exists(): target.unlink()
        try:
            p=pd.read_csv(path,dtype={'action_id':'string'})
            if not p.empty:
                b=pd.read_csv(path.with_name('box_players.csv'))
                t=pd.read_csv(path.with_name('box_teams.csv'))
                q=pd.read_csv(path.with_name('period_scores.csv'))
                s,d=build_stints(p,b)
                expected={(int(r.period_number),r.team_side):integer(r.points,'period points') for r in q.itertuples(index=False)}
                actual={(int(r.period_number),side):getattr(r,f'points_{side.lower()}') for r in d.itertuples(index=False) for side in ('A','B')}
                if expected != actual or len(d)<4:
                    raise ValueError('Period scores or period count do not reconcile')
                final={r.team_side:integer(r.score,'final score') for r in t.itertuples(index=False)}
                if final != {side:int(s[f'points_{side.lower()}'].sum()) for side in ('A','B')}:
                    raise ValueError('Final score mismatch')
                a=player_totals(s,b)
                for side in ('A','B'):
                    g=a.loc[a.team_side.eq(side)]
                    known=s.loc[s[f'lineup_{side.lower()}'].notna()]
                    if g.known_seconds.sum()!=5*known.duration_seconds.sum() or g.known_plus_minus.sum()!=5*known.plus_minus_a.sum()*(1 if side=='A' else -1):
                        raise ValueError('Player conservation mismatch')
                full=bool(a.complete.all())
                rec.update(status='COMPLETE' if full else 'PARTIAL',detail='',statistic_system=p.statistic_system.iloc[0],
                           stints=len(s),zero_duration=int(s.duration_seconds.eq(0).sum()),game_seconds=int(s.duration_seconds.sum()),
                           both_known_seconds=int(s.loc[s.lineup_a.notna()&s.lineup_b.notna(),'duration_seconds'].sum()),
                           clock_reversals=int(d.clock_reversals.sum()),clock_adjusted_events=int(s.clock_adjusted_events.sum()),
                           unobserved_tail_seconds=int(d.unobserved_tail_seconds.sum()),missing_end_markers=int((~d.end_marker).sum()),
                           max_seconds_error=pd.to_numeric(a.seconds_error).abs().max(),max_pm_error=pd.to_numeric(a.plus_minus_error).abs().max())
                # Preserve actual output only after structural checks succeed.
                target.parent.mkdir(parents=True,exist_ok=True)
                s.to_csv(target,index=False,encoding='utf-8-sig')
                players.append(a);periods.append(d)
        except Exception as exc:
            rec.update(status='ERROR',detail=f'{type(exc).__name__}: {exc}')
        games.append(rec)
    suffix='' if args.competition is None and args.game is None else f'_{args.competition or "all"}_{args.game or "all"}'
    g=pd.DataFrame(games); a=pd.concat(players,ignore_index=True) if players else pd.DataFrame(); d=pd.concat(periods,ignore_index=True) if periods else pd.DataFrame()
    for name,frame in [('game_audit',g),('player_reconstruction',a),('period_clock_audit',d)]:
        frame.to_csv(args.output/f'{name}{suffix}.csv',index=False,encoding='utf-8-sig')
    print('Games:',len(g),'| statuses:',dict(Counter(g.status)))
    if not a.empty:
        print('Stints:',int(g.stints.sum()),'| zero duration:',int(g.zero_duration.sum()))
        print('Both lineups known (seconds):',int(g.both_known_seconds.sum()),'/',int(g.game_seconds.sum()))
        print('Clock reversals:',int(g.clock_reversals.sum()),'| adjusted events:',int(g.clock_adjusted_events.sum()),'| unobserved tail seconds:',int(g.unobserved_tail_seconds.sum()))
        for col in ('seconds_error','plus_minus_error'):
            x=a[col].dropna().abs()
            print(col, '| comparable:',len(x),'| exact:',int(x.eq(0).sum()),'| <=2:',int(x.le(2).sum()),'| MAE:',round(x.mean(),3),'| max:',x.max())
    if g.status.eq('ERROR').any(): print(g.loc[g.status.eq('ERROR'),['competition_id','game_id','detail']].to_string(index=False))
    print('Output:',args.output)
    return int(g.status.eq('ERROR').any())

if __name__=='__main__': raise SystemExit(main())
