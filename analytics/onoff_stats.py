"""Player on/off analytics using the same validated stint and possession ledger.

OFF is absence from a known lineup, never absence from the ON ledger. The
competition sample includes only games with positive participation evidence.
"""
from pathlib import Path
import pandas as pd
from .lineup_stats import (SIDES, METHODS, VALUES, KEYS, load_lineup_snapshot,
                           game_data, require, rates)
from .loaders import schedule_games, read_game_table
from .quality import integer, validate_box, validate_periods
from .player_stats import clean_player

STATES = ('on', 'off', 'mixed', 'unknown')
GAME_KEYS = ['competition_id','game_id','organisation_id','opponent_organisation_id','player_id','win']
COMP_KEYS = ['competition_id','organisation_id','player_id']
ADDITIVE = [state+'_'+v for state in STATES for v in VALUES]
META = ['first_name','last_name','team_code','team_name']


def wide_states(raw, keys):
    """Pool state counts, not ratios; empty states have zero exposure."""
    if raw.empty:
        return pd.DataFrame(columns=keys+ADDITIVE)
    g = raw.groupby(keys+['state'], dropna=False, sort=True)[VALUES].sum()
    w = g.unstack('state', fill_value=0)
    w = w.reindex(columns=pd.MultiIndex.from_product([VALUES,STATES]),fill_value=0)
    w.columns = [state+'_'+v for v,state in w.columns]
    return w.reset_index()


def add_onoff_rates(table):
    t=table.copy()
    if t.empty:return t
    for state in ('on','off'):
        v = rates(t[[state+'_'+x for x in VALUES]].rename(columns=lambda c:c[len(state)+1:]))
        derived = [c for c in v if c not in VALUES]
        t = pd.concat([t, v[derived].add_prefix(state+'_')], axis=1)
    t['known_seconds']=t.on_seconds+t.off_seconds
    total=t.known_seconds+t.unknown_seconds
    t['known_time_pct']=100*t.known_seconds/total.where(total>0)
    t['plus_minus_per40_diff']=t.on_plus_minus_per40-t.off_plus_minus_per40
    for m in METHODS:
        for metric in ('ortg','drtg','net_rating'):
            t[m+'_'+metric+'_diff']=t['on_'+m+'_'+metric]-t['off_'+m+'_'+metric]
        for typ in ('off','def'):
            col=m+'_'+typ+'_possessions'
            known=t['on_'+col]+t['off_'+col]
            total=known+t['mixed_'+col]+t['unknown_'+col]
            t[m+'_'+typ+'_classified_pct']=100*known/total.where(total>0)
    return t


def aggregate_onoff(games, by=()):
    """Filter game rows first for splits. Each player's eligible played-game
    universe is fixed for both states; report games with exposure to each."""
    by=[by] if isinstance(by,str) else list(by)
    if not set(by)<={'win','opponent_organisation_id'} or len(set(by))!=len(by):
        raise ValueError('Unsupported split fields')
    keys=COMP_KEYS+by
    if games.empty:return pd.DataFrame(columns=keys+ADDITIVE)
    g=games.groupby(keys,dropna=False,sort=True)
    t=g[ADDITIVE].sum().reset_index()
    t['games']=g.game_id.nunique().to_numpy()
    flags={'on_games':games.on_seconds.gt(0),'off_games':games.off_seconds.gt(0),
           'both_time_games':games.on_seconds.gt(0)&games.off_seconds.gt(0),
           'possession_eligible_games':games.possession_eligible.eq(True)}
    for method in METHODS:
        for state in ('on','off'):
            flags[state+'_'+method+'_games']=(games[state+'_'+method+'_off_possessions'].gt(0)|games[state+'_'+method+'_def_possessions'].gt(0))
        flags[method+'_both_rating_games']=(games['on_'+method+'_off_possessions'].gt(0)&games['on_'+method+'_def_possessions'].gt(0)&games['off_'+method+'_off_possessions'].gt(0)&games['off_'+method+'_def_possessions'].gt(0))
    for name,mask in flags.items():
        cnt=games[mask].groupby(keys,dropna=False).game_id.nunique().rename(name)
        t=t.merge(cnt.reset_index(),on=keys,how='left');t[name]=t[name].fillna(0).astype(int)
    labels=g[META].agg(lambda x:x.dropna().iloc[-1] if x.notna().any() else None).reset_index()
    return add_onoff_rates(t.merge(labels,on=keys,how='left',validate='one_to_one'))


