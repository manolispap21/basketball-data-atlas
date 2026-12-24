"""Competition player comparisons from validated box scores (Part 3.8A)."""
import argparse
import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
import pandas as pd
from .player_stats import build_player_tables, aggregate_players
from .rapm_inventory import load_schedule, metadata


@dataclass(frozen=True)
class Policy:
    min_games: int = 3
    min_minutes: float = 60
    min_coverage: float = .8
    min_peers: int = 10
    def __post_init__(self):
        if self.min_games<1 or self.min_peers<2 or not 0<self.min_coverage<=1 or not np.isfinite(self.min_minutes) or self.min_minutes<=0:
            raise ValueError('INVALID_POLICY')

# (direction, meaning, minimum matched denominator); per40 denominator is minutes/40.
METRICS={**{k+'_per40':('high','volume',None) for k in ('points','reb_offensive','reb_defensive','reb_total','assists','steals','blocks','fg3_attempted')},
 'turnovers_per40':('low','context_dependent',None),
 'ts_pct':('high','efficiency',60), 'efg_pct':('high','efficiency',25),
 'fg2_pct':('high','efficiency',20), 'fg3_pct':('high','efficiency',15), 'ft_pct':('high','efficiency',15),
 'three_point_attempt_rate_pct':('high','role',25), 'ft_attempt_rate_pct':('high','role',25),
 'tov_pct':('low','efficiency',30), 'estimated_usg_pct':('high','role_estimated',30),
 'estimated_ast_pct':('high','creation_estimated',20), 'estimated_oreb_pct':('high','rebounding_estimated',20),
 'estimated_dreb_pct':('high','rebounding_estimated',20), 'estimated_blk_pct':('high','defense_estimated',20)}
POSITIONS={'PG':'G','SG':'G','G':'G','SF':'F','PF':'F','F':'F','C':'C'}


def position_fields(g):
    raw=sorted({str(v).strip().upper() for v in g.position.dropna() if str(v).strip()})
    known=[v for v in raw if v in POSITIONS]; families={POSITIONS[v] for v in known}
    exact=known[0] if len(raw)==len(known)==1 else None
    family=next(iter(families)) if len(families)==1 and len(raw)==len(known) else None
    status=('MISSING' if not raw else 'UNMAPPED' if len(raw)!=len(known) else 'CONFLICTING_FAMILY' if len(families)>1 else 'CONSISTENT' if exact else 'FAMILY_ONLY')
    return dict(position_exact=exact,position_family=family,position_status=status,positions_observed=json.dumps(raw),position_games=sum(1 for v in g.position.dropna() if str(v).strip().upper() in POSITIONS))


def player_totals(frames):
    """One observation per player/competition. Pool matched components across teams."""
    games=frames['player_game_stats'];stints=frames['player_competition_stats']
    if games.empty or stints.empty:raise ValueError('NO_PLAYER_DATA')
    if games.duplicated(['competition_id','game_id','player_id']).any():raise ValueError('DUPLICATE_PLAYER_GAME')
    if stints.duplicated(['competition_id','organisation_id','player_id']).any():raise ValueError('DUPLICATE_PLAYER_TEAM')
    cov=stints.set_index(['competition_id','organisation_id','player_id'])['team_player_box_coverage_pct']
    details=[]
    for (comp,pid),g in games.groupby(['competition_id','player_id'],sort=True):
        played=g[g.participation.eq('PLAYED')];use=played if not played.empty else g
        orgs=sorted(int(v) for v in use.organisation_id.unique());coverage=[cov.get((comp,org,pid),np.nan) for org in orgs]
        row=dict(competition_id=comp,player_id=pid,organisation_id=orgs[0] if len(orgs)==1 else None,
            team_count=len(orgs),organisation_ids=json.dumps(orgs),team_codes=json.dumps(sorted({str(v) for v in use.team_code.dropna()})),
            team_player_box_coverage_pct=min(coverage) if coverage and all(np.isfinite(coverage)) else np.nan,
            verified_minutes_games=int(played.minutes_reference_ok.eq(True).sum()))
        row.update(position_fields(played));details.append(row)
    a=aggregate_players(games.assign(organisation_id=0)).drop(columns=['organisation_id','position','team_id','team_code','team_name','jersey'])
    return a.merge(pd.DataFrame(details),on=['competition_id','player_id'],validate='one_to_one')


def base_reason(r,p):
    if r.games_played<p.min_games:return 'LOW_GAMES'
    if not np.isfinite(r.minutes) or r.minutes<p.min_minutes:return 'LOW_MINUTES'
    if r.seconds_played_games<p.min_coverage*r.games_played:return 'LOW_MINUTES_COVERAGE'
    if r.competition_box_coverage_pct<100*p.min_coverage:return 'LOW_COMPETITION_BOX_COVERAGE'
    if not np.isfinite(r.team_player_box_coverage_pct) or r.team_player_box_coverage_pct<100*p.min_coverage:return 'LOW_TEAM_BOX_COVERAGE'
    return 'ELIGIBLE'


