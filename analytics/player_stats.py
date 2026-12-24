"""Offline player box analytics with team context and explicit coverage."""
import math
import pandas as pd
from .loaders import read_game_table, schedule_games
from .quality import integer
from .metrics import finite, ratio
from .team_stats import build_team_tables, SOURCES
from .player_metrics import COUNTS, TOTALS, components, add_rates, game_score, scale

NAN=math.nan
SHOTS=('points','fg_made','fg_attempted','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted')
META=('first_name','last_name','jersey','position','team_id','team_code','team_name')


def flag(v):
    if pd.isna(v):return None
    if str(v).strip().lower() in ('true','1','1.0'):return True
    if str(v).strip().lower() in ('false','0','0.0'):return False
    return None


def clean_player(raw):
    p={k:float(raw[k]) if integer(raw.get(k)) else NAN for k in (*COUNTS,'seconds_played')}
    for k in ('efficiency','plus_minus'):
        p[k]=float(raw[k]) if finite(raw.get(k)) and float(raw[k]).is_integer() else NAN
    for k in ('fg','fg2','fg3','ft'):
        m,a=p[k+'_made'],p[k+'_attempted']
        if finite(m) and finite(a) and m>a:raise ValueError('PLAYER_MAKES_EXCEED_ATTEMPTS')
    for total,parts in [('points',(('fg2_made',2),('fg3_made',3),('ft_made',1))),('fg_made',(('fg2_made',1),('fg3_made',1))),('fg_attempted',(('fg2_attempted',1),('fg3_attempted',1))),('reb_total',(('reb_offensive',1),('reb_defensive',1)))]:
        if finite(p[total]) and all(finite(p[k]) for k,w in parts) and p[total]!=sum(p[k]*w for k,w in parts):raise ValueError('PLAYER_BOX_ARITHMETIC')
    reported=flag(raw.get('has_played')); starter=flag(raw.get('is_starter'))
    evidence=any(finite(p[k]) and p[k]>0 for k in (*COUNTS,'seconds_played')) or (finite(p['plus_minus']) and p['plus_minus']!=0) or starter is True
    if reported is True or evidence:status='PLAYED'
    elif reported is False and p['seconds_played']==0 and all(finite(p[k]) and p[k]==0 for k in COUNTS):status='DNP'
    else:status='UNKNOWN'
    p.update(participation=status,reported_has_played=reported,participation_flag_conflict=reported is False and evidence,is_starter=starter)
    return p


