"""Observed on-court opportunities and matched supported-full possession rates.
Never divide full-game player totals by a restricted possession sample.
"""
from collections import Counter, defaultdict
from pathlib import Path
import math
import pandas as pd
from .lineup_stats import SIDES, require, lineup, common_lineup, game_data, load_lineup_snapshot
from .opponent_stats import OTHER, EVENT_TABLES, load_events, validate_events
from .quality import integer, validate_box, validate_periods
from .loaders import schedule_games, read_game_table
from .player_stats import clean_player
from .metrics import ratio, finite

AUX = {'ASS':'assists','ST':'steals','BS':'blocks','FOUL':'fouls','RFOUL':'fouls_drawn'}
COUNTS = ('points','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted','oreb','dreb','turnovers',*AUX.values())
POS_COUNTS = tuple(k for k in COUNTS if k not in ('fouls','fouls_drawn'))+('fg_made','fg_attempted','reb_total')
BASE = ['competition_id','game_id','organisation_id','opponent_organisation_id','team_code','win','player_id','first_name','last_name']
EVENT_RATES = ('on_event_usage_proxy_pct','on_event_fg_ast_pct','on_event_oreb_pct','on_event_dreb_pct','on_event_treb_pct','on_event_blk_per100_opp_fga','on_event_blk_2pa_pct')
POS_RATES = tuple('supported_full_'+k+'_per100' for k in POS_COUNTS)+('supported_full_stl_pct','supported_full_usage_proxy_pct')
RATES = EVENT_RATES+POS_RATES
LINK_COUNTS = ('on_event_fg_assists','on_event_ft_assists','on_event_blocks_2pa','on_event_assists','on_event_steals','on_event_blocks')
EXPOSURES = ('on_seconds','reported_seconds','team_known_seconds','game_seconds','supported_off_possessions','supported_def_possessions','eligible_off_possessions','eligible_def_possessions')


def auxiliary(pbp, ev, el, lookup, roster, teams, players):
    """Identity/reference validation per stat; auxiliary events are not possessions."""
    ev=ev.set_index('event_index');el=el.set_index('event_index')
    out=[];counts=defaultdict(Counter);bad=set()
    for r in pbp[pbp.action_code.isin(AUX)].itertuples(index=False):
        s=r.team_side;k=AUX[r.action_code]
        if s not in SIDES:
            bad.update((d,k) for d in SIDES);continue
        # Team/bench fouls can legitimately be actorless, but not individual assists/steals/blocks.
        pid=int(r.player_id) if integer(r.player_id) and r.player_id>0 else None
        if pid is None and k=='fouls' and r.organisation_id==teams[s]['organisation_id']:continue
        try:
            require(pid in roster[s] and r.organisation_id==teams[s]['organisation_id'],'AUX_ACTOR')
            e=ev.loc[r.event_index];l=el.loc[r.event_index];sid=int(e.stint_id)
            ls={d:lookup[d][sid] for d in SIDES}
            for d in SIDES:
                require(lineup(e['lineup_'+d.lower()],roster[d])==ls[d] and lineup(l['lineup_'+d.lower()+'_before'],roster[d])==ls[d],'AUX_LINEUP')
            require(not ls[s] or pid in ls[s],'AUX_ACTOR_OFF_COURT')
            counts[pid][k]+=1
            out.append((r,s,pid,ls,k,sid))
        except (ValueError,TypeError,KeyError):bad.add((s,k))
    flags={s:{k:(s,k) not in bad and all(integer(p.get(k)) and p[k]==counts[int(p['player_id'])][k] for p in players[players.team_side.eq(s)].to_dict('records')) for k in AUX.values()} for s in SIDES}
    return out,flags


