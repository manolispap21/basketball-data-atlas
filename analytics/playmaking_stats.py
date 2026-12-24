"""Conservative event-level playmaking, turnover/foul profiles and clutch totals.
Linked credits are an observed subset, not a reconstruction of every pass.
"""
from collections import Counter, defaultdict
from pathlib import Path
import math
import pandas as pd
from .lineup_stats import SIDES, require, game_data, load_lineup_snapshot
from .opponent_stats import EVENT_TABLES, load_events, validate_events, OTHER, shooting_rates
from .oncourt_rates import auxiliary, link_auxiliary
from .rotation_stats import base, BASE, is_clutch, clutch_seconds
from .shot_stats import shot_facts
from .shot_geometry import assess_frame, annotate_shot
from .loaders import schedule_games, read_game_table
from .quality import integer, validate_box, validate_periods
from .player_stats import clean_player

SHOT=('points','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted')
TO_TYPES=('bad_pass','ball_handling','travelling','out_of_bounds','double_dribble','backcourt','three_seconds','five_seconds','eight_seconds','shot_clock','carrying','offensive_goaltending','offensive_foul','unknown')
FOUL_TYPES=('personal','offensive','technical','unsportsmanlike','disqualifying','unknown')
STATS=SHOT+('oreb','dreb','turnovers','assists','steals','blocks','fouls','fouls_drawn')
LINKS=('linked_assists','unlinked_assists','fg_assists','ft_assists','assist_points_created','assisted_fg2_received','assisted_fg3_received','assisted_ft_points_received','steal_linked_turnovers')
TYPES=tuple('to_'+k for k in TO_TYPES)+tuple('foul_'+k for k in FOUL_TYPES)
VALUES=STATS+LINKS+TYPES+('fg2_assisted_pct_numerator','fg2_assisted_pct_denominator','fg3_assisted_pct_numerator','fg3_assisted_pct_denominator','fg_assisted_pct_numerator','fg_assisted_pct_denominator','fouls_drawn_per40_numerator','fouls_drawn_per40_denominator','assist_turnover_ratio_numerator','assist_turnover_ratio_denominator','known_seconds','team_known_seconds','game_seconds')
KEYS=BASE+['kind','player_id','sample']
EDGE_KEYS=BASE+['passer_id','receiver_id','context']
EDGE_VALUES=['assists','points_created','fg2_made','fg3_made','ft_made']

def turnover_type(desc):
    s=str(desc).lower()
    for key,text in [('bad_pass','bad pass'),('ball_handling','ball handling'),('travelling','travell'),('out_of_bounds','out of bounds'),('double_dribble','double dribble'),('backcourt','backcourt'),('three_seconds','3 seconds'),('five_seconds','5 seconds'),('eight_seconds','8 seconds'),('shot_clock','shot clock'),('carrying','carrying'),('offensive_goaltending','offensive goaltending'),('offensive_foul','offensive foul')]:
        if text in s:return key
    return 'unknown'

def foul_type(desc):
    s=str(desc).lower()
    for key in ('disqualifying','unsportsmanlike','technical','offensive','personal'):
        if key in s:return key
    return 'unknown'

def score_context(ev,stints,lookup,teams):
    """Score before each event and known elapsed time, exactly as rotation clutch."""
    ev=ev.sort_values('event_index');require(ev.elapsed_seconds.is_monotonic_increasing,'PLAYMAKING_EVENT_ORDER')
    byst={int(k):list(g.itertuples()) for k,g in ev.groupby('stint_id',sort=False)}
    score=[0,0];pre={};time=Counter()
    for st in stints.sort_values(['period_number','start_elapsed','stint_id']).itertuples():
        require(score==[st.score_a_start,st.score_b_start],'PLAYMAKING_SCORE_CHAIN')
        cursor=st.start_elapsed;p=st.period_number
        def interval(end):
            require(cursor<=end<=st.end_elapsed,'PLAYMAKING_EVENT_TIME')
            for sample,sec in [('all',end-cursor),('clutch',clutch_seconds(p,cursor,end,*score))]:
                for s in SIDES:
                    time[s,sample,'total']+=sec
                    ls=lookup[s][int(st.stint_id)]
                    if ls:time[s,sample,'known']+=sec
                    for pid in ls:time[s,sample,pid]+=sec
        for e in byst.get(int(st.stint_id),[]):
            interval(e.elapsed_seconds);pre[int(e.event_index)]=(*score,is_clutch(p,e.elapsed_seconds,*score));score[0]+=e.points_a;score[1]+=e.points_b;cursor=e.elapsed_seconds
        interval(st.end_elapsed);require(score==[st.score_a_end,st.score_b_end],'PLAYMAKING_SCORE_CHAIN')
    require(score==[teams['A']['points'],teams['B']['points']],'PLAYMAKING_FINAL_SCORE')
    return pre,time

