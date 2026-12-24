"""Offline audit of candidate possessions (not official possession truth)."""
import argparse
from collections import Counter
from pathlib import Path
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR
from reconstruction.possessions import reconstruct_possessions

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--competition',type=int);ap.add_argument('--game',type=int);ap.add_argument('--output',type=Path,default=DATA_DIR/'reconstruction'/'possessions');args=ap.parse_args()
    paths=sorted(PROCESSED_DIR.glob(f'{args.competition or "*"}/{args.game or "*"}/pbp.csv'))
    if not paths:ap.error('No local games matched')
    args.output.mkdir(parents=True,exist_ok=True);games=[];allissues=[];teams=[];ends=Counter()
    for path in paths:
        comp,game=map(int,(path.parent.parent.name,path.parent.name));rec=dict(competition_id=comp,game_id=game,status='SKIP',detail='No PBP');target=args.output/str(comp)/str(game)
        for name in ('possessions.csv','event_possessions.csv','issues.csv'):
            if (target/name).exists():(target/name).unlink()
        try:
            p=pd.read_csv(path,dtype={'action_id':'string'})
            if not p.empty:
                a,b,c=reconstruct_possessions(p);ref=pd.read_csv(path.with_name('box_teams.csv'))
                if list(b.event_index)!=list(p.event_index):raise ValueError('Event coverage mismatch')
                if a.empty:raise ValueError('No candidate possessions')
                issues=len(c); mismatches=[]; score_match=True; period_match=True
                if (a.duration_seconds<0).any() or (a.start_elapsed.iloc[1:].to_numpy()<a.end_elapsed.iloc[:-1].to_numpy()).any():raise ValueError('Overlapping or negative possession interval')
                if not set(b.possession_id.dropna().astype(int)).issubset(set(a.possession_id)):raise ValueError('Invalid event possession ID')
                for col,codes in [('field_goal_attempts',('P2','P3')),('turnovers',('TO','TTO'))]:
                    for side in ('A','B'):
                        if int(a.loc[a.offense_team_side.eq(side),col].sum())!=int((p.action_code.isin(codes)&p.team_side.eq(side)).sum()):raise ValueError(f'{col} conservation failed')
                for side in ('A','B'):
                    attempts=int(a.loc[a.offense_team_side.eq(side),'free_throw_attempts'].sum())+int((b.point_allocation.eq('TECHNICAL')&b.team_side.eq(side)&b.action_code.eq('FT')).sum())
                    if attempts!=int((p.action_code.eq('FT')&p.team_side.eq(side)).sum()):raise ValueError('FT conservation failed')
                q=pd.read_csv(path.with_name('period_scores.csv'))
                expected_keys={(int(period),side) for period in p.period_number.unique() for side in ('A','B')}
                period_match=(not q.duplicated(['period_number','team_side']).any() and set(zip(q.period_number,q.team_side))==expected_keys)
                if len(ref)!=2 or set(ref.team_side)!={'A','B'}:raise ValueError('Invalid team reference rows')
                game_teams=[]
                for z in q.itertuples(index=False):
                    if z.team_side not in ('A','B') or pd.isna(z.points):period_match=False;continue
                    if int(b.loc[b.period_number.eq(z.period_number),f'points_{z.team_side.lower()}'].sum())!=z.points:period_match=False
                if not period_match:mismatches.append('period scores')
                for side in ('A','B'):
                    z=a[a.offense_team_side.eq(side)];r=ref[ref.team_side.eq(side)].iloc[0];tech=int(b.loc[b.point_allocation.eq('TECHNICAL'),f'points_{side.lower()}'].sum());pts=int(z.points.sum());score_match &= pts+tech==r.points
                    fg=int(z.field_goal_attempts.sum());ft=int((b.action_code.eq('FT')&b.team_side.eq(side)).sum());to=int(z.turnovers.sum())
                    for label,actual,official in [('points',pts+tech,r.points),('FGA',fg,r.fg_attempted),('FTA',ft,r.ft_attempted),('TO',to,r.turnovers)]:
                        if pd.isna(official) or actual!=official:mismatches.append(f'{side} {label}: {actual} vs {official}')
                    est=r.fg_attempted-r.reb_offensive+r.turnovers+0.44*r.ft_attempted
                    game_teams.append(dict(competition_id=comp,game_id=game,team_side=side,possessions=len(z),supported=int(z.confidence.eq('SUPPORTED').sum()),review=int(z.confidence.eq('REVIEW').sum()),points=pts,technical_points=tech,official_points=r.points,estimated_possessions=est,difference=len(z)-est,field_goal_attempts=fg,official_fga=r.fg_attempted,free_throw_attempts=ft,official_fta=r.ft_attempted,turnovers=to,official_turnovers=r.turnovers,turnover_difference=to-r.turnovers,empty_tails=int(z.start_reason.eq('EXPECTED_TAIL').sum())))
                target.mkdir(parents=True,exist_ok=True)
                for name,frame in [('possessions.csv',a),('event_possessions.csv',b),('issues.csv',c)]:frame.to_csv(target/name,index=False,encoding='utf-8-sig')
                if not c.empty:allissues.append(c)
                ends.update(a.end_reason);teams.extend(game_teams)
                rec.update(status='REVIEW_REFERENCE' if mismatches else 'REVIEW' if issues else 'STRUCTURAL_PASS',detail='; '.join(mismatches),statistic_system=p.statistic_system.iloc[0],events=len(b),possessions=len(a),review=int(a.confidence.eq('REVIEW').sum()),issues=issues,technical_points=int(b.loc[b.point_allocation.eq('TECHNICAL'),['points_a','points_b']].sum().sum()),score_match=score_match,period_score_match=period_match,candidate_seconds=int(a.duration_seconds.sum()),game_seconds=int(600*min(p.period_number.max(),4)+300*max(0,p.period_number.max()-4)),empty_tails=int(a.start_reason.eq('EXPECTED_TAIL').sum()))
        except Exception as exc:rec.update(status='ERROR',detail=f'{type(exc).__name__}: {exc}')
        games.append(rec)
    g=pd.DataFrame(games);team=pd.DataFrame(teams);issues=pd.concat(allissues,ignore_index=True) if allissues else pd.DataFrame();suffix='' if args.competition is None and args.game is None else f'_{args.competition or "all"}_{args.game or "all"}'
    for n,f in [('game_audit',g),('team_audit',team),('issues',issues)]:f.to_csv(args.output/f'{n}{suffix}.csv',index=False,encoding='utf-8-sig')
    print('Games:',len(g),'| statuses:',dict(Counter(g.status)))
    if not team.empty:
        print('Events:',int(g.events.sum()),'| candidate possessions:',int(g.possessions.sum()),'| review:',int(g.review.sum()),'| technical points:',int(g.technical_points.sum()))
        print('Score matches:',int(g.score_match.eq(True).sum()),'| period score matches:',int(g.period_score_match.eq(True).sum()),'| end reasons:',dict(ends));print('Candidate seconds:',int(g.candidate_seconds.sum()),'/',int(g.game_seconds.sum()),'| empty tails:',int(g.empty_tails.sum()));print('Team turnover reference mismatches:',int(team.turnover_difference.ne(0).sum()));print('Issues:',dict(Counter(issues.get('issue',[]))));print('Mean candidates per team:',round(team.possessions.mean(),2),'| mean box estimate:',round(team.estimated_possessions.mean(),2))
    if g.status.eq('ERROR').any():print(g.loc[g.status.eq('ERROR'),['competition_id','game_id','detail']].to_string(index=False))
    print('Output:',args.output);return int(g.status.eq('ERROR').any())
if __name__=='__main__':raise SystemExit(main())
