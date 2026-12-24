"""One row per team/game, period, and competition team; explicit source splits."""
import math
import pandas as pd
from .loaders import SIDES, STATS, read_game_table, schedule_games, load_snapshot
from .metrics import box_metrics, estimate_possessions, possession_metrics, finite, ratio
from .quality import validate_box, validate_periods, assess_possessions

SOURCES=('estimated','reconstructed_candidate','reconstructed_reference_checked','reconstructed_strict')


def game_rows(comp, game, teams, n_periods, assessment, schedule):
    minutes=40+5*(n_periods-4) if n_periods is not None else math.nan
    out=[]
    estimates={s:estimate_possessions(*(teams[s][k] for k in ('fg_attempted','reb_offensive','turnovers','ft_attempted'))) for s in SIDES}
    for side, other in (('A','B'),('B','A')):
        t,o=teams[side],teams[other]
        row=dict(competition_id=comp,game_id=game,team_side=side,game_date_time=schedule.get('game_date_time'),
                 round_name=schedule.get('round_round_name'), game_minutes=minutes,
                 win=int(t['points']>o['points']),loss=int(t['points']<o['points']),point_diff=t['points']-o['points'])
        for k in ('team_id','organisation_id','team_code','team_name',*STATS):
            row[k]=t.get(k,math.nan);row['opp_'+k]=o.get(k,math.nan)
        row.update(box_metrics(t,o));row.update({'opp_'+k:v for k,v in box_metrics(o,t).items()})
        row.update({k:v for k,v in assessment.items() if k not in ('counts','without_tails')})
        row['candidate_possessions_without_tails']=assessment['without_tails'].get(side,math.nan)
        row['candidate_opp_possessions_without_tails']=assessment['without_tails'].get(other,math.nan)
        for source in SOURCES:
            if source=='estimated':
                counts=estimates
            elif source=='reconstructed_candidate' or (source=='reconstructed_reference_checked' and assessment['possession_reference_checked']) or (source=='reconstructed_strict' and assessment['possession_eligible']):
                counts=assessment['counts']
            else:
                counts={}
            a,b=counts.get(side,math.nan),counts.get(other,math.nan)
            if not (finite(a) and finite(b) and a>0 and b>0): a=b=math.nan
            row[source+'_possessions']=a;row[source+'_opp_possessions']=b
            m=possession_metrics(t['points'],o['points'],t['turnovers'],o['turnovers'],a,b,minutes)
            row.update({source+'_'+k:v for k,v in m.items()})
        out.append(row)
    return out


def aggregate_teams(games):
    """Use totals, not means of percentages; require complete inputs for box metrics.
    Possession sources are aggregated only over matched eligible game pairs.
    A caller may filter game rows first for arbitrary splits.
    """
    out=[]
    if games.empty:return pd.DataFrame()
    for (comp,org),g in games.groupby(['competition_id','organisation_id'],sort=True):
        if g.team_id.dropna().nunique()>1:
            raise ValueError(f'Multiple team IDs for organisation {org} in {comp}')
        n=len(g)
        row=dict(competition_id=comp,organisation_id=org,games_played=n,
                 wins=int(g.win.sum()),losses=int(g.loss.sum()),win_pct=100*g.win.mean(),
                 point_diff=g.point_diff.sum(),point_diff_per_game=g.point_diff.mean())
        for k in ('team_id','team_code','team_name'):
            values=g[k].dropna();row[k]=values.iloc[-1] if len(values) else None
        for k in STATS:
            for col in (k,'opp_'+k):
                row[col]=g[col].sum(min_count=n)
                row[col+'_per_game']=ratio(row[col],n)
                row[col+'_games']=int(g[col].notna().sum())
        row.update(box_metrics(row,{k:row['opp_'+k] for k in STATS}))
        row.update({'opp_'+k:v for k,v in box_metrics({k:row['opp_'+k] for k in STATS},row).items()})
        for source in SOURCES:
            a,b=source+'_possessions',source+'_opp_possessions'
            sub=g[g[a].gt(0)&g[b].gt(0)]; size=len(sub)
            row[source+'_games']=size;row[source+'_coverage_pct']=100*size/n
            for col in (a,b):row[col]=sub[col].sum(min_count=1)
            row[source+'_points']=sub.points.sum(min_count=1)
            row[source+'_opp_points']=sub.opp_points.sum(min_count=1)
            # Ratings and pace have different eligibility: unknown game time
            # must not turn a correct rating into a fabricated 40-min pace.
            m=possession_metrics(row[source+'_points'],row[source+'_opp_points'],
              sub.turnovers.sum(min_count=max(1,size)),sub.opp_turnovers.sum(min_count=max(1,size)),row[a],row[b],math.nan)
            timed=sub[sub.game_minutes.gt(0)]
            m['pace']=ratio((timed[a].sum()+timed[b].sum())/2,timed.game_minutes.sum(),40)
            row[source+'_pace_games']=len(timed)
            row.update({source+'_'+k:v for k,v in m.items()})
        out.append(row)
    return pd.DataFrame(out)