def metric_reason(r,m,p):
    if r.base_status!='ELIGIBLE':return r.base_status
    if not np.isfinite(r[m]):return 'MISSING_METRIC'
    if r[m+'_games']<p.min_coverage*r.games_played:return 'LOW_METRIC_GAME_COVERAGE'
    den=r[m+'_denominator'];minimum=METRICS[m][2]
    if not np.isfinite(den) or den<=0:return 'MISSING_EXPOSURE'
    if den<(p.min_minutes/40 if minimum is None else minimum):return 'LOW_METRIC_EXPOSURE'
    if METRICS[m][1].endswith('_estimated') and r.verified_minutes_games<p.min_coverage*r.games_played:return 'LOW_VERIFIED_TIME_COVERAGE'
    return 'ELIGIBLE'


def shooting_benchmarks(a,q,p):
    if q.empty or q.duplicated(['competition_id','game_id','team_side']).any():raise ValueError('INVALID_PLAYER_QUALITY')
    if q.competition_id.nunique()!=1 or q.competition_id.iloc[0]!=a.competition_id.iloc[0]:raise ValueError('QUALITY_COMPETITION_MISMATCH')
    eligible=q.player_box_eligible.eq(True);side_coverage=float(eligible.mean());rows=[]
    for m in ('ts_pct','efg_pct'):
        n=a[m+'_numerator'];d=a[m+'_denominator'];matched=np.isfinite(n)&np.isfinite(d)&d.ge(0)
        ng=float(n[matched].sum());dg=float(d[matched].sum());played=int(a.games_played.sum());observed=int(a[m+'_games'].sum());coverage=observed/played if played else 0
        status=('LOW_TEAM_SIDE_COVERAGE' if side_coverage<p.min_coverage else 'LOW_SHOOTING_COVERAGE' if coverage<p.min_coverage else 'NO_EXPOSURE' if dg<=0 else 'ELIGIBLE')
        rows.append(dict(competition_id=int(a.competition_id.iloc[0]),metric=m,benchmark_pct=100*ng/dg if status=='ELIGIBLE' else np.nan,
          numerator=ng,denominator=dg,matched_player_games=observed,played_player_games=played,shooting_coverage_pct=100*coverage,
          eligible_team_sides=int(eligible.sum()),scheduled_team_sides=len(q),team_side_coverage_pct=100*side_coverage,status=status))
    return pd.DataFrame(rows)


def percentile_tables(a,p):
    rows=[]
    for m,(direction,interpretation,_) in METRICS.items():
        status=a[m+'_status']
        for scope,col in [('COMPETITION',None),('POSITION_FAMILY','position_family'),('POSITION_EXACT','position_exact')]:
            groups=[('ALL',a)] if col is None else a.groupby(col,dropna=False,sort=False)
            for group,g in groups:
                known=col is None or pd.notna(group)
                position_ok=g.position_games.ge(p.min_coverage*g.games_played) if col else pd.Series(True,index=g.index)
                valid=g.index[status.loc[g.index].eq('ELIGIBLE') & position_ok] if known else g.index[:0];n=len(valid)
                ranks=(a.loc[valid,m].rank(method='average',ascending=direction=='high')-.5)*100/n if n>=p.min_peers else pd.Series(dtype=float)
                for i in g.index:
                    reason=status.loc[i]
                    if not known:reason='POSITION_UNAVAILABLE'
                    elif not position_ok.loc[i]:reason='LOW_POSITION_COVERAGE'
                    elif reason=='ELIGIBLE' and n<p.min_peers:reason='LOW_PEER_COUNT'
                    rows.append(dict(competition_id=int(a.at[i,'competition_id']),player_id=int(a.at[i,'player_id']),scope=scope,peer_group=group if known else None,metric=m,direction=direction,interpretation=interpretation,value=a.at[i,m],peer_count=n,percentile=ranks.get(i,np.nan),status=reason))
    return pd.DataFrame(rows)