def link_auxiliary(aux, records, *, details=None):
    """Unique same-clock/stint links. FIBA permits assists on scoring FT trips.

    Multiple made FTs may resolve to one possession, never to multiple assists.
    An and-one is FG-context only when the FG and FTs share recipient and possession.
    Unresolved/ambiguous credits are not assigned to a possession.
    """
    candidates=defaultdict(list)
    for r,s,pid,ls,v in records:
        k='assists' if r.action_code in ('P2','P3','FT') and v.get('points',0)>0 else 'blocks' if r.action_code in ('P2','P3') and v.get('points',0)==0 else 'steals' if r.action_code=='TO' and v.get('turnovers',0) else None
        if k:
            d=s if k=='assists' else OTHER[s]
            candidates[(k,d,r.period_number,r.clock_seconds,int(r.stint_id))].append((r,s,pid,ls,v))
    bykey=defaultdict(list)
    for a in aux:
        r,s,pid,ls,k,sid=a
        if k in ('assists','blocks','steals'):bykey[(k,s,r.period_number,r.clock_seconds,sid)].append(a)
    links=defaultdict(list);unlinked=Counter();contexts=Counter()
    for key,aa in bykey.items():
        bb=candidates[key]
        for r,s,pid,ls,k,sid in aa:
            if len(aa)==1 and bb and all(pd.notna(t.possession_id) and t.point_allocation!='TECHNICAL' and actor is not None and actor!=pid and ls==tls for t,ts,actor,tls,v in bb):
                identity={(int(t.possession_id),actor) for t,ts,actor,tls,v in bb}
                fg=[t for t,ts,actor,tls,v in bb if t.action_code in ('P2','P3')]
                if (k!='assists' and len(bb)==1) or (k=='assists' and len(identity)==1 and len(fg)<=1):
                    pos=next(iter(identity))[0]
                    links[pos].append((s,pid,k))
                    if details is not None:details.append((r,s,pid,k,tuple(bb)))
                    if ls[s] and pid in ls[s]:
                        if k=='assists':contexts[pid,'fg_assists' if fg else 'ft_assists']+=1
                        if k=='blocks' and fg[0].action_code=='P2':contexts[pid,'blocks_2pa']+=1
                    continue
            unlinked[(pid,k)]+=1
    return links,unlinked,contexts


def add_event(store,s,pid,ls,v):
    for d in SIDES:
        for p in ls[d]:
            store[d,p]['own' if d==s else 'opp'].update(v)
            if d==s and p==pid:store[d,p]['self'].update(v)


def blank_counts():return {k:Counter() for k in ('self','own','opp')}


def components_event(c,ok,other_ok,linked_fg_assists=None,linked_blocks_2pa=None):
    p,t,o=(c[k] for k in ('self','own','opp'));fg=lambda z:z['fg2_made']+z['fg3_made'];fga=lambda z:z['fg2_attempted']+z['fg3_attempted'];use=lambda z:fga(z)+.44*z['ft_attempted']+z['turnovers']
    nan=(math.nan,math.nan);r={k:nan for k in EVENT_RATES}
    if ok['shooting'] and ok['turnovers']:r[EVENT_RATES[0]]=(use(p),use(t))
    if ok['shooting'] and ok['assists'] and linked_fg_assists is not None and linked_fg_assists<=fg(t)-fg(p):r[EVENT_RATES[1]]=(linked_fg_assists,fg(t)-fg(p))
    if ok['rebounds'] and other_ok['team_rebounds']:
        r[EVENT_RATES[2]]=(p['oreb'],t['oreb']+o['dreb']);r[EVENT_RATES[3]]=(p['dreb'],t['dreb']+o['oreb']);r[EVENT_RATES[4]]=(p['oreb']+p['dreb'],t['oreb']+t['dreb']+o['oreb']+o['dreb'])
    if ok['blocks'] and linked_blocks_2pa is not None:
        r[EVENT_RATES[5]]=(p['blocks'],fga(o));r[EVENT_RATES[6]]=(linked_blocks_2pa,o['fg2_attempted'])
    return r


def write_components(row, pairs):
    for k,(n,d) in pairs.items():
        valid=finite(n) and finite(d) and n>=0 and (d>0 or d==0 and n==0)
        row[k+'_numerator']=n if valid else math.nan;row[k+'_denominator']=d if valid else math.nan
        row[k]=ratio(n,d,100) if valid else math.nan


