"""Possession outcome profiles, independent of lineup availability."""
from pathlib import Path
import json
import pandas as pd
from .loaders import TABLES, load_snapshot, schedule_games, read_game_table
from .quality import assess_possessions, validate_box, validate_periods, integer

BASE=['competition_id','game_id','organisation_id','opponent_organisation_id','team_code','direction','sample','dimension','bucket']
VAL=['possessions','points','scoring_possessions','seconds','fga','fta','turnovers','oreb']
FACT=['competition_id','game_id','period_number','possession_id','organisation_id','opponent_organisation_id','team_code','opponent_team_code','points','duration_seconds','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds','start_reason','end_reason','origin','confidence','empty_tail','supported','conservative']

def load_source(data,comp,source_csv):
    if not source_csv:return load_snapshot(data,comp)
    root=data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)
    m=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    if m['competition_id']!=comp or m['schema_version']!='1.0':raise ValueError('SNAPSHOT_IDENTITY')
    frames={}
    for name in TABLES:
        d=pd.read_csv(root/(name+'.csv'))
        if len(d)!=m['tables'][name]['rows'] or not d.competition_id.eq(comp).all():raise ValueError('SNAPSHOT_ROWS_'+name)
        frames[name]={int(k):g for k,g in d.groupby('game_id')}
    if set(frames['game_manifest'])!=set(m['game_ids']):raise ValueError('SNAPSHOT_GAME_IDS')
    return frames

def duration_bucket(seconds):
    if seconds<=4:return '00-04'
    if seconds<=8:return '05-08'
    if seconds<=14:return '09-14'
    if seconds<=24:return '15-24'
    return '25+'

def origin(previous,current):
    # No inference across periods, discontinuities, uncertain or empty possessions.
    if previous is None or previous.period_number!=current.period_number or previous.possession_id+1!=current.possession_id or previous.end_elapsed!=current.start_elapsed or previous.offense_team_side==current.offense_team_side or previous.confidence!='SUPPORTED' or current.confidence!='SUPPORTED' or previous.start_reason=='EXPECTED_TAIL' or current.start_reason=='EXPECTED_TAIL':return 'UNKNOWN'
    return {'TURNOVER':'AFTER_OPPONENT_TURNOVER','DEFENSIVE_REBOUND':'AFTER_DEFENSIVE_REBOUND','MADE_FIELD_GOAL':'AFTER_OPPONENT_MADE_FG','MADE_FINAL_FT':'AFTER_OPPONENT_MADE_FT'}.get(previous.end_reason,'OTHER_CONTROL_CHANGE')

def validate_ledger(p,e):
    """Reconcile every allocated possession, not only the game score."""
    idx=p.set_index('possession_id');linked=e[e.possession_id.notna()]
    if not set(linked.possession_id)<=set(idx.index):raise ValueError('UNKNOWN_EVENT_POSSESSION')
    if not linked.period_number.eq(linked.possession_id.map(idx.period_number)).all():raise ValueError('EVENT_POSSESSION_PERIOD')
    scored=e[e.point_allocation.eq('POSSESSION')]
    if scored.possession_id.isna().any():raise ValueError('UNLINKED_POSSESSION_SCORE')
    if not e.loc[~e.point_allocation.isin(['POSSESSION','TECHNICAL']),['points_a','points_b']].eq(0).all().all():raise ValueError('UNALLOCATED_EVENT_POINTS')
    sums=scored.groupby('possession_id')[['points_a','points_b']].sum().reindex(idx.index,fill_value=0)
    a=idx.offense_team_side.eq('A')
    if not sums.points_a.where(a,sums.points_b).eq(idx.points).all() or not sums.points_b.where(a,sums.points_a).eq(0).all():raise ValueError('POSSESSION_EVENT_SCORE_MISMATCH')
    for col,codes in [('field_goal_attempts',['P2','P3']),('free_throw_attempts',['FT']),('turnovers',['TO','TTO'])]:
        x=e[e.action_code.isin(codes)&~e.point_allocation.eq('TECHNICAL')]
        if x.possession_id.isna().any():raise ValueError('UNLINKED_'+col)
        n=x.groupby('possession_id').size().reindex(idx.index,fill_value=0)
        if not n.eq(idx[col]).all():raise ValueError('POSSESSION_EVENT_COUNT_MISMATCH_'+col)