def build_comparison_tables(frames,meta,policy=Policy()):
    a=player_totals(frames).copy()
    if a.competition_id.nunique()!=1:raise ValueError('ONE_COMPETITION_REQUIRED')
    b=shooting_benchmarks(a,frames['player_analytics_quality'],policy)
    a['competition_box_coverage_pct']=b.team_side_coverage_pct.iloc[0]
    a['base_status']=[base_reason(r,policy) for r in a.itertuples()]
    statuses={}
    for m in METRICS:
        for col in (m,m+'_games',m+'_numerator',m+'_denominator'):
            if col not in a:raise ValueError('MISSING_PLAYER_SCHEMA:'+col)
        statuses[m+'_status']=a.apply(lambda r:metric_reason(r,m,policy),axis=1)
    a=pd.concat([a,pd.DataFrame(statuses,index=a.index)],axis=1)
    extra={}
    for m,short in [('ts_pct','ts'),('efg_pct','efg')]:
        row=b[b.metric.eq(m)].iloc[0]
        status=pd.Series(np.where(a[m+'_status'].ne('ELIGIBLE'),a[m+'_status'],row.status),index=a.index)
        extra['relative_'+short+'_status']=status
        valid=status.eq('ELIGIBLE');extra[short+'_benchmark_pct']=row.benchmark_pct
        extra['relative_'+short+'_percentage_points']=(a[m]-row.benchmark_pct).where(valid)
        if short=='ts':extra['true_shooting_added_points']=(a[m+'_numerator']-row.benchmark_pct/100*a[m+'_denominator']).where(valid)
    fields=('name','season','gender','age','type','zone','category','discipline','official','cohort_metadata_complete')
    extra.update({'competition_'+k:meta.get(k,None) for k in fields})
    a=pd.concat([a,pd.DataFrame(extra,index=a.index)],axis=1)
    ranks=percentile_tables(a,policy)
    keep='competition_id player_id organisation_id team_count organisation_ids team_codes first_name last_name position_exact position_family position_status positions_observed position_games games_played listed_games dnp_games unknown_games minutes minutes_per_game seconds_played_games verified_minutes_games team_player_box_coverage_pct competition_box_coverage_pct base_status'.split()
    keep+=['competition_'+k for k in fields]+ 'points fg_attempted fg2_attempted fg3_attempted ft_attempted reb_total assists steals blocks turnovers'.split()
    keep += [m+s for m in METRICS for s in ('','_numerator','_denominator','_games','_status')]
    keep += 'ts_benchmark_pct efg_benchmark_pct relative_ts_status relative_efg_status relative_ts_percentage_points relative_efg_percentage_points true_shooting_added_points'.split()
    return {'scouting_player_profiles':a[keep],'scouting_player_percentiles':ranks,'scouting_shooting_benchmarks':b}


def publish(tables,target,comp,policy,meta):
    target.mkdir(parents=True,exist_ok=True)
    manifest=dict(schema_version='1.0',analytics_type='scouting_comparison',competition_id=comp,created_utc=datetime.now(timezone.utc).isoformat(),source='validated_box_only_player_analytics',competition_metadata=meta,policy=asdict(policy),metric_definitions={m:{'direction':d,'interpretation':i,'min_denominator':e if e is not None else policy.min_minutes/40} for m,(d,i,e) in METRICS.items()},tables={})
    with TemporaryDirectory(dir=target) as tmp:
        stage=Path(tmp)
        for name,df in tables.items():
            file=name+'.csv';df.to_csv(stage/file,index=False,encoding='utf-8-sig');manifest['tables'][name]={'file':file,'rows':len(df)}
        (stage/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        (target/'manifest.json').unlink(missing_ok=True)
        for f in stage.glob('*.csv'):f.replace(target/f.name)
        (stage/'manifest.json').replace(target/'manifest.json')


def build_scouting_tables(data,comp,policy=Policy(),*,player_frames=None):
    data=Path(data);s=load_schedule(data/'metadata'/str(comp)/'schedule.csv',comp);meta=metadata(s)
    if meta['discipline']!='Basketball':raise ValueError('UNSUPPORTED_OR_UNKNOWN_DISCIPLINE')
    frames=build_player_tables(data,comp,box_only=True) if player_frames is None else player_frames
    q=frames['player_analytics_quality']
    completed=set(s.loc[s.status_code.isin(('VALID','CLOS')),'game_id'])
    if q.empty or set(q.game_id)!=completed or len(q)!=2*len(completed):raise ValueError('PLAYER_QUALITY_SCHEDULE_MISMATCH')
    return build_comparison_tables(frames,meta,policy),meta


def run(data,comp,policy=Policy()):
    data=Path(data);tables,meta=build_scouting_tables(data,comp,policy)
    target=data/'analytics'/'scouting'/'csv'/'competitions'/str(comp)
    publish(tables,target,comp,policy,meta)
    for name,df in tables.items():print(f'{name}: {len(df)} rows')
    p=tables['scouting_player_profiles'];r=tables['scouting_player_percentiles']
    print('Base status:',p.base_status.value_counts().to_dict());print('Eligible percentiles:',r[r.status.eq('ELIGIBLE')].groupby('scope').size().to_dict())
    print(tables['scouting_shooting_benchmarks'][['metric','benchmark_pct','team_side_coverage_pct','shooting_coverage_pct','status']].to_string(index=False));print('Output:',target)
    return tables


def main():
    from config import DATA_DIR
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('competition_id',type=int);p.add_argument('--data-dir',type=Path,default=DATA_DIR)
    p.add_argument('--min-games',type=int,default=3);p.add_argument('--min-minutes',type=float,default=60);p.add_argument('--min-coverage',type=float,default=.8);p.add_argument('--min-peers',type=int,default=10)
    a=p.parse_args();run(a.data_dir,a.competition_id,Policy(a.min_games,a.min_minutes,a.min_coverage,a.min_peers))

if __name__=='__main__':main()