def game_rates(comp,game,teams,players,stints,frames,records,lookup,flags,q,aux,aux_flags):
    eligible={r['team_side']:r['stint_eligible'] for r in q};pos_ok={r['team_side']:r['possession_eligible'] for r in q}
    ok={s:dict(shooting=flags[s]['player_shooting_ok'],rebounds=flags[s]['rebounds_ok'] and flags[s]['player_rebounds_ok'],team_rebounds=flags[s]['rebounds_ok'],turnovers=flags[s]['turnovers_ok'] and flags[s]['player_turnovers_ok'],**aux_flags[s]) for s in SIDES}
    store=defaultdict(blank_counts);pc=defaultdict(blank_counts);seconds=Counter();total=Counter();poss=defaultdict(Counter);exposure=Counter();rejected=0
    for r in stints.itertuples(index=False):
        for s in SIDES:
            ls=lookup[s][int(r.stint_id)];total[s]+=r.duration_seconds if ls else 0
            for pid in ls:seconds[s,pid]+=r.duration_seconds
    bypos=defaultdict(list)
    for r,s,pid,ls,v in records:
        add_event(store,s,pid,ls,v)
        if pd.notna(r.possession_id) and r.point_allocation!='TECHNICAL':bypos[int(r.possession_id)].append((r,s,pid,ls,v))
    for r,s,pid,ls,k,sid in aux:add_event(store,s,pid,ls,{k:1})
    links,unlinked,contexts=link_auxiliary(aux,records)
    if any(pos_ok.values()):
        pp=frames['possessions'][game];pq=frames['possession_quality'][game].set_index('possession_id');seg=frames['possession_stints'][game].groupby('possession_id').stint_id.apply(list).to_dict()
        for r in pp.itertuples(index=False):
            if r.confidence!='SUPPORTED' or bool(pq.loc[r.possession_id,'empty_tail']):continue
            s=r.offense_team_side;o=OTHER[s];ids=seg[r.possession_id];ev=bypos[r.possession_id];ct={s:Counter(),o:Counter()};actors=defaultdict(Counter)
            for e,d,pid,ls,v in ev:
                ct[d].update(v)
                if pid is not None:actors[d,pid].update(v)
            v=ct[s];opp=ct[o]
            if any(int(e.stint_id) not in ids or e.period_number!=r.period_number for e,d,pid,ls,vv in ev) or v['fg2_attempted']+v['fg3_attempted']!=r.field_goal_attempts or v['ft_attempted']!=r.free_throw_attempts or v['points']!=r.points or v['turnovers']!=r.turnovers or v['oreb']!=r.offensive_rebounds or any(opp[k] for k in ('points','fg2_attempted','fg3_attempted','ft_attempted','turnovers','oreb')):
                rejected+=1;continue
            for d,pid,k in links[r.possession_id]:actors[d,pid][k]+=1;ct[d][k]+=1
            for d in SIDES:
                if not pos_ok[d]:continue
                direction='off' if d==s else 'def';exposure[d,direction]+=1
                common=common_lineup([lookup[d][int(i)] for i in ids])
                for pid in common:
                    poss[d,pid][direction]+=1;c=pc[d,pid];c['self'].update(actors[d,pid]);c['own'].update(ct[d]);c['opp'].update(ct[OTHER[d]])
    rows=[]
    for raw in players.to_dict('records'):
        s=raw['team_side'];o=OTHER[s];pid=int(raw['player_id']);p=clean_player(raw)
        if not eligible[s] or (p['participation']!='PLAYED' and (s,pid) not in seconds):continue
        c=store[s,pid];v=pc[s,pid];off=poss[s,pid]['off'];deff=poss[s,pid]['def'];den=(off+deff)/2
        row=dict(competition_id=comp,game_id=game,organisation_id=teams[s]['organisation_id'],opponent_organisation_id=teams[o]['organisation_id'],team_code=teams[s].get('team_code'),win=int(teams[s]['points']>teams[o]['points']),player_id=pid,first_name=raw.get('first_name'),last_name=raw.get('last_name'),on_seconds=seconds[s,pid],reported_seconds=p['seconds_played'],team_known_seconds=total[s],game_seconds=int(stints.duration_seconds.sum()),supported_off_possessions=off if pos_ok[s] else math.nan,supported_def_possessions=deff if pos_ok[s] else math.nan,eligible_off_possessions=exposure[s,'off'] if pos_ok[s] else math.nan,eligible_def_possessions=exposure[s,'def'] if pos_ok[s] else math.nan)
        row.update(on_event_fg_assists=contexts[pid,'fg_assists'] if ok[s]['assists'] else math.nan,on_event_ft_assists=contexts[pid,'ft_assists'] if ok[s]['assists'] else math.nan,on_event_blocks_2pa=contexts[pid,'blocks_2pa'] if ok[s]['blocks'] else math.nan,**{'on_event_'+k:c['self'][k] if ok[s][k] else math.nan for k in ('assists','steals','blocks')})
        pairs=components_event(c,ok[s],ok[o],contexts[pid,'fg_assists'] if not unlinked[pid,'assists'] else None,contexts[pid,'blocks_2pa'] if not unlinked[pid,'blocks'] else None);nan=(math.nan,math.nan)
        valid={k:ok[s]['shooting'] for k in POS_COUNTS};valid.update(oreb=ok[s]['rebounds'],dreb=ok[s]['rebounds'],reb_total=ok[s]['rebounds'],turnovers=ok[s]['turnovers'])
        for k in ('assists','steals','blocks'):valid[k]=ok[s][k] and unlinked[pid,k]==0
        v['self']['fg_made']=v['self']['fg2_made']+v['self']['fg3_made'];v['self']['fg_attempted']=v['self']['fg2_attempted']+v['self']['fg3_attempted'];v['self']['reb_total']=v['self']['oreb']+v['self']['dreb']
        for k in POS_COUNTS:pairs['supported_full_'+k+'_per100']=(v['self'][k],den) if pos_ok[s] and valid[k] else nan
        pairs['supported_full_stl_pct']=(v['self']['steals'],deff) if pos_ok[s] and valid['steals'] else nan
        use=lambda z:z['fg2_attempted']+z['fg3_attempted']+.44*z['ft_attempted']+z['turnovers']
        pairs['supported_full_usage_proxy_pct']=(use(v['self']),use(v['own'])) if pos_ok[s] and ok[s]['shooting'] and ok[s]['turnovers'] else nan
        for k in ('assists','steals','blocks'):row['unlinked_'+k]=unlinked[pid,k]
        row['team_known_time_pct']=ratio(row['team_known_seconds'],row['game_seconds'],100)
        row['on_seconds_minus_reported']=row['on_seconds']-row['reported_seconds']
        row['observed_vs_reported_time_pct']=ratio(row['on_seconds'],row['reported_seconds'],100)
        write_components(row,pairs);rows.append(row)
    for r in q:
        s=r['team_side'];r.update(event_eligible=eligible[s],event_reason='VERIFIED_EVENT_LINEUPS' if eligible[s] else 'LINEUP_REFERENCE_REVIEW',supported_event_mismatches=rejected if pos_ok[s] else None,**{k+'_reference_ok':v for k,v in ok[s].items()},**{f'linked_{k}_events':sum(1 for vv in links.values() for d,pid,kk in vv if d==s and kk==k) for k in ('assists','steals','blocks')})
    return rows,q


