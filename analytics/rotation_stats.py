"""Rotation and clutch: separate elapsed-time, event and possession samples."""
from collections import defaultdict, Counter
from pathlib import Path
import pandas as pd
from .lineup_stats import SIDES, require, lineup, label, common_lineup, game_data, load_lineup_snapshot
from .opponent_stats import EVENT_TABLES, load_events, validate_events
from .loaders import schedule_games, read_game_table
from .quality import integer, validate_box, validate_periods
from .player_stats import clean_player

OTHER={'A':'B','B':'A'}
BASE=['competition_id','game_id','organisation_id','opponent_organisation_id','team_code','win']
CL=['seconds','points_for','points_against','off_possessions','def_possessions','off_possession_points','def_possession_points']
ROT=['seconds','points_for','points_against','period_spells','observed_entries','observed_exits','unknown_boundaries']
SHOT=['fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted','points']

def threshold(period):
    return 2100 if period==4 else 2400+(period-5)*300 if period>4 else None

def is_clutch(period, elapsed, a,b):
    t=threshold(period)
    return t is not None and elapsed>=t and abs(a-b)<=5

def clutch_seconds(period, start, end, a,b):
    t=threshold(period)
    return max(0,end-max(start,t)) if t is not None and abs(a-b)<=5 else 0

def base(comp,game,teams,s):
    return (comp,game,int(teams[s]['organisation_id']),int(teams[OTHER[s]]['organisation_id']),teams[s].get('team_code'),int(teams[s]['points']>teams[OTHER[s]]['points']))

def rotation_game(comp,game,teams,players,stints,roster,q):
    out=[];spells=[];lineups=[]
    for quality in q:
        s=quality['team_side'];o=OTHER[s]
        if not quality['stint_eligible']:continue
        b=dict(zip(BASE,base(comp,game,teams,s)));raw=players[players.team_side.eq(s)];known={int(r.stint_id):lineup(getattr(r,'lineup_'+s.lower()),roster[s]) for r in stints.itertuples()}
        active={int(r['player_id']) for r in raw.to_dict('records') if clean_player(r)['participation']=='PLAYED'}|set().union(*map(set,known.values()))
        totals={pid:Counter() for pid in active};first=();last=()
        for period,g in stints.groupby('period_number',sort=True):
            ordered=list(g.sort_values(['start_elapsed','stint_id']).itertuples());prev=();open_spells={}
            positive=[r for r in ordered if r.duration_seconds>0]
            if period==1:first=known[int(positive[0].stint_id)] if positive else ()
            last=known[int(positive[-1].stint_id)] if positive else ()
            for i,r in enumerate(ordered):
                ls=known[int(r.stint_id)];current=set(ls);previous=set(prev);pf=getattr(r,'points_'+s.lower());pa=getattr(r,'points_'+o.lower())
                for pid in previous-current:
                    z=open_spells.pop(pid);z.update(end_elapsed=r.start_elapsed,end_reason='OBSERVED_EXIT' if ls else 'UNKNOWN');spells.append(z)
                    totals[pid]['observed_exits' if ls else 'unknown_boundaries']+=1
                for pid in current-previous:
                    reason='PERIOD_START' if i==0 else 'OBSERVED_ENTRY' if prev else 'UNKNOWN'
                    if i>0:totals[pid]['observed_entries' if prev else 'unknown_boundaries']+=1
                    totals[pid]['period_spells']+=1
                    open_spells[pid]=dict(b,player_id=pid,period_number=period,start_elapsed=r.start_elapsed,start_reason=reason,seconds=0,points_for=0,points_against=0)
                for pid in current:
                    for k,v in dict(seconds=r.duration_seconds,points_for=pf,points_against=pa).items():totals[pid][k]+=v;open_spells[pid][k]+=v
                prev=ls
            for z in open_spells.values():z.update(end_elapsed=ordered[-1].end_elapsed,end_reason='PERIOD_END');spells.append(z)
        for pid,t in totals.items():
            r=raw[raw.player_id.eq(pid)].iloc[0];reported=clean_player(r.to_dict())['is_starter'];row=dict(b,player_id=pid,first_name=r.get('first_name'),last_name=r.get('last_name'),starter=int(pid in first) if first else None,closer=int(pid in last) if last else None,reported_starter=reported,known_team_seconds=quality['known_seconds'],game_seconds=quality['game_seconds']);row.update({k:t[k] for k in ROT});out.append(row)
        for phase,ls in [('opening',first),('closing',last)]:lineups.append(dict(b,phase=phase,players=label(ls) if ls else None,lineup_known=bool(ls)))
    return out,spells,lineups

