"""Score-state and game-flow analytics. Event and possession samples stay separate."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import numpy as np
import pandas as pd
from .lineup_stats import SIDES, require, game_data, load_lineup_snapshot
from .opponent_stats import EVENT_TABLES, load_events, validate_events
from .rotation_stats import base, BASE
from .oncourt_rates import auxiliary
from .possession_profiles import validate_ledger
from .quality import integer, validate_box, validate_periods
from .loaders import schedule_games, read_game_table

OTHER={'A':'B','B':'A'}
CTX=['seconds','points_for','points_against','off_possessions','def_possessions','off_points','def_points']

def garbage(period,t,margin):
    return period==4 and ((t>=2280 and abs(margin)>=15) or (t>=2100 and abs(margin)>=20))

def context(period,t,margin):
    return 'LEADING' if margin>0 else 'TRAILING' if margin<0 else 'TIED', 'GARBAGE_PROXY' if garbage(period,t,margin) else 'COMPETITIVE_PROXY'

def foul_trouble(period,n):return n>=min(period+1,4)

def score_chain(stints,ev,teams):
    ev=ev.sort_values('event_index');require(ev.elapsed_seconds.is_monotonic_increasing,'FLOW_EVENT_ORDER')
    byst={int(k):list(g.itertuples(index=False)) for k,g in ev.groupby('stint_id',sort=False)}
    score=[0,0];facts=[];intervals=[]
    for r in stints.sort_values(['period_number','start_elapsed','stint_id']).itertuples(index=False):
        require(score==[r.score_a_start,r.score_b_start],'FLOW_STINT_START_SCORE')
        t=int(r.start_elapsed);p=int(r.period_number);sid=int(r.stint_id)
        for e in byst.get(sid,[]):
            end=int(e.elapsed_seconds);require(t<=end<=r.end_elapsed,'FLOW_EVENT_TIME')
            if end>t:intervals.append((p,t,end,*score,sid))
            a,b=score;pa,pb=int(e.points_a),int(e.points_b)
            require(pa>=0 and pb>=0 and not (pa and pb),'FLOW_SCORE_EVENT')
            facts.append(dict(event_index=int(e.event_index),period_number=p,elapsed_seconds=end,clock_seconds=int(e.clock_seconds),stint_id=sid,action_code=e.action_code,team_side=e.team_side,score_a_before=a,score_b_before=b,points_a=pa,points_b=pb,score_a_after=a+pa,score_b_after=b+pb))
            score=[a+pa,b+pb];t=end
        if r.end_elapsed>t:intervals.append((p,t,int(r.end_elapsed),*score,sid))
        require(score==[r.score_a_end,r.score_b_end],'FLOW_STINT_END_SCORE')
    require(score==[teams['A']['points'],teams['B']['points']],'FLOW_FINAL_SCORE')
    require([r['event_index'] for r in facts]==ev.event_index.astype(int).tolist(),'FLOW_EVENT_CHAIN_ORDER')
    return facts,intervals

def scoring_runs(facts):
    """Maximal consecutive scoring events by one team; may cross periods."""
    out=[];run=None
    for e in facts:
        if not (e['points_a'] or e['points_b']):continue
        s='A' if e['points_a'] else 'B';pts=e['points_a']+e['points_b']
        if run is None or run['team_side']!=s:
            if run:out.append(run)
            run=dict(team_side=s,first_event_index=e['event_index'],start_elapsed=e['elapsed_seconds'],start_period=e['period_number'],score_a_before=e['score_a_before'],score_b_before=e['score_b_before'],points=0,scoring_events=0)
        run.update(last_event_index=e['event_index'],end_elapsed=e['elapsed_seconds'],end_period=e['period_number'],score_a_after=e['score_a_after'],score_b_after=e['score_b_after'])
        run['points']+=pts;run['scoring_events']+=1
    if run:out.append(run)
    return out

def time_windows(facts,total,widths=(120,180,300)):
    """Integer-second [start,end) windows; include final endpoint only at game end."""
    out=[];a=np.zeros(total+1,dtype=int);b=a.copy()
    for e in facts:a[e['elapsed_seconds']]+=e['points_a'];b[e['elapsed_seconds']]+=e['points_b']
    ca=np.r_[0,a.cumsum()];cb=np.r_[0,b.cumsum()]
    for w in widths:
        if w>total:continue
        starts=np.arange(total-w+1);ends=starts+w;ix=ends+(ends==total)
        pa=ca[ix]-ca[starts];pb=cb[ix]-cb[starts];diff=pa-pb
        for s in SIDES:
            d=diff if s=='A' else -diff
            for kind,i in [('BEST',int(np.argmax(d))),('WORST',int(np.argmin(d)))]:
                out.append(dict(team_side=s,kind=kind,window_seconds=w,start_elapsed=int(starts[i]),end_elapsed=int(ends[i]),points_for=int((pa if s=='A' else pb)[i]),points_against=int((pb if s=='A' else pa)[i]),plus_minus=int(d[i])))
    return out

def supported_possessions(p,pq,ev):
    validate_ledger(p,ev);quality=pq.set_index('possession_id');linked=ev[ev.possession_id.notna()].groupby('possession_id').event_index.agg(['min','max'])
    out=[]
    for r in p.sort_values('possession_id').itertuples(index=False):
        pid=int(r.possession_id)
        if r.confidence!='SUPPORTED' or bool(quality.loc[pid,'empty_tail']) or pid not in linked.index:continue
        z=linked.loc[pid];out.append(dict(possession_id=pid,period_number=int(r.period_number),offense_team_side=r.offense_team_side,start_elapsed=int(r.start_elapsed),end_elapsed=int(r.end_elapsed),first_event_index=int(z['min']),last_event_index=int(z['max']),points=int(r.points)))
    return out

def possession_windows(rows,width=10):
    out=[]
    for i in range(len(rows)-width+1):
        w=rows[i:i+width]
        if any(b['possession_id']!=a['possession_id']+1 or a['period_number']!=b['period_number'] or a['end_elapsed']!=b['start_elapsed'] for a,b in zip(w,w[1:])):continue
        c=Counter();p=Counter()
        for r in w:s=r['offense_team_side'];c[s]+=1;p[s]+=r['points']
        if not all(c[s] for s in SIDES):continue
        out.append(dict(first_possession_id=w[0]['possession_id'],last_possession_id=w[-1]['possession_id'],period_number=w[0]['period_number'],start_elapsed=w[0]['start_elapsed'],end_elapsed=w[-1]['end_elapsed'],possessions_a=c['A'],possessions_b=c['B'],points_a=p['A'],points_b=p['B'],ortg_a=100*p['A']/c['A'],ortg_b=100*p['B']/c['B'],net_rating_a=100*(p['A']/c['A']-p['B']/c['B'])))
    return out

def timeout_rows(facts,all_pos,supported,eligible=True):
    """Adjacent possession in same period; no skipping unsupported possessions."""
    out=[];ok={r['possession_id']:r for r in supported}
    for e in facts:
        if e['action_code']!='TIMO' or e['team_side'] not in SIDES:continue
        idx=e['event_index'];t=e['elapsed_seconds'];s=e['team_side'];p=e['period_number']
        same=[r for r in all_pos if r.period_number==p]
        spanning=any(r.start_elapsed<t<r.end_elapsed or (pd.notna(r.first_event_index) and pd.notna(r.last_event_index) and r.first_event_index<idx<r.last_event_index) for r in same)
        for phase in ('BEFORE','AFTER'):
            candidates=([r for r in same if pd.notna(r.last_event_index) and r.last_event_index<idx] if phase=='BEFORE' else [r for r in same if pd.notna(r.first_event_index) and r.first_event_index>idx])
            r=(max(candidates,key=lambda x:x.possession_id) if phase=='BEFORE' else min(candidates,key=lambda x:x.possession_id)) if candidates else None
            boundary_ok=r is not None and (r.end_elapsed<=t if phase=='BEFORE' else r.start_elapsed>=t)
            z=ok.get(int(r.possession_id)) if boundary_ok and not spanning else None
            out.append(dict(team_side=s,event_index=idx,period_number=p,elapsed_seconds=t,phase=phase,score_margin=(e['score_a_before']-e['score_b_before'])*(1 if s=='A' else -1),possession_id=int(r.possession_id) if r is not None else None,eligible=bool(z),reason='SUPPORTED' if z else 'POSSESSION_REFERENCE_UNAVAILABLE' if not eligible else 'TIMEOUT_WITHIN_POSSESSION' if spanning or (r is not None and not boundary_ok) else 'NO_ADJACENT_POSSESSION' if r is None else 'UNSUPPORTED',direction=('OFF' if z['offense_team_side']==s else 'DEF') if z else None,points=z['points'] if z else None))
    counts=Counter((r['team_side'],r['phase'],r['possession_id']) for r in out if r['eligible'])
    for r in out:
        if r['eligible'] and counts[r['team_side'],r['phase'],r['possession_id']]>1:r.update(eligible=False,reason='MULTIPLE_TIMEOUTS',direction=None,points=None)
    return out

def context_rows(facts,intervals,supported):
    counts=defaultdict(Counter);byidx={r['event_index']:r for r in facts}
    def add(s,p,t,m,v):
        for dim,b in zip(('SCORE_STATE','GARBAGE_POLICY'),context(p,t,m if s=='A' else -m)):counts[s,dim,b].update(v)
    for p,start,end,a,b,sid in intervals:
        cuts=[start]+[x for x in (2100,2280) if p==4 and start<x<end]+[end]
        for t,u in zip(cuts,cuts[1:]):
            for s in SIDES:add(s,p,t,a-b,{'seconds':u-t})
    for e in facts:
        for s in SIDES:add(s,e['period_number'],e['elapsed_seconds'],e['score_a_before']-e['score_b_before'],{'points_for':e['points_'+s.lower()],'points_against':e['points_'+OTHER[s].lower()]})
    for r in supported:
        e=byidx[r['first_event_index']];m=e['score_a_before']-e['score_b_before']
        for s in SIDES:
            d='off' if r['offense_team_side']==s else 'def';add(s,r['period_number'],r['start_elapsed'],m,{d+'_possessions':1,d+'_points':r['points']})
    return [dict(team_side=s,dimension=d,bucket=b,**{k:c[k] for k in CTX}) for (s,d,b),c in counts.items()]

def foul_exposure(facts,intervals,lookup,aux,flags,players,eligible):
    """Personal box-score foul counts and elapsed ON/OFF/UNKNOWN exposure."""
    foul={int(r.event_index):(s,pid) for r,s,pid,ls,k,sid in aux if k=='fouls'}
    counts=Counter();rows=defaultdict(Counter);bytime=defaultdict(list)
    for e in facts:
        if e['event_index'] in foul:bytime[e['elapsed_seconds']].append(foul[e['event_index']])
    times=iter(sorted(bytime));nxt=next(times,None)
    for p,start,end,a,b,sid in intervals:
        while nxt is not None and nxt<=start:
            counts.update(bytime[nxt]);nxt=next(times,None)
        require(nxt is None or nxt>=end,'FOUL_INTERVAL_SPLIT')
        for s in SIDES:
            if not eligible[s] or not flags[s]['fouls']:continue
            ls=lookup[s][sid]
            for pid in players[s]:
                n=counts[s,pid];state='ON' if pid in ls else 'OFF' if ls else 'UNKNOWN'
                rows[s,pid,n,foul_trouble(p,n)][state.lower()+'_seconds']+=end-start
    return [dict(team_side=s,player_id=pid,fouls_before=n,trouble=tr,**{k:c[k] for k in ('on_seconds','off_seconds','unknown_seconds')}) for (s,pid,n,tr),c in rows.items()]

def score_summary(facts,intervals,runs):
    margins=[0]+[r['score_a_after']-r['score_b_after'] for r in facts if r['points_a'] or r['points_b']]
    leaders=[int(np.sign(m)) for m in margins if m!=0]
    changes=sum(a!=b for a,b in zip(leaders,leaders[1:]))
    ties=sum(a!=0 and b==0 for a,b in zip(margins,margins[1:]))
    out=[]
    for s in SIDES:
        sign=1 if s=='A' else -1;ms=[sign*m for m in margins]
        secs=Counter()
        for p,a,b,sa,sb,sid in intervals:secs[int(np.sign(sign*(sa-sb)))]+=b-a
        out.append(dict(team_side=s,largest_lead=max(ms),largest_deficit=-min(ms),final_margin=ms[-1],lead_changes=changes,ties_after_opening=ties,leading_seconds=secs[1],trailing_seconds=secs[-1],tied_seconds=secs[0],largest_unanswered_run=max([r['points'] for r in runs if r['team_side']==s],default=0),largest_unanswered_run_allowed=max([r['points'] for r in runs if r['team_side']==OTHER[s]],default=0)))
    return out

def add_rates(df):
    df=df.copy();df['plus_minus']=df.points_for-df.points_against;df['minutes']=df.seconds/60
    df['ortg']=100*df.off_points/df.off_possessions.where(df.off_possessions>0);df['drtg']=100*df.def_points/df.def_possessions.where(df.def_possessions>0);df['net_rating']=df.ortg-df.drtg
    return df

def build_game_flow_tables(data,comp,*,source_csv=False):
    data=Path(data);frames=load_lineup_snapshot(data,comp,source_csv=source_csv);events=load_events(data,comp,source_csv);out=defaultdict(list);quality=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game);q=dict(competition_id=comp,game_id=game,event_eligible=False,possession_eligible=False,reason='UNAVAILABLE',possession_reason='UNAVAILABLE',foul_a_eligible=False,foul_b_eligible=False)
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams);require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game);require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
            roster={s:set(players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES};require(all(len(roster[s])>=5 and players[players.team_side.eq(s)].organisation_id.eq(teams[s]['organisation_id']).all() for s in SIDES),'PLAYER_TEAM_MISMATCH')
            _,qq=game_data(comp,game,teams,periods,n,roster,frames,rec);require(rec.get('game_play_by_play_status_code')=='VALID','PBP_METADATA_NOT_VALID')
            pbp=read_game_table(path,'pbp',comp,game);stints=frames['stints'][game];ev,el,ep=(events[k][game] for k in EVENT_TABLES);records,lookup,flags=validate_events(pbp,ev,el,ep,stints,roster,teams,players)
            facts,intervals=score_chain(stints,ev,teams);total=int(stints.end_elapsed.max());require(sum(e[2]-e[1] for e in intervals)==total,'FLOW_TIME_CONSERVATION')
            eligible={x['team_side']:x['stint_eligible'] for x in qq};supported=[];all_pos=[];possok=all(x['possession_eligible'] for x in qq)
            q['possession_reason']='REFERENCE_REVIEW' if not possok else 'SUPPORTED_EVENT_CHECKED'
            if possok:
                try:
                    p=frames['possessions'][game];supported=supported_possessions(p,frames['possession_quality'][game],ev);all_pos=list(p.itertuples(index=False));q['possession_eligible']=True
                except (ValueError,KeyError,TypeError,AttributeError) as exc:q['possession_reason']=str(exc)
            aux,af=auxiliary(pbp,ev,el,lookup,roster,teams,players)
            q.update(event_eligible=True,reason='EVENT_SCORE_CHAIN_MATCHED',game_seconds=total,supported_possessions=len(supported) if q['possession_eligible'] else None,foul_a_eligible=eligible['A'] and af['A']['fouls'],foul_b_eligible=eligible['B'] and af['B']['fouls'])
            def emit(name,rows,side=False):
                for r in rows:
                    b=dict(zip(BASE,base(comp,game,teams,r['team_side']))) if side else dict(competition_id=comp,game_id=game)
                    out[name].append(dict(b,**r))
            for e in facts:
                for s in SIDES:e['lineup_'+s.lower()]=json.dumps(lookup[s][e['stint_id']]) if eligible[s] and lookup[s][e['stint_id']] else None
            runs=scoring_runs(facts)
            for r in runs:
                included=[e for e in facts if r['first_event_index']<=e['event_index']<=r['last_event_index']]
                for s in SIDES:r['observed_lineups_'+s.lower()]=json.dumps([json.loads(x) for x in sorted(set(e['lineup_'+s.lower()] for e in included if e['lineup_'+s.lower()] is not None))])
            ctx=context_rows(facts,intervals,supported)
            for s in SIDES:
                for dim in ('SCORE_STATE','GARBAGE_POLICY'):
                    c=[r for r in ctx if r['team_side']==s and r['dimension']==dim];require(sum(r['seconds'] for r in c)==total and sum(r['points_for'] for r in c)==teams[s]['points'] and sum(r['points_against'] for r in c)==teams[OTHER[s]]['points'],'FLOW_CONTEXT_CONSERVATION')
            summary=score_summary(facts,intervals,runs)
            for r in ctx:
                r['possession_eligible']=q['possession_eligible']
                if not q['possession_eligible']:
                    for k in ('off_possessions','def_possessions','off_points','def_points'):r[k]=None
            emit('game_flow_summary',summary,True)
            emit('game_flow_events',facts);emit('game_flow_runs',runs,True);emit('game_flow_time_windows',time_windows(facts,total),True);emit('game_flow_possession_windows',possession_windows(supported));emit('game_flow_context_game_stats',ctx,True);emit('game_flow_timeouts',timeout_rows(facts,all_pos,supported,q['possession_eligible']),True);emit('game_flow_foul_exposure',foul_exposure(facts,intervals,lookup,aux,af,roster,eligible),True)
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            q.update(event_eligible=False,reason=str(exc),possession_eligible=False,supported_possessions=None,foul_a_eligible=False,foul_b_eligible=False)
            for k in out:out[k]=[r for r in out[k] if r['game_id']!=game]
        quality.append(q)
    names=['game_flow_summary','game_flow_events','game_flow_runs','game_flow_time_windows','game_flow_possession_windows','game_flow_context_game_stats','game_flow_timeouts','game_flow_foul_exposure']
    result={k:pd.DataFrame(out[k]) for k in names};ctx=result['game_flow_context_game_stats']
    optional={
        'game_flow_timeouts':BASE+['team_side','event_index','period_number','elapsed_seconds','phase','score_margin','possession_id','eligible','reason','direction','points'],
        'game_flow_foul_exposure':BASE+['team_side','player_id','fouls_before','trouble','on_seconds','off_seconds','unknown_seconds'],
        'game_flow_possession_windows':['competition_id','game_id','first_possession_id','last_possession_id','period_number','start_elapsed','end_elapsed','possessions_a','possessions_b','points_a','points_b','ortg_a','ortg_b','net_rating_a'],
    }
    for k,cols in optional.items():
        if result[k].empty:result[k]=pd.DataFrame(columns=cols)
    if not ctx.empty:
        keys=['competition_id','organisation_id','team_code','dimension','bucket'];g=ctx.groupby(keys,dropna=False);agg=g[CTX].sum(min_count=1).reset_index();agg['games']=g.game_id.nunique().to_numpy();agg['possession_eligible_games']=g.possession_eligible.sum().to_numpy();result['game_flow_context_competition_stats']=add_rates(agg);result['game_flow_context_game_stats']=add_rates(ctx)
    else:result['game_flow_context_competition_stats']=pd.DataFrame(columns=['competition_id','organisation_id','team_code','dimension','bucket']+CTX)
    t=result['game_flow_timeouts'];tk=['competition_id','organisation_id','team_code','phase','direction']
    if not t.empty:
        g=t[t.eligible.eq(True)].groupby(tk,dropna=False);ta=g.points.agg(['count','sum']).reset_index().rename(columns={'count':'possessions','sum':'points'});ta['games']=g.game_id.nunique().to_numpy();ta['ppp']=ta.points/ta.possessions
    else:ta=pd.DataFrame(columns=tk+['possessions','points','games','ppp'])
    result['game_flow_timeout_competition_stats']=ta
    f=result['game_flow_foul_exposure'];fk=['competition_id','organisation_id','team_code','player_id','fouls_before','trouble'];fv=['on_seconds','off_seconds','unknown_seconds']
    if not f.empty:
        g=f.groupby(fk,dropna=False);fa=g[fv].sum().reset_index();fa['games']=g.game_id.nunique().to_numpy()
    else:fa=pd.DataFrame(columns=fk+fv+['games'])
    result['game_flow_foul_competition_stats']=fa
    result['game_flow_quality']=pd.DataFrame(quality)
    return result