def process_side(raw,t):
    """Fail a team-side for identity/contradictory shooting; time and PM gated separately."""
    if raw.empty:raise ValueError('NO_PLAYER_BOX')
    if not raw.organisation_id.eq(t['organisation_id']).fillna(False).all():raise ValueError('PLAYER_TEAM_MISMATCH')
    if not raw.player_id.map(lambda v:integer(v) and v>0).all() or raw.player_id.duplicated().any():raise ValueError('INVALID_PLAYER_ID')
    cleaned=[clean_player(r) for r in raw.to_dict('records')]
    for k in SHOTS:
        vals=[p[k] for p in cleaned]
        if finite(t[k]) and all(finite(v) for v in vals) and sum(vals)!=t[k]:raise ValueError('PLAYER_TEAM_SHOOTING_MISMATCH:'+k)
    # Team-only rebounds/turnovers are explicitly accounted for, not treated as player errors.
    reconciliation={}
    for k in ('reb_offensive','reb_defensive','reb_total','turnovers'):
        vals=[p[k] for p in cleaned]; team_only=t.get('team_'+k,NAN)
        reconciliation[k]=t[k]-team_only-sum(vals) if all(finite(v) for v in [t[k],team_only,*vals]) else NAN
    minutes=t['game_minutes']; seconds=[p['seconds_played'] for p in cleaned]
    time_gap=sum(seconds)-minutes*300 if finite(minutes) and all(finite(s) for s in seconds) else NAN
    # FLS precision allows one second of rounding per listed player. Historical whole minutes are coarse.
    coarse=all(finite(s) and s%60==0 for s in seconds)
    time_ok=finite(time_gap) and abs(time_gap)<=len(cleaned) and not coarse
    pm=[p['plus_minus'] for p in cleaned]; pm_gap=sum(pm)-5*t['point_diff'] if all(finite(v) for v in pm) else NAN
    pm_ok=finite(pm_gap) and pm_gap==0 and any(v!=0 for v in pm)
    starts=sum(p['is_starter'] is True for p in cleaned)
    starters_ok=starts==5 and all(p['is_starter'] is not None for p in cleaned)
    rows=[]
    for r,p in zip(raw.to_dict('records'),cleaned):
        row={k:t.get(k) for k in ('competition_id','game_id','organisation_id','team_side','team_id','team_code','team_name','game_date_time','round_name','win','loss','opp_organisation_id','opp_team_code','game_minutes')}
        row.update({k:r.get(k) for k in ('player_id','first_name','last_name','jersey','position')})
        row.update(p,reported_seconds_played=p['seconds_played'],reported_plus_minus=p['plus_minus'],minutes_reference_ok=time_ok,plus_minus_reference_ok=pm_ok,starter_reference_ok=starters_ok)
        if not starters_ok:row['is_starter']=None
        if not pm_ok:row['plus_minus']=NAN
        # Keep reported minutes for traditional stats; suppress minute-scaled estimates if time reference fails.
        if finite(row['seconds_played']) and finite(minutes) and row['seconds_played']>minutes*60:row['seconds_played']=NAN
        if row['participation']!='PLAYED':
            row.update({k:NAN for k in TOTALS})
        row['game_score']=game_score(row)
        context=dict(row)
        if not time_ok:context['seconds_played']=NAN
        rates=components(context,t)
        # Do not use a contradictory team reference for the affected opportunity rates.
        for k,metric in [('reb_offensive','estimated_oreb_pct'),('reb_defensive','estimated_dreb_pct'),('reb_total','estimated_treb_pct'),('turnovers','estimated_usg_pct')]:
            if finite(reconciliation[k]) and reconciliation[k]!=0:rates[metric]=(NAN,NAN)
        add_rates(row,rates)
        row['minutes']=row['seconds_played']/60
        rows.append(row)
    q=dict(player_rows=len(rows),played=sum(r['participation']=='PLAYED' for r in rows),dnp=sum(r['participation']=='DNP' for r in rows),unknown=sum(r['participation']=='UNKNOWN' for r in rows),flag_conflicts=sum(r['participation_flag_conflict'] for r in rows),minutes_gap_seconds=time_gap,minutes_coarse=coarse,minutes_reference_ok=time_ok,plus_minus_gap=pm_gap,plus_minus_reference_ok=pm_ok,starter_reference_ok=starters_ok,shooting_reference_complete=all(finite(t[k]) and all(finite(p[k]) for p in cleaned) for k in SHOTS))
    q.update({k+'_reference_gap':v for k,v in reconciliation.items()})
    return rows,q


def aggregate_players(games):
    """Filter game rows before calling for splits; pool only matched rate components."""
    out=[]
    if games.empty:return pd.DataFrame()
    for (comp,org,pid),g in games.groupby(['competition_id','organisation_id','player_id'],sort=True):
        a=g[g.participation.eq('PLAYED')]; n=len(a)
        row=dict(competition_id=comp,organisation_id=org,player_id=pid,listed_games=len(g),games_played=n,dnp_games=int(g.participation.eq('DNP').sum()),unknown_games=int(g.participation.eq('UNKNOWN').sum()),games_started=int(a.is_starter.eq(True).sum()),starter_known_games=int(a.is_starter.notna().sum()),wins=int(a.win.sum()),losses=int(a.loss.sum()),participation_flag_conflicts=int(g.participation_flag_conflict.sum()))
        for k in META:
            v=g[k].dropna();row[k]=v.iloc[-1] if len(v) else None
        for k in TOTALS:
            row[k]=a[k].sum(min_count=1);count=int(a[k].notna().sum());row[k+'_games']=count
            row[k+'_per_game']=ratio(row[k],count)
        row['minutes']=row['seconds_played']/60;row['minutes_per_game']=row['seconds_played_per_game']/60
        for col in (c for c in games if c.endswith('_numerator')):
            name=col[:-10];den=name+'_denominator';sub=a[a[col].notna()&a[den].notna()]
            row[name+'_games']=len(sub);row[col]=sub[col].sum(min_count=1);row[den]=sub[den].sum(min_count=1)
            row[name]=ratio(row[col],row[den],scale(name))
        for k in ('points','reb_total','assists','game_score','minutes'):
            row[k+'_median']=a[k].median() if a[k].notna().any() else NAN;row[k+'_std']=a[k].std(ddof=1)
        out.append(row)
    return pd.DataFrame(out)