def aggregate_rates(df):
    keys=['competition_id','organisation_id','team_code','player_id'];out=[]
    for key,g in df.groupby(keys,dropna=False):
        row=dict(zip(keys,key));row.update(games=len(g),first_name=g.first_name.iloc[-1],last_name=g.last_name.iloc[-1]);row.update({k:g[k].sum(min_count=1) for k in EXPOSURES+LINK_COUNTS+('unlinked_assists','unlinked_steals','unlinked_blocks')})
        pairs={}
        for k in RATES:
            n,d=k+'_numerator',k+'_denominator';sub=g[g[n].notna()&g[d].notna()];pairs[k]=(sub[n].sum(min_count=1),sub[d].sum(min_count=1));row[k+'_games']=len(sub);row[k+'_coverage_pct']=100*len(sub)/len(g);row[k+'_positive_exposure_games']=int(sub[d].gt(0).sum())
        row['team_known_time_pct']=ratio(row['team_known_seconds'],row['game_seconds'],100)
        row['reported_time_games']=int(g.reported_seconds.notna().sum())
        row['possession_eligible_games']=int(g.supported_off_possessions.notna().sum())
        row['on_seconds_minus_reported']=(g.on_seconds-g.reported_seconds).sum(min_count=1)
        row['observed_vs_reported_time_pct']=ratio(g.loc[g.reported_seconds.notna(),'on_seconds'].sum(min_count=1),row['reported_seconds'],100)
        write_components(row,pairs);out.append(row)
    return pd.DataFrame(out)


def build_oncourt_tables(data,comp,*,source_csv=False):
    data=Path(data);frames=load_lineup_snapshot(data,comp,source_csv=source_csv);events=load_events(data,comp,source_csv);rows=[];quality=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game);q=[dict(competition_id=comp,game_id=game,team_side=s,organisation_id=rec.get('team_'+s.lower()+'_organisation_id'),event_eligible=False,event_reason='UNAVAILABLE',possession_eligible=False) for s in SIDES]
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams);require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game);require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
            roster={s:set(players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES};require(all(len(roster[s])>=5 and players[players.team_side.eq(s)].organisation_id.eq(teams[s]['organisation_id']).all() for s in SIDES),'PLAYER_TEAM_MISMATCH')
            active={s:{int(r['player_id']) for r in players[players.team_side.eq(s)].to_dict('records') if clean_player(r)['participation']=='PLAYED'} for s in SIDES}
            _,qq=game_data(comp,game,teams,periods,n,roster,frames,rec,onoff_players=active);require(rec.get('game_play_by_play_status_code')=='VALID','PBP_METADATA_NOT_VALID')
            pbp=read_game_table(path,'pbp',comp,game);stints=frames['stints'][game];ev,el,ep=(events[k][game] for k in EVENT_TABLES);records,lookup,flags=validate_events(pbp,ev,el,ep,stints,roster,teams,players);aux,af=auxiliary(pbp,ev,el,lookup,roster,teams,players)
            rr,q=game_rates(comp,game,teams,players,stints,frames,records,lookup,flags,qq,aux,af);rows.extend(rr)
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            for r in q:r['event_reason']=str(exc)
        quality.extend(q)
    cols=BASE+list(EXPOSURES)+list(LINK_COUNTS)+['unlinked_'+k for k in ('assists','steals','blocks')]+[k+s for k in RATES for s in ('','_numerator','_denominator')]
    df=pd.DataFrame(rows,columns=cols+['team_known_time_pct','on_seconds_minus_reported','observed_vs_reported_time_pct'])
    return {'oncourt_player_game_stats':df,'oncourt_player_competition_stats':aggregate_rates(df),'oncourt_analytics_quality':pd.DataFrame(quality)}