def build_team_tables(data, comp, *, box_only=False):
    snapshot=None if box_only else load_snapshot(data,comp)
    games=[];period_rows=[];quality=[]
    schedule=schedule_games(data,comp)
    for rec in schedule.to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game)
        q=dict(competition_id=comp,game_id=game,box_eligible=False,period_eligible=False,
               team_a_organisation_id=rec.get('team_a_organisation_id'),team_b_organisation_id=rec.get('team_b_organisation_id'),
               statistic_status=rec.get('game_statistic_status_code'),pbp_status=rec.get('game_play_by_play_status_code'))
        try:
            box=read_game_table(path,'box_teams',comp,game)
            teams=validate_box(box,rec)
        except (ValueError, KeyError) as exc:
            q['box_reason']=str(exc);quality.append(q);continue
        q.update(box_eligible=True,box_reason='VERIFIED_SCORE_AND_IDENTITY')
        try:
            periods=read_game_table(path,'period_scores',comp,game)
            n=validate_periods(periods,teams)
        except (ValueError, KeyError):
            periods=pd.DataFrame();n=None
        q.update(period_eligible=n is not None,period_reason='VERIFIED' if n is not None else 'MISSING_OR_INCONSISTENT_PERIODS')
        assessment=assess_possessions(snapshot,game,teams,periods,n,rec)
        if box_only: assessment['possession_reason']='BOX_ONLY_REQUESTED'
        q.update({k:v for k,v in assessment.items() if k not in ('counts','without_tails')})
        for side in SIDES:
            q['candidate_possessions_'+side.lower()]=assessment['counts'].get(side,math.nan)
            q['candidate_without_tails_'+side.lower()]=assessment['without_tails'].get(side,math.nan)
        quality.append(q)
        games.extend(game_rows(comp,game,teams,n,assessment,rec))
        if n is not None:
            for p in range(1,n+1):
                group=periods[periods.period_number.eq(p)].set_index('team_side')
                for side,other in (('A','B'),('B','A')):
                    pts=group.loc[side,'points'];opp=group.loc[other,'points']
                    period_rows.append(dict(competition_id=comp,game_id=game,team_side=side,
                        organisation_id=teams[side]['organisation_id'],team_id=teams[side]['team_id'],
                        team_code=teams[side]['team_code'],opp_organisation_id=teams[other]['organisation_id'],
                        period_number=p,overtime=p>4,period_minutes=10 if p<=4 else 5,
                        points=pts,opp_points=opp,point_diff=pts-opp))
    games=pd.DataFrame(games)
    totals=aggregate_teams(games)
    if not totals.empty:
        scheduled=pd.concat([schedule.team_a_organisation_id,schedule.team_b_organisation_id]).value_counts()
        totals['scheduled_completed_games']=totals.organisation_id.map(scheduled)
        totals['box_coverage_pct']=100*totals.games_played/totals.scheduled_completed_games
    return {'team_game_stats':games,'team_competition_stats':totals,
            'team_period_stats':pd.DataFrame(period_rows),'team_analytics_quality':pd.DataFrame(quality)}