def clutch_game(comp,game,teams,stints,ev,lookup,frames,q,records,flags):
    ev=ev.sort_values('event_index');require(ev.elapsed_seconds.is_monotonic_increasing,'CLUTCH_EVENT_ORDER')
    st=stints.sort_values(['period_number','start_elapsed','stint_id']);score=[0,0];pre={};store=defaultdict(Counter);individual=defaultdict(Counter)
    eligible={x['team_side']:x['stint_eligible'] for x in q};pok={x['team_side']:x['possession_eligible'] for x in q}
    byst={int(k):list(g.itertuples()) for k,g in ev.groupby('stint_id',sort=False)}
    def emit(period,ls,a,b,seconds=0):
        for s in SIDES:
            key=base(comp,game,teams,s)+(period,);v=dict(seconds=seconds,points_for=a if s=='A' else b,points_against=b if s=='A' else a)
            store[key+('team','')].update(v)
            if eligible[s]:
                if ls[s]:
                    store[key+('lineup',label(ls[s]))].update(v)
                    for pid in ls[s]:store[key+('player',str(pid))].update(v)
                else:store[key+('unknown','')].update(v)
    for r in st.itertuples():
        require(score==[r.score_a_start,r.score_b_start],'CLUTCH_STINT_SCORE_CHAIN')
        ls={s:lookup[s][int(r.stint_id)] for s in SIDES};cursor=r.start_elapsed;p=r.period_number
        for e in byst.get(int(r.stint_id),[]):
            require(cursor<=e.elapsed_seconds<=r.end_elapsed,'CLUTCH_EVENT_TIME')
            sec=clutch_seconds(p,cursor,e.elapsed_seconds,*score)
            if sec:emit(p,ls,0,0,sec)
            pre[int(e.event_index)]=tuple(score)
            if is_clutch(p,e.elapsed_seconds,*score) and (e.points_a or e.points_b):emit(p,ls,e.points_a,e.points_b)
            score[0]+=e.points_a;score[1]+=e.points_b;cursor=e.elapsed_seconds
        sec=clutch_seconds(p,cursor,r.end_elapsed,*score)
        if sec:emit(p,ls,0,0,sec)
        require(score==[r.score_a_end,r.score_b_end],'CLUTCH_STINT_SCORE_CHAIN')
    require(score==[teams['A']['points'],teams['B']['points']],'CLUTCH_FINAL_SCORE')
    for r,s,pid,ls,v in records:
        if pid is not None and flags[s]['player_shooting_ok'] and is_clutch(r.period_number,r.elapsed_seconds,*pre[int(r.event_index)]) and r.action_code in ('P2','P3','FT'):
            individual[base(comp,game,teams,s)+(int(r.period_number),pid)].update(v)
    # Possession sample starts in the time window, with a close score before
    # its first linked event. It is not the event-scoring sample.
    if any(pok.values()):
        p=frames['possessions'][game];pq=frames['possession_quality'][game].set_index('possession_id');seg=frames['possession_stints'][game]
        segments={int(k):list(g.stint_id.astype(int)) for k,g in seg.groupby('possession_id')}
        linked={int(r.possession_id):r for r in ev[ev.possession_id.notna()].drop_duplicates('possession_id').itertuples()}
        for r in p.itertuples():
            pid=int(r.possession_id);first=linked.get(pid)
            if first is None or r.confidence!='SUPPORTED' or bool(pq.loc[pid,'empty_tail']):continue
            idx=int(first.event_index)
            require(r.start_elapsed<=first.elapsed_seconds<=r.end_elapsed,'CLUTCH_POSSESSION_EVENT_TIME')
            if not is_clutch(r.period_number,r.start_elapsed,*pre[idx]):continue
            for s in SIDES:
                if not pok[s]:continue
                typ='off' if r.offense_team_side==s else 'def';v={typ+'_possessions':1,typ+'_possession_points':r.points};key=base(comp,game,teams,s)+(int(r.period_number),)
                store[key+('team','')].update(v)
                seq=[lookup[s][i] for i in segments[pid]];common=common_lineup(seq)
                if len(common)==5:store[key+('lineup',label(common))].update(v)
                for player in common:store[key+('player',str(player))].update(v)
                if not all(seq):store[key+('unknown','')].update(v)
                elif len(common)!=5:store[key+('mixed','')].update(v)
    rows=[dict(zip(BASE+['period_number','kind','group'],k),**{c:v[c] for c in CL}) for k,v in store.items()]
    shots=[dict(zip(BASE+['period_number','player_id'],k),**{c:v[c] for c in SHOT}) for k,v in individual.items()]
    return rows,shots