def filter_onoff(table, *, method='supported_full', min_on_minutes=0, min_off_minutes=0,
                 min_possessions=0, min_games=1):
    if method not in METHODS:raise ValueError('Unknown possession method')
    if min(min_on_minutes,min_off_minutes,min_possessions,min_games)<0:raise ValueError('Negative threshold')
    mask=table.on_minutes.ge(min_on_minutes)&table.off_minutes.ge(min_off_minutes)&table.games.ge(min_games)
    for state in ('on','off'):
        for typ in ('off','def'):
            mask &= table[state+'_'+method+'_'+typ+'_possessions'].ge(min_possessions)
    return table[mask].copy()


def build_onoff_tables(data, comp, *, source_csv=False):
    data=Path(data);frames=load_lineup_snapshot(data,comp,source_csv=source_csv)
    rows=[];quality=[];metadata=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game)
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec)
            periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams)
            require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game)
            require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
            roster={};active={};game_meta=[]
            for side in SIDES:
                z=players[players.team_side==side]
                require(len(z)>=5 and z.organisation_id.eq(teams[side]['organisation_id']).all(),'PLAYER_TEAM_MISMATCH')
                roster[side]=set(z.player_id.astype(int));active[side]=set()
                for r in z.to_dict('records'):
                    p=clean_player(r);pid=int(r['player_id'])
                    if p['participation']=='PLAYED':active[side].add(pid)
                    game_meta.append(dict(competition_id=comp,game_id=game,organisation_id=int(teams[side]['organisation_id']),player_id=pid,
                        first_name=r.get('first_name'),last_name=r.get('last_name'),box_participation=p['participation'],reported_seconds_played=p['seconds_played']))
            r,q=game_data(comp,game,teams,periods,n,roster,frames,rec,onoff_players=active)
            rows.extend(r);quality.extend(q);metadata.extend(game_meta)
        except (ValueError,KeyError,TypeError) as exc:
            for side in SIDES:quality.append(dict(competition_id=comp,game_id=game,team_side=side,organisation_id=rec.get('team_'+side.lower()+'_organisation_id'),stint_eligible=False,possession_eligible=False,reason=str(exc),possession_reason='NO_ELIGIBLE_STINTS'))
    raw=pd.DataFrame(rows,columns=KEYS+VALUES);q=pd.DataFrame(quality)
    if raw.empty:return {'onoff_game_stats':raw,'onoff_competition_stats':raw,'onoff_period_stats':raw,'onoff_analytics_quality':q}
    raw=raw.rename(columns={'players':'player_id','opponent_players':'state'});raw['player_id']=raw.player_id.astype(int)
    qkeys=['competition_id','game_id','organisation_id'];mkeys=qkeys+['player_id']
    qcols=['team_code','team_name','lineup_status','clock_review','ot_inferred_periods','possession_eligible','possession_reason']
    def attach(t):
        t=t.merge(q[qkeys+qcols],on=qkeys,how='left',validate='many_to_one').merge(pd.DataFrame(metadata),on=mkeys,how='left',validate='many_to_one')
        t['observed_on_court']=t.on_stints.gt(0)
        t['participation_conflict']=t.box_participation.ne('PLAYED')&t.observed_on_court
        return add_onoff_rates(t)
    games=attach(wide_states(raw,GAME_KEYS));periods=attach(wide_states(raw,GAME_KEYS+['period_number']))
    totals=aggregate_onoff(games)
    totals['team_scheduled_completed_games']=totals.organisation_id.map(q.groupby('organisation_id').game_id.nunique())
    for flag in ('stint_eligible','possession_eligible'):
        counts=q[q[flag].eq(True)].groupby('organisation_id').game_id.nunique()
        totals['team_'+flag+'_games']=totals.organisation_id.map(counts).fillna(0).astype(int)
    return {'onoff_game_stats':games,'onoff_competition_stats':totals,'onoff_period_stats':periods,'onoff_analytics_quality':q}