def aggregate_player_splits(games, by):
    """Aggregate by explicit game-context fields without mixing unknown and false starts."""
    by=[by] if isinstance(by,str) else list(by)
    allowed={'win','opp_organisation_id','opp_team_code','is_starter','round_name'}
    if not by or not set(by)<=allowed or len(set(by))!=len(by):raise ValueError('Unsupported split fields')
    out=[]
    for key,sub in games.groupby(by[0] if len(by)==1 else by,dropna=False):
        agg=aggregate_players(sub)
        for col,val in zip(by,(key,) if len(by)==1 else key):agg[col]=val
        out.append(agg)
    return pd.concat(out,ignore_index=True) if out else pd.DataFrame()


def build_player_tables(data,comp,*,box_only=False,team_frames=None):
    # Reuse team validation and possession eligibility in memory; no team snapshot is overwritten.
    team_frames=build_team_tables(data,comp,box_only=box_only) if team_frames is None else team_frames
    t=team_frames['team_game_stats']; schedule=schedule_games(data,comp); rows=[];quality=[]
    for rec in schedule.to_dict('records'):
        game=int(rec['game_id']);pair=t[t.game_id.eq(game)] if not t.empty else t
        try:
            raw=read_game_table(data/'processed'/str(comp)/str(game),'box_players',comp,game)
            if not raw.empty and (not raw.team_side.isin(['A','B']).all() or raw.player_id.duplicated().any()):raise ValueError('INVALID_GAME_PLAYER_IDENTITY')
            error=None
        except (ValueError,KeyError,AttributeError) as exc:raw=pd.DataFrame();error=str(exc)
        for side in ('A','B'):
            q=dict(competition_id=comp,game_id=game,team_side=side,organisation_id=rec.get('team_'+side.lower()+'_organisation_id'),player_box_eligible=False)
            team=pair[pair.team_side.eq(side)] if not pair.empty else pair
            try:
                if error:raise ValueError(error)
                if len(team)!=1:raise ValueError('NO_VERIFIED_TEAM_BOX')
                if raw.empty:raise ValueError('NO_PLAYER_BOX')
                rr,qq=process_side(raw[raw.team_side.eq(side)],team.iloc[0].to_dict());rows.extend(rr);q.update(qq,player_box_eligible=True,reason='VERIFIED_IDENTITY_AND_AVAILABLE_SHOOTING')
            except (ValueError,KeyError,AttributeError) as exc:q['reason']=str(exc)
            quality.append(q)
    games=pd.DataFrame(rows); totals=aggregate_players(games); q=pd.DataFrame(quality)
    if not totals.empty:
        scheduled=pd.concat([schedule.team_a_organisation_id,schedule.team_b_organisation_id]).value_counts()
        covered=q[q.player_box_eligible].organisation_id.value_counts()
        totals['team_scheduled_completed_games']=totals.organisation_id.map(scheduled)
        totals['team_player_box_games']=totals.organisation_id.map(covered)
        totals['team_player_box_coverage_pct']=100*totals.team_player_box_games/totals.team_scheduled_completed_games
    return dict(player_game_stats=games,player_competition_stats=totals,player_analytics_quality=q)