def aggregate(df,keys,cols):
    if df.empty:return pd.DataFrame(columns=keys+cols+['games'])
    g=df.groupby(keys,dropna=False,sort=True);t=g[cols].sum(min_count=1).reset_index();t['games']=g.game_id.nunique().to_numpy();return t

def shooting_rates(t):
    t=t.copy();t['fg_made']=t.fg2_made+t.fg3_made;t['fg_attempted']=t.fg2_attempted+t.fg3_attempted
    for k in ('fg','fg2','fg3','ft'):t[k+'_pct']=100*t[k+'_made']/t[k+'_attempted'].where(t[k+'_attempted']>0)
    t['efg_pct']=100*(t.fg_made+0.5*t.fg3_made)/t.fg_attempted.where(t.fg_attempted>0)
    den=2*(t.fg_attempted+0.44*t.ft_attempted);t['ts_pct']=100*t.points/den.where(den>0)
    return t

def rates(t):
    t=t.copy();t['minutes']=t.seconds/60;t['plus_minus']=t.points_for-t.points_against
    if 'off_possessions' in t:
        t['ortg']=100*t.off_possession_points/t.off_possessions.where(t.off_possessions>0);t['drtg']=100*t.def_possession_points/t.def_possessions.where(t.def_possessions>0);t['net_rating']=t.ortg-t.drtg
    return t