def stat_flags(flags,af,s):
    f=flags[s];a=af[s]
    return {**{k:f['player_shooting_ok'] for k in SHOT},'oreb':f['player_rebounds_ok'],'dreb':f['player_rebounds_ok'],'turnovers':f['player_turnovers_ok'],'assists':a['assists'],'steals':a['steals'],'blocks':a['blocks'],'fouls':a['fouls'],'fouls_drawn':a['fouls_drawn']}

def build_game(comp,game,teams,players,pbp,stints,ev,lookup,records,flags,aux,af,q, schedule):
    pre,time=score_context(ev,stints,lookup,teams);raw=pbp.set_index('event_index');lookup_events=ev.set_index('event_index');details=[]
    _,unlinked,_=link_auxiliary(aux,records,details=details)
    eligible={r['team_side']:r['stint_eligible'] for r in q}
    active={s:{int(r['player_id']) for r in players[players.team_side.eq(s)].to_dict('records') if clean_player(r)['participation']=='PLAYED'}|set().union(*map(set,lookup[s].values())) for s in SIDES}
    sf={s:stat_flags(flags,af,s) for s in SIDES};b={s:dict(zip(BASE,base(comp,game,teams,s))) for s in SIDES}
    # Complete assist classification requires both actor references AND all assist links.
    complete={s:sf[s]['assists'] and sf[s]['points'] and not any(unlinked[pid,'assists'] for pid in players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES}
    store=defaultdict(Counter);known=Counter();edges=defaultdict(Counter);ledger=[];assist_links={};steal_links={};shot_assists={}
    facts=shot_facts(comp,game,teams,pbp,records,flags,q);cal=assess_frame(facts,schedule)
    zones={f['event_index']:(f['source_zone'],annotate_shot(f,cal['frame_eligible'])['geometry_zone']) for f in facts}
    def samples(idx):return ('all','clutch') if pre[idx][2] else ('all',)
    def add(s,pid,idx,v,ls):
        for sample in samples(idx):
            store[s,0,sample].update(v)
            if pid is not None:store[s,pid,sample].update(v)
            if pid is not None and pid in ls[s] and v.get('fouls_drawn'):known[s,pid,sample]+=v['fouls_drawn']
    for r,s,pid,k,targets in details:
        idx=int(r.event_index);ts=targets[0][1];receiver=targets[0][2]
        if k=='assists':
            if not (sf[s]['assists'] and sf[s]['points']):continue
            fg=[x for x in targets if x[0].action_code in ('P2','P3')];context='FG' if fg else 'FT';points=sum(x[4]['points'] for x in targets)
            v=Counter(assists=1,points_created=points,fg2_made=sum(x[4].get('fg2_made',0) for x in targets),fg3_made=sum(x[4].get('fg3_made',0) for x in targets),ft_made=sum(x[4].get('ft_made',0) for x in targets))
            edges[s,pid,receiver,context].update(v);assist_links[idx]=(receiver,context,points,tuple(int(x[0].event_index) for x in targets),*zones.get(int(fg[0][0].event_index) if fg else -1,('UNKNOWN','UNKNOWN')))
            # Credit statistics to the actual credit event's context. Received shot statistics use each shot's own context.
            add(s,pid,idx,{'linked_assists':1,'fg_assists' if fg else 'ft_assists':1,'assist_points_created':points},targets[0][3])
            for t,_,actor,ls,sv in targets:
                shot_assists[int(t.event_index)]=pid
                rec={'P2':'assisted_fg2_received','P3':'assisted_fg3_received','FT':'assisted_ft_points_received'}[t.action_code];add(s,actor,int(t.event_index),{rec:sv['points'] if t.action_code=='FT' else 1},ls)
        elif k=='steals' and sf[s]['steals'] and sf[ts]['turnovers'] and flags[ts]['turnovers_ok']:
            t,_,actor,ls,sv=targets[0];ti=int(t.event_index);steal_links[ti]=pid;add(ts,actor,ti,{'steal_linked_turnovers':1},ls)
    def emit(idx,s,pid,code,desc,ls,v,ok):
        a,bb,cl=pre[idx];e=lookup_events.loc[idx];link=assist_links.get(idx)
        ledger.append(dict(b[s],event_index=idx,period_number=int(e.period_number),clock_seconds=int(e.clock_seconds),elapsed_seconds=int(e.elapsed_seconds),score_a_before=a,score_b_before=bb,clutch=cl,action_code=code,description=desc,player_id=pid,own_lineup_known=bool(ls[s]),reference_ok=bool(ok),turnover_type=turnover_type(desc) if code in ('TO','TTO') else None,foul_type=foul_type(desc) if code=='FOUL' else None,assist_receiver_id=link[0] if link else None,assist_context=link[1] if link else None,assist_points_created=link[2] if link else None,assist_target_events=','.join(map(str,link[3])) if link else None,assist_source_zone=link[4] if link else None,assist_geometry_zone=link[5] if link else None,linked_passer_id=shot_assists.get(idx),fg_assist_status=('LINKED' if idx in shot_assists else 'UNASSISTED' if complete[s] else 'UNKNOWN') if code in ('P2','P3') and v.get('points',0)>0 else None,linked_stealer_id=steal_links.get(idx),points=v.get('points',0)))
    for r,s,pid,ls,v in records:
        idx=int(r.event_index);vv=dict(v);valid=all(sf[s].get(k,False) for k in v) if pid is not None else all((flags[s]['turnovers_ok'] if k=='turnovers' else flags[s]['rebounds_ok'] if k in ('oreb','dreb') else False) for k in v)
        if 'turnovers' in v:vv['to_'+turnover_type(r.description)]=1
        add(s,pid,idx,vv,ls);emit(idx,s,pid,r.action_code,r.description,ls,v,valid)
    for r,s,pid,ls,k,sid in aux:
        idx=int(r.event_index);v={k:1};desc=raw.loc[idx,'description']
        if k=='fouls':v['foul_'+foul_type(desc)]=1
        if k=='assists' and idx not in assist_links:v['unlinked_assists']=1
        add(s,pid,idx,v,ls);emit(idx,s,pid,r.action_code,desc,ls,v,sf[s][k])
    rows=[];quality=[]
    for s in SIDES:
        # Team foul totals are individual player credits, not bench/team fouls.
        team_flags=dict(sf[s],**{k:flags[s]['rebounds_ok'] for k in ('oreb','dreb')});team_flags['turnovers']=flags[s]['turnovers_ok'];team_flags.update({k:True for k in SHOT})
        qrow=dict(b[s],event_eligible=True,event_reason='EVENT_SCORE_CHAIN_MATCHED',lineup_eligible=eligible[s],assist_classification_complete=complete[s],**{k+'_reference_ok':v for k,v in sf[s].items()},linked_assists=sum(1 for x in assist_links if raw.loc[x,'team_side']==s),unlinked_assists=sum(unlinked[p,'assists'] for p in active[s]))
        quality.append(qrow)
        for pid in [0,*sorted(active[s])]:
            fs=sf[s] if pid else team_flags
            for sample in ('all','clutch'):
                c=store[s,pid,sample];row=dict(b[s],kind='player' if pid else 'team',player_id=pid,sample=sample)
                valid=dict(fs);valid.update({k:sf[s]['assists'] and sf[s]['points'] for k in LINKS if k!='steal_linked_turnovers'});valid['steal_linked_turnovers']=fs['turnovers'] and sf[s]['turnovers'] and flags[s]['turnovers_ok'] and sf[OTHER[s]]['steals']
                valid.update({k:fs['turnovers'] for k in TYPES if k.startswith('to_')});valid.update({k:fs['fouls'] for k in TYPES if k.startswith('foul_')})
                row.update({k:c[k] if valid[k] else math.nan for k in STATS+LINKS+TYPES})
                for label,made,received in [('fg2',c['fg2_made'],c['assisted_fg2_received']),('fg3',c['fg3_made'],c['assisted_fg3_received']),('fg',c['fg2_made']+c['fg3_made'],c['assisted_fg2_received']+c['assisted_fg3_received'])]:
                    # No confident unassisted label when any credit is unresolved.
                    n,d=(received,made) if complete[s] and received<=made else (math.nan,math.nan)
                    row[label+'_assisted_pct_numerator']=n;row[label+'_assisted_pct_denominator']=d
                sec=time[s,sample,pid if pid else 'known'];row.update(known_seconds=sec if eligible[s] else math.nan,team_known_seconds=time[s,sample,'known'] if eligible[s] else math.nan,game_seconds=time[s,sample,'total'])
                n,d=(known[s,pid,sample],sec) if pid and eligible[s] and fs['fouls_drawn'] and sec>0 else (math.nan,math.nan)
                row.update(fouls_drawn_per40_numerator=n,fouls_drawn_per40_denominator=d)
                row.update(assist_turnover_ratio_numerator=c['assists'] if fs['assists'] and fs['turnovers'] else math.nan,assist_turnover_ratio_denominator=c['turnovers'] if fs['assists'] and fs['turnovers'] else math.nan);rows.append(row)
    edge_rows=[dict(b[s],passer_id=p,receiver_id=r,context=c,**{k:v[k] for k in EDGE_VALUES}) for (s,p,r,c),v in edges.items()]
    return rows,edge_rows,ledger,quality

def aggregate(df,keys,values):
    if df.empty:return pd.DataFrame(columns=keys+list(values)+['games'])
    g=df.groupby(keys,dropna=False,sort=True);out=g[list(values)].sum(min_count=1).reset_index();out['games']=g.game_id.nunique().to_numpy()
    for k in values:out[k+'_covered_games']=g[k].count().to_numpy()
    return out

def rates(t):
    t=shooting_rates(t)
    for k,scale in [('fg2_assisted_pct',100),('fg3_assisted_pct',100),('fg_assisted_pct',100),('fouls_drawn_per40',2400),('assist_turnover_ratio',1)]:
        d=t[k+'_denominator'];t[k]=scale*t[k+'_numerator']/d.where(d.gt(0))
    for k in TO_TYPES:t['to_'+k+'_pct']=100*t['to_'+k]/t.turnovers.where(t.turnovers.gt(0))
    return t

def build_playmaking_tables(data,comp,*,source_csv=False):
    data=Path(data);frames=load_lineup_snapshot(data,comp,source_csv=source_csv);events=load_events(data,comp,source_csv);rows=[];edges=[];ledger=[];quality=[];names=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game);q=[dict(competition_id=comp,game_id=game,organisation_id=rec.get('team_'+s.lower()+'_organisation_id'),event_eligible=False,event_reason='UNAVAILABLE') for s in SIDES]
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams);require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game);require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
            roster={s:set(players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES};require(all(len(roster[s])>=5 and players[players.team_side.eq(s)].organisation_id.eq(teams[s]['organisation_id']).all() for s in SIDES),'PLAYER_TEAM_MISMATCH')
            _,qq=game_data(comp,game,teams,periods,n,roster,frames,rec);require(rec.get('game_play_by_play_status_code')=='VALID','PBP_METADATA_NOT_VALID')
            pbp=read_game_table(path,'pbp',comp,game);stints=frames['stints'][game];ev,el,ep=(events[k][game] for k in EVENT_TABLES);records,lookup,flags=validate_events(pbp,ev,el,ep,stints,roster,teams,players);aux,af=auxiliary(pbp,ev,el,lookup,roster,teams,players)
            rr,ee,ll,q=build_game(comp,game,teams,players,pbp,stints,ev,lookup,records,flags,aux,af,qq,rec);rows.extend(rr);edges.extend(ee);ledger.extend(ll)
            names.extend(dict(competition_id=comp,organisation_id=int(teams[r['team_side']]['organisation_id']),player_id=int(r['player_id']),first_name=r.get('first_name'),last_name=r.get('last_name')) for r in players.to_dict('records'))
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            for r in q:r['event_reason']=str(exc)
        quality.extend(q)
    df=pd.DataFrame(rows,columns=KEYS+list(VALUES));ed=pd.DataFrame(edges,columns=EDGE_KEYS+EDGE_VALUES)
    ck=['competition_id','organisation_id','team_code'];tot=rates(aggregate(df,ck+['kind','player_id','sample'],VALUES));ec=aggregate(ed,ck+['passer_id','receiver_id','context'],EDGE_VALUES)
    # The linked sample is explicit: edge games are not all eligible team games.
    qdf=pd.DataFrame(quality);ld=pd.DataFrame(ledger)
    if names:
        nk=['competition_id','organisation_id','player_id'];nt=pd.DataFrame(names).drop_duplicates(nk,keep='last')
        df=df.merge(nt,on=nk,how='left',validate='many_to_one');tot=tot.merge(nt,on=nk,how='left',validate='many_to_one')
        for role in ('passer','receiver'):
            rn=nt.rename(columns={'player_id':role+'_id','first_name':role+'_first_name','last_name':role+'_last_name'})
            rk=['competition_id','organisation_id',role+'_id'];ed=ed.merge(rn,on=rk,how='left',validate='many_to_one');ec=ec.merge(rn,on=rk,how='left',validate='many_to_one')
    if not ed.empty:
        eligible=qdf[qdf.assists_reference_ok.eq(True)&qdf.points_reference_ok.eq(True)].groupby(ck,dropna=False).game_id.nunique().rename('reference_eligible_team_games')
        ec=ec.merge(eligible.reset_index(),on=ck,how='left',validate='many_to_one')
    return dict(playmaking_game_stats=rates(df),playmaking_competition_stats=tot,assist_network_game_stats=ed,assist_network_competition_stats=ec,playmaking_events=ld,playmaking_analytics_quality=qdf)