def facts_for_game(comp,game,teams,p,pq):
    p=p.sort_values('possession_id');q=pq.set_index('possession_id');out=[];previous=None
    for r in p.itertuples():
        fields=['points','duration_seconds','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds','start_elapsed','end_elapsed','possession_id']
        if not all(integer(getattr(r,k)) for k in fields) or r.end_elapsed-r.start_elapsed!=r.duration_seconds:raise ValueError('INVALID_PROFILE_POSSESSION_VALUES')
        z=q.loc[r.possession_id]
        if z.points!=r.points or z.duration_seconds!=r.duration_seconds:raise ValueError('QUALITY_VALUE_MISMATCH')
        a=teams[r.offense_team_side];b=teams['B' if r.offense_team_side=='A' else 'A'];tail=bool(z.empty_tail)
        out.append(dict(competition_id=comp,game_id=game,period_number=r.period_number,possession_id=r.possession_id,organisation_id=a['organisation_id'],opponent_organisation_id=b['organisation_id'],team_code=a['team_code'],opponent_team_code=b['team_code'],points=r.points,duration_seconds=r.duration_seconds,field_goal_attempts=r.field_goal_attempts,free_throw_attempts=r.free_throw_attempts,turnovers=r.turnovers,offensive_rebounds=r.offensive_rebounds,start_reason=r.start_reason,end_reason=r.end_reason,origin=origin(previous,r),confidence=r.confidence,empty_tail=tail,supported=r.confidence=='SUPPORTED' and not tail,conservative=z.conservative_candidate==True and r.confidence=='SUPPORTED' and not tail))
        previous=r
    return out

def profile(facts):
    rows=[]
    for r in facts:
        samples=['candidate']+(['supported'] if r['supported'] else [])+(['conservative'] if r['conservative'] else [])
        dims=[('TOTAL','ALL'),('POINTS',str(r['points'])),('END',r['end_reason']),('START',r['start_reason']),('DURATION',duration_bucket(r['duration_seconds'])),('ORIGIN',r['origin']),('OREB','WITH_OREB' if r['offensive_rebounds'] else 'NO_OREB')]
        for direction,org,opp,code in [('OFF',r['organisation_id'],r['opponent_organisation_id'],r['team_code']),('DEF',r['opponent_organisation_id'],r['organisation_id'],r['opponent_team_code'])]:
            for sample in samples:
                for dim,bucket in dims:
                    rows.append((r['competition_id'],r['game_id'],org,opp,code,direction,sample,dim,bucket,1,r['points'],int(r['points']>0),r['duration_seconds'],r['field_goal_attempts'],r['free_throw_attempts'],r['turnovers'],r['offensive_rebounds']))
    df=pd.DataFrame(rows,columns=BASE+VAL);out={}
    for level,keys in [('game',BASE),('competition',[k for k in BASE if k not in ('game_id','opponent_organisation_id')])]:
        g=df.groupby(keys,dropna=False);t=g[VAL].sum().reset_index();t['represented_games']=g.game_id.nunique().to_numpy();den=t.groupby([k for k in keys if k!='bucket'],dropna=False).possessions.transform('sum');p=t.possessions.where(t.possessions>0)
        t['share_pct']=100*t.possessions/den.where(den>0);t['ppp']=t.points/p;t['floor_pct']=100*t.scoring_possessions/p;t['empty_pct']=100-t.floor_pct;t['points_per_scoring_possession']=t.points/t.scoring_possessions.where(t.scoring_possessions>0);t['seconds_per_possession']=t.seconds/p;t['turnovers_per100']=100*t.turnovers/p
        out['possession_profile_'+level+'_stats']=t
    return out

def build_possession_profile_tables(data,comp,*,source_csv=False):
    data=Path(data);snapshot=load_source(data,comp,source_csv);facts=[];quality=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game);q=dict(competition_id=comp,game_id=game,eligible=False,reason='UNAVAILABLE',candidate_count=None,supported_count=None,conservative_count=None,technical_points_a=None,technical_points_b=None)
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams)
            result=assess_possessions(snapshot,game,teams,periods,n,rec)
            if not result['possession_reference_checked']:raise ValueError(result['possession_reason'])
            p=snapshot['possessions'][game];e=snapshot['event_possessions'][game];validate_ledger(p,e);f=facts_for_game(comp,game,teams,p,snapshot['possession_quality'][game]);tech=e[e.point_allocation.eq('TECHNICAL')]
            q.update(eligible=True,reason=result['possession_reason'],candidate_count=len(f),supported_count=sum(r['supported'] for r in f),conservative_count=sum(r['conservative'] for r in f),technical_points_a=int(tech.points_a.sum()),technical_points_b=int(tech.points_b.sum()));facts.extend(f)
        except (ValueError,KeyError,TypeError,AttributeError) as exc:q['reason']=str(exc)
        quality.append(q)
    out=profile(facts);out['possession_profile_events']=pd.DataFrame(facts,columns=FACT);out['possession_profile_quality']=pd.DataFrame(quality);return out