def build_rotation_tables(data,comp,*,source_csv=False):
    data=Path(data);frames=load_lineup_snapshot(data,comp,source_csv=source_csv);events=load_events(data,comp,source_csv);rot=[];sp=[];lu=[];cl=[];sh=[];quality=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game)
        q=[dict(competition_id=comp,game_id=game,team_side=s,organisation_id=rec.get('team_'+s.lower()+'_organisation_id'),stint_eligible=False,possession_eligible=False,clutch_eligible=False,clutch_reason='NO_RECONSTRUCTION') for s in SIDES]
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams);require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game);require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
            roster={s:set(players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES};require(all(len(roster[s])>=5 and players[players.team_side.eq(s)].organisation_id.eq(teams[s]['organisation_id']).all() for s in SIDES),'PLAYER_TEAM_MISMATCH')
            _,q=game_data(comp,game,teams,periods,n,roster,frames,rec);stints=frames['stints'][game];rr,ss,ll=rotation_game(comp,game,teams,players,stints,roster,q);rot.extend(rr);sp.extend(ss);lu.extend(ll)
            require(rec.get('game_play_by_play_status_code')=='VALID','PBP_METADATA_NOT_VALID')
            ev=events['event_stints'][game];records,lookup,flags=validate_events(read_game_table(path,'pbp',comp,game),*(events[k][game] for k in EVENT_TABLES),stints,roster,teams,players)
            cc,hh=clutch_game(comp,game,teams,stints,ev,lookup,frames,q,records,flags);cl.extend(cc);sh.extend(hh)
            for x in q:
                sample=[r for r in cc if r['organisation_id']==x['organisation_id'] and r['kind']=='team']
                x.update(clutch_eligible=True,clutch_lineup_eligible=x['stint_eligible'],clutch_reason='EVENT_SCORE_CHAIN_MATCHED',clutch_player_shooting_eligible=flags[x['team_side']]['player_shooting_ok'],clutch_observed=any(r['seconds'] or r['points_for'] or r['points_against'] for r in sample),clutch_seconds=sum(r['seconds'] for r in sample),clutch_off_possessions=sum(r['off_possessions'] for r in sample) if x['possession_eligible'] else None,clutch_def_possessions=sum(r['def_possessions'] for r in sample) if x['possession_eligible'] else None)
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            for x in q:x.update(clutch_eligible=False,clutch_reason=str(exc))
        quality.extend(q)
    r=rates(pd.DataFrame(rot,columns=BASE+['player_id','first_name','last_name','starter','closer','reported_starter','known_team_seconds','game_seconds']+ROT))
    keys=['competition_id','organisation_id','team_code','player_id'];rc=rates(aggregate(r,keys,ROT+['starter','closer','known_team_seconds','game_seconds']))
    if not rc.empty:
        g=r.groupby(keys,dropna=False,sort=True);rc['starter_known_games']=g.starter.count().to_numpy();rc['closer_known_games']=g.closer.count().to_numpy();rc['minutes_per_game']=rc.minutes/rc.games;rc=rc.merge(g[['first_name','last_name']].last().reset_index(),on=keys,validate='one_to_one')
    s=rates(pd.DataFrame(sp,columns=BASE+['player_id','period_number','start_elapsed','end_elapsed','start_reason','end_reason','seconds','points_for','points_against']))
    c=pd.DataFrame(cl,columns=BASE+['period_number','kind','group']+CL);h=pd.DataFrame(sh,columns=BASE+['period_number','player_id']+SHOT)
    cg=rates(aggregate(c,BASE+['kind','group'],CL));ct=rates(aggregate(c,['competition_id','organisation_id','team_code','kind','group'],CL));hc=shooting_rates(aggregate(h,keys,SHOT))
    qdf=pd.DataFrame(quality)
    if not cg.empty:
        cg=cg.merge(qdf[['game_id','organisation_id','possession_eligible','clutch_lineup_eligible','clutch_player_shooting_eligible']],on=['game_id','organisation_id'],how='left',validate='many_to_one')
        flags=cg[cg.possession_eligible.eq(True)].groupby(['competition_id','organisation_id','team_code','kind','group'],dropna=False).game_id.nunique().rename('possession_eligible_games')
        ck=['competition_id','organisation_id','team_code','kind','group']
        ct=ct.merge(flags.reset_index(),on=ck,how='left');ct['possession_eligible_games']=ct.possession_eligible_games.fillna(0).astype(int)
        for name,mask in [('possession_sample_games',cg.off_possessions.gt(0)|cg.def_possessions.gt(0)),('event_sample_games',cg.seconds.gt(0)|cg.points_for.gt(0)|cg.points_against.gt(0))]:
            counts=cg[mask].groupby(ck,dropna=False).game_id.nunique().rename(name)
            ct=ct.merge(counts.reset_index(),on=ck,how='left');ct[name]=ct[name].fillna(0).astype(int)
    if not rc.empty:
        rc['known_time_pct']=100*rc.known_team_seconds/rc.game_seconds.where(rc.game_seconds>0)
        rc['starter_pct']=100*rc.starter/rc.starter_known_games.where(rc.starter_known_games>0)
        rc['closer_pct']=100*rc.closer/rc.closer_known_games.where(rc.closer_known_games>0)
    
    openings=pd.DataFrame(lu,columns=BASE+['phase','players','lineup_known'])
    opkeys=['competition_id','organisation_id','team_code','phase','players','lineup_known']
    opening_totals=openings.groupby(opkeys,dropna=False).game_id.nunique().rename('games').reset_index()
    return dict(rotation_game_stats=r,rotation_competition_stats=rc,rotation_spells=s,rotation_open_close_game=openings,rotation_open_close_competition=opening_totals,clutch_period_stats=rates(c),clutch_game_stats=cg,clutch_competition_stats=ct,clutch_player_shooting_game_stats=shooting_rates(aggregate(h,BASE+['player_id'],SHOT)),clutch_player_shooting_competition_stats=hc,rotation_analytics_quality=pd.DataFrame(quality))
