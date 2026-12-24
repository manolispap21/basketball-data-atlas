"""Rebuild possession/lineup links offline and audit conservation."""
import argparse
from collections import Counter
from pathlib import Path
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR
from reconstruction.possession_lineups import reconstruct_possession_lineups


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition',type=int);parser.add_argument('--game',type=int)
    parser.add_argument('--output',type=Path,default=DATA_DIR/'reconstruction'/'possession_lineups')
    args=parser.parse_args();paths=sorted(PROCESSED_DIR.glob(f'{args.competition or "*"}/{args.game or "*"}/pbp.csv'))
    if not paths:parser.error('No local games matched')
    args.output.mkdir(parents=True,exist_ok=True);records=[]
    names=('possession_stints','event_stints','possession_coverage')
    for path in paths:
        comp,game=map(int,(path.parent.parent.name,path.parent.name));target=args.output/str(comp)/str(game)
        rec=dict(competition_id=comp,game_id=game,status='SKIP',detail='No PBP')
        for name in names:
            f=target/f'{name}.csv'
            if f.exists():f.unlink()
        try:
            pbp=pd.read_csv(path,dtype={'action_id':'string'})
            if not pbp.empty:
                box=pd.read_csv(path.with_name('box_players.csv'))
                s,e,c=reconstruct_possession_lineups(pbp,box)
                if list(e.event_index)!=list(pbp.event_index):raise ValueError('Event coverage mismatch')
                if c.empty:raise ValueError('No candidate possessions')
                rec.update(status='PASS',detail='',events=len(e),possessions=len(c),segments=len(s),
                    multiple_segments=int(c.segments.gt(1).sum()),multiple_positive_time_segments=int(c.positive_time_segments.gt(1).sum()),
                    event_only_segments=int(c.event_only_segments.sum()),zero_duration_possessions=int(c.duration_seconds.eq(0).sum()),
                    all_lineups_known=int(c.both_known_all_segments.sum()),ot_inferred_possessions=int(c.has_ot_inference.sum()),
                    no_segments=int(c.segments.eq(0).sum()),candidate_seconds=int(c.duration_seconds.sum()),
                    both_known_seconds=int(c.both_known_seconds.sum()),candidate_points=int(c.points.sum()),
                    both_known_points=int(c.both_known_points.sum()),technical_points=int(e.loc[e.point_allocation.eq('TECHNICAL'),['points_a','points_b']].sum().sum()),
                    terminal_linked=int(c.terminal_stint_id.notna().sum()),terminal_known=int(c.terminal_lineups_known.sum()),
                    review_possessions=int(c.possession_confidence.eq('REVIEW').sum()),
                    supported_all_known=int((c.possession_confidence.eq('SUPPORTED')&c.both_known_all_segments).sum()))
                target.mkdir(parents=True,exist_ok=True)
                for name,frame in zip(names,(s,e,c)):frame.to_csv(target/f'{name}.csv',index=False,encoding='utf-8-sig')
        except Exception as exc:rec.update(status='ERROR',detail=f'{type(exc).__name__}: {exc}')
        records.append(rec)
    g=pd.DataFrame(records);suffix='' if args.competition is None and args.game is None else f'_{args.competition or "all"}_{args.game or "all"}'
    g.to_csv(args.output/f'game_audit{suffix}.csv',index=False,encoding='utf-8-sig')
    print('Games:',len(g),'| statuses:',dict(Counter(g.status)))
    for col in g.select_dtypes('number').columns:
        if col not in ('game_id','competition_id'):print(f'{col}: {int(g[col].sum())}')
    if g.status.eq('ERROR').any():print(g.loc[g.status.eq('ERROR'),['competition_id','game_id','detail']].to_string(index=False))
    print('Output:',args.output)
    return int(g.status.eq('ERROR').any())

if __name__=='__main__':raise SystemExit(main())
