"""Opponent box profiles and shooting attributed to validated event lineups.
Event and supported full possession samples are independent. Coexistence is
not a defensive matchup assignment. Positions are declared, not inferred.
"""
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import json
import numpy as np
import pandas as pd
from .loaders import schedule_games, read_game_table
from .metrics import finite
from .quality import integer, validate_box, validate_periods
from .team_stats import build_team_tables
from .player_stats import build_player_tables, clean_player
from .player_metrics import COUNTS
from .lineup_stats import load_lineup_snapshot, game_data, lineup, label, common_lineup, require

SIDES=('A','B'); OTHER={'A':'B','B':'A'}
EVENT_TABLES=('event_stints','event_lineups','event_possessions')
SHOT=tuple(f'{k}_{v}' for k in ('fg2','fg3','ft') for v in ('made','attempted'))
COUNTS_E=SHOT+('points','oreb','dreb','turnovers')
VALUES=('seconds','points_for','points_against')+tuple(p+k for p in ('off_','def_') for k in COUNTS_E+('possessions','possession_seconds','opponent_dreb'))
BASE=['competition_id','game_id','organisation_id','opponent_organisation_id','win','period_number']
POS={'PG':'G','SG':'G','G':'G','SF':'F','PF':'F','F':'F','C':'C'}


def position(value):
    p=str(value).strip().upper()
    return p if p in POS else 'UNKNOWN'


def tactics(players, positions):
    ps=[positions.get(p,'UNKNOWN') for p in players]
    result={}
    for key,yes,maybe,threshold in [('declared_center',{'C'},{'UNKNOWN'},1),('two_bigs',{'PF','C'},{'F','UNKNOWN'},2),('three_guards',{'PG','SG','G'},{'UNKNOWN'},3)]:
        n=sum(p in yes for p in ps);upper=n+sum(p in maybe for p in ps)
        result[key]='UNKNOWN' if len(ps)!=5 else 'YES' if n>=threshold else 'NO' if upper<threshold else 'UNKNOWN'
    return result


def complete_sum(s):return s.sum() if s.notna().all() else np.nan

def div(n,d,scale=100):return scale*n/d.where(d.gt(0))


def shooting_rates(t,p=''):
    t=t.copy();g=lambda k:t[p+k]
    for k in ('fg2','fg3','ft'):t[p+k+'_pct']=div(g(k+'_made'),g(k+'_attempted'))
    m=g('fg_made') if p+'fg_made' in t else g('fg2_made')+g('fg3_made');a=g('fg_attempted') if p+'fg_attempted' in t else g('fg2_attempted')+g('fg3_attempted')
    t[p+'fg_made']=m;t[p+'fg_attempted']=a;t[p+'fg_pct']=div(m,a)
    t[p+'efg_pct']=div(m+.5*g('fg3_made'),a);t[p+'ts_pct']=div(g('points'),2*(a+.44*g('ft_attempted')))
    t[p+'three_point_attempt_rate_pct']=div(g('fg3_attempted'),a);t[p+'ft_attempt_rate_pct']=div(g('ft_attempted'),a);t[p+'ft_made_rate_pct']=div(g('ft_made'),a)
    return t


def aggregate(raw,keys,values):
    if raw.empty:return pd.DataFrame(columns=keys+list(values)+['games'])
    g=raw.groupby(keys,dropna=False,sort=True);v=g[list(values)];t=v.sum(min_count=1).where(v.count().eq(g.size(),axis=0)).reset_index();t['games']=g.game_id.nunique().to_numpy();return t


def box_profiles(player_frames):
    p=player_frames['player_game_stats'].copy();keys=BASE[:-1];cols=list(COUNTS)+['seconds_played']
    if p.empty:
        return {f'opponent_{k}_{l}_stats':pd.DataFrame(columns=keys+cols) for k in ('player','position') for l in ('game','competition')}
    p=p[p.participation.eq('PLAYED')].copy();p['declared_position']=p.position.map(position);p['position_group']=p.declared_position.map(POS).fillna('UNKNOWN')
    p=p.rename(columns={'organisation_id':'opponent_organisation_id','opp_organisation_id':'organisation_id','team_code':'opponent_team_code','opp_team_code':'team_code','win':'opponent_win'});p['win']=1-p.opponent_win
    p=p[keys+['player_id','first_name','last_name','declared_position','position_group','team_code','opponent_team_code']+cols]
    def pool(raw,group):
        t=aggregate(raw,group,cols);t['player_games']=raw.groupby(group,dropna=False,sort=True).size().to_numpy()
        for k in cols:t[k+'_per_represented_game']=div(t[k],t.games,1)
        return shooting_rates(t)
    pk=['position_level','position_bucket'];ck=['competition_id','organisation_id'];person=ck+['opponent_organisation_id','player_id']
    pos=pd.concat([p.assign(position_level='declared',position_bucket=p.declared_position),p.assign(position_level='group',position_bucket=p.position_group)],ignore_index=True)
    pc=pool(pos,ck+pk);covered=p.groupby(ck).game_id.nunique().rename('opponent_box_games');pc=pc.merge(covered.reset_index(),on=ck,how='left');pc['represented_game_pct']=div(pc.games,pc.opponent_box_games)
    for k in cols:pc[k+'_per_covered_game']=div(pc[k],pc.opponent_box_games,1)
    people=pool(p,person).merge(p.groupby(person)[['first_name','last_name']].last().reset_index(),on=person,validate='one_to_one')
    return {'opponent_player_game_stats':shooting_rates(p),'opponent_player_competition_stats':people,'opponent_position_game_stats':pool(pos,keys+pk),'opponent_position_competition_stats':pc}


def load_events(data,comp,source_csv):
    root=data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp);info=json.loads((root/'manifest.json').read_text(encoding='utf-8'));out={}
    for name in EVENT_TABLES:
        meta=info['tables'].get(name);require(meta is not None and meta['file']==name+'.parquet','EVENT_TABLE_MANIFEST_'+name)
        df=pd.read_csv(root/(name+'.csv'),low_memory=False) if source_csv else pd.read_parquet(root/meta['file'],engine='pyarrow')
        require(len(df)==meta['rows'] and df.competition_id.eq(comp).fillna(False).all(),'EVENT_TABLE_IDENTITY_'+name)
        out[name]={int(k):g for k,g in df.groupby('game_id')}
    return out


def equal(a,b):return a.astype(object).where(a.notna(),'__NULL__').tolist()==b.astype(object).where(b.notna(),'__NULL__').tolist()


def event_counts(r):
    if r.action_code in ('P2','P3','FT'):
        made=str(r.made_effective).lower();require(made in ('true','false','1','0','1.0','0.0'),'SHOT_MADE_UNKNOWN')
        m=int(made in ('true','1','1.0'));points={'P2':2,'P3':3,'FT':1}[r.action_code];k={'P2':'fg2','P3':'fg3','FT':'ft'}[r.action_code]
        require(r.points_attempted==points and getattr(r,'points_'+r.team_side.lower())==points*m and getattr(r,'points_'+OTHER[r.team_side].lower())==0,'EVENT_SHOT_SCORE')
        return {k+'_attempted':1,k+'_made':m,'points':points*m}
    if r.action_code in ('REB','TREB'):
        desc=str(r.description).lower()
        if 'offensive' in desc:return {'oreb':1}
        if 'defensive' in desc:return {'dreb':1}
    if r.action_code in ('TO','TTO') and r.event_role=='OFFENSE':return {'turnovers':1}
    return {}


def validate_events(pbp,ev,el,ep,stints,roster,teams,players=None):
    pbp,ev,el,ep=[x.sort_values('event_index').reset_index(drop=True) for x in (pbp,ev,el,ep)]
    require(len(pbp)>0 and all(len(x)==len(pbp) and x.event_index.map(integer).all() and not x.event_index.duplicated().any() for x in (pbp,ev,el,ep)),'EVENT_COUNT_OR_DUPLICATE')
    for x in (ev,el,ep):
        for k in ('event_index','period_number','action_code','clock_seconds'):require(equal(pbp[k],x[k]),'EVENT_IDENTITY_'+k)
    for x in (ev,ep):require(equal(pbp.team_side,x.team_side),'EVENT_SIDE')
    for k in ('possession_id','event_role','point_allocation','points_a','points_b','elapsed_seconds'):require(equal(ev[k],ep[k]),'EVENT_POSSESSION_LINK_'+k)
    require(ev.stint_id.map(integer).all() and set(ev.stint_id)<=set(stints.stint_id),'EVENT_STINT_ID')
    st=stints.set_index('stint_id');lookup={s:{int(i):lineup(v,roster[s]) for i,v in st['lineup_'+s.lower()].items()} for s in SIDES}
    require(st.period_number.reindex(ev.stint_id).tolist()==ev.period_number.tolist(),'EVENT_STINT_PERIOD')
    require(ev.elapsed_seconds.map(integer).all() and (st.start_elapsed.reindex(ev.stint_id).to_numpy()<=ev.elapsed_seconds.to_numpy()).all() and (st.end_elapsed.reindex(ev.stint_id).to_numpy()>=ev.elapsed_seconds.to_numpy()).all(),'EVENT_STINT_TIME')
    for s in SIDES:
        k='points_'+s.lower();tot=ev.groupby('stint_id')[k].sum().reindex(st.index,fill_value=0)
        require(ev[k].map(integer).all() and tot.eq(st[k]).all(),'EVENT_STINT_SCORE')
    j=ev.copy()
    for k in ('player_id','organisation_id','made_effective','points_attempted','description'):j[k]=pbp[k]
    for s in SIDES:j['before_'+s.lower()]=el['lineup_'+s.lower()+'_before']
    records=[];totals={s:Counter() for s in SIDES};unknown=Counter();actor_counts=defaultdict(Counter)
    for r in j[j.action_code.isin(['P2','P3','FT','REB','TREB','TO','TTO'])].itertuples(index=False):
        require(r.team_side in SIDES,'STAT_EVENT_SIDE');s=r.team_side;v=event_counts(r)
        if not v:
            if r.action_code in ('REB','TREB'):unknown[s]+=1
            continue
        require(r.organisation_id==teams[s]['organisation_id'],'STAT_EVENT_TEAM_ID')
        pid=int(r.player_id) if integer(r.player_id) and r.player_id>0 else None
        if pid is not None:require(pid in roster[s],'STAT_EVENT_ACTOR_ID')
        ls={d:lookup[d][int(r.stint_id)] for d in SIDES}
        for d in SIDES:
            require(lineup(getattr(r,'lineup_'+d.lower()),roster[d])==ls[d],'STAT_EVENT_STINT_LINEUP')
            require(lineup(getattr(r,'before_'+d.lower()),roster[d])==ls[d],'STAT_EVENT_BEFORE_LINEUP')
        if pid is not None and ls[s]:require(pid in ls[s],'STAT_EVENT_ACTOR_NOT_ON_COURT')
        totals[s].update(v);records.append((r,s,pid,ls,v))
        if pid is not None:actor_counts[pid].update(v)
    flags={}
    for s in SIDES:
        t=teams[s];v=totals[s];require(all(finite(t[k]) and v[k]==t[k] for k in SHOT+('points',)),'EVENT_SHOOTING_REFERENCE')
        flags[s]=dict(rebounds_ok=all(finite(t[k]) and v[a]==t[k] for a,k in [('oreb','reb_offensive'),('dreb','reb_defensive')]),turnovers_ok=finite(t['turnovers']) and v['turnovers']==t['turnovers'],unknown_rebound_events=unknown[s])
        # Team totals alone do not validate the identity of an individual shooter.
        flags[s]['player_shooting_ok']=players is not None and all(finite(row[k]) and row[k]==actor_counts[int(row['player_id'])][k] for row in players[players.team_side.eq(s)].to_dict('records') for k in SHOT)
        for name,metrics in [('player_rebounds_ok',(('oreb','reb_offensive'),('dreb','reb_defensive'))),('player_turnovers_ok',(('turnovers','turnovers'),))]:
            flags[s][name]=players is not None and all(finite(row[k]) and row[k]==actor_counts[int(row['player_id'])][a] for row in players[players.team_side.eq(s)].to_dict('records') for a,k in metrics)
    return records,lookup,flags


def group_keys(seq,active,positions):
    common=common_lineup(seq);complete=bool(seq) and all(seq);union=set().union(*map(set,seq)) if complete else set()
    for n in range(2,len(common)+1):
        for ids in combinations(common,n):yield ('lineup',n,label(ids),'')
    for pid in active:
        state='UNKNOWN' if not complete else 'ON' if pid in common else 'MIXED' if pid in union else 'OFF'
        yield ('onoff',1,str(pid),state)
    tt=[tactics(x,positions) for x in seq]
    for k in ('declared_center','two_bigs','three_guards'):
        vals={x[k] for x in tt};yield ('tactical',0,k,'UNKNOWN' if 'UNKNOWN' in vals else next(iter(vals)) if len(vals)==1 else 'MIXED')


def event_game(comp,game,teams,players,stints,frames,records,lookup,flags,q):
    eligible={x['team_side']:x['stint_eligible'] for x in q};pos_ok={x['team_side']:x['possession_eligible'] for x in q}
    active={s:set() for s in SIDES};positions={s:{} for s in SIDES}
    for r in players.to_dict('records'):
        s=r['team_side'];pid=int(r['player_id']);positions[s][pid]=position(r.get('position'))
        if clean_player(r)['participation']=='PLAYED':active[s].add(pid)
    for s in SIDES:active[s]|=set().union(*map(set,lookup[s].values()))
    store=defaultdict(Counter);pairs=defaultdict(Counter);position_states=defaultdict(Counter);event_links=defaultdict(list);pos_shots=defaultdict(lambda:{s:Counter() for s in SIDES});coverage={s:Counter() for s in SIDES}
    def base(s,p):return (comp,game,int(teams[s]['organisation_id']),int(teams[OTHER[s]]['organisation_id']),int(teams[s]['points']>teams[OTHER[s]]['points']),int(p))
    def emit(s,p,seq,sample,updates):
        if eligible[s]:
            for k in group_keys(seq,active[s],positions[s]):store[base(s,p)+(sample,)+k].update(updates)
    def buckets(pos):return (('declared',pos),('group',POS.get(pos,'UNKNOWN')))
    for r in stints.itertuples(index=False):
        for s in SIDES:
            o=OTHER[s];ls=lookup[s][int(r.stint_id)];other=lookup[o][int(r.stint_id)]
            emit(s,r.period_number,[ls],'event',dict(seconds=r.duration_seconds,points_for=getattr(r,'points_'+s.lower()),points_against=getattr(r,'points_'+o.lower())))
            if eligible[s] and eligible[o] and ls and other and flags[o]['player_shooting_ok']:
                bucket_counts=Counter(b for attacker in other for b in buckets(positions[o][attacker]))
                for defender in active[s]:
                    state='ON' if defender in ls else 'OFF'
                    for (level,bucket),count in bucket_counts.items():
                        position_states[base(s,r.period_number)+(defender,state,level,bucket)].update(opponent_player_seconds=r.duration_seconds*count)
                for defender in ls:
                    for attacker in other:pairs[base(s,r.period_number)+(defender,attacker,positions[o][attacker])].update(seconds=r.duration_seconds)
    for r,s,pid,ls,v in records:
        if pd.notna(r.possession_id):
            pid_pos=int(r.possession_id);pos_shots[pid_pos][s].update(v);event_links[pid_pos].append((int(r.stint_id),int(r.period_number)))
        for d in SIDES:
            if eligible[d]:
                pref='off_' if d==s else 'def_';emit(d,r.period_number,[ls[d]],'event',{pref+k:value for k,value in v.items()})
                coverage[d][pref+'events']+=1
                if ls[d]:coverage[d][pref+'known_events']+=1
                if r.action_code in ('P2','P3','FT'):
                    coverage[d][pref+'shot_events']+=1
                    if ls[d]:coverage[d][pref+'known_shot_events']+=1
        o=OTHER[s]
        if pid is not None and eligible[s] and eligible[o] and ls[s] and ls[o] and pid in ls[s] and flags[s]['player_shooting_ok']:
            for defender in ls[o]:pairs[base(o,r.period_number)+(defender,pid,positions[s][pid])].update(v)
            for defender in active[o]:
                state='ON' if defender in ls[o] else 'OFF'
                for level,bucket in buckets(positions[s][pid]):
                    position_states[base(o,r.period_number)+(defender,state,level,bucket)].update(v)
    if any(pos_ok.values()):
        p=frames['possessions'][game];seg=frames['possession_stints'][game];pq=frames['possession_quality'][game].set_index('possession_id');segments=seg.groupby('possession_id').stint_id.apply(list).to_dict()
        for r in p.itertuples(index=False):
            if r.confidence!='SUPPORTED' or bool(pq.loc[r.possession_id,'empty_tail']):continue
            s=r.offense_team_side;o=OTHER[s];v=pos_shots[r.possession_id][s];opp=pos_shots[r.possession_id][o]
            # Exact event count and scoring reconciliation. Technical points remain event-only.
            if (any(sid not in segments[r.possession_id] or period!=r.period_number for sid,period in event_links[r.possession_id]) or v['fg2_attempted']+v['fg3_attempted']!=r.field_goal_attempts or v['ft_attempted']!=r.free_throw_attempts or v['points']!=r.points or v['turnovers']!=r.turnovers or v['oreb']!=r.offensive_rebounds or opp['points'] or opp['fg2_attempted'] or opp['fg3_attempted'] or opp['ft_attempted']):
                for d in SIDES:coverage[d]['supported_possession_event_mismatches']+=1
                continue
            for d in SIDES:
                if not pos_ok[d]:continue
                pref='off_' if d==s else 'def_';seq=[lookup[d][int(i)] for i in segments[r.possession_id]]
                update={pref+k:value for k,value in v.items() if k!='dreb'};update.update({pref+'possessions':1,pref+'possession_seconds':r.duration_seconds,pref+'opponent_dreb':opp['dreb']})
                emit(d,r.period_number,seq,'supported_full_event_checked',update);coverage[d]['supported_event_checked_possessions']+=1
    rows=[]
    for key,v in store.items():
        d=next(s for s in SIDES if teams[s]['organisation_id']==key[2]);o=OTHER[d]
        row=dict(zip(BASE+['sample','kind','size','group','state'],key));row.update({k:v[k] for k in VALUES});sample=row['sample']
        for pref,src in (('off_',d),('def_',o)):
            if not flags[src]['rebounds_ok']:row[pref+'oreb']=row[pref+'dreb']=np.nan
            if not flags[src]['turnovers_ok']:row[pref+'turnovers']=np.nan
            if sample=='event':
                for k in ('possessions','possession_seconds','opponent_dreb'):row[pref+k]=np.nan
            else:
                row[pref+'dreb']=np.nan
                if not flags[OTHER[src]]['rebounds_ok']:row[pref+'opponent_dreb']=np.nan
        if sample!='event':
            for k in ('seconds','points_for','points_against'):row[k]=np.nan
        rows.append(row)
    pair_rows=[]
    for key,v in pairs.items():
        row=dict(zip(BASE+['defender_player_id','opponent_player_id','opponent_position'],key));row.update({k:v[k] for k in ('seconds',)+COUNTS_E})
        d=next(s for s in SIDES if teams[s]['organisation_id']==key[2]);src=OTHER[d]
        if not flags[src]['rebounds_ok'] or not flags[src]['player_rebounds_ok']:row['oreb']=row['dreb']=np.nan
        if not flags[src]['turnovers_ok'] or not flags[src]['player_turnovers_ok']:row['turnovers']=np.nan
        pair_rows.append(row)
    state_rows=[]
    for key,v in position_states.items():
        row=dict(zip(BASE+['defender_player_id','state','position_level','position_bucket'],key));row.update({k:v[k] for k in ('opponent_player_seconds',)+COUNTS_E})
        d=next(s for s in SIDES if teams[s]['organisation_id']==key[2]);src=OTHER[d]
        if not flags[src]['rebounds_ok'] or not flags[src]['player_rebounds_ok']:row['oreb']=row['dreb']=np.nan
        if not flags[src]['turnovers_ok'] or not flags[src]['player_turnovers_ok']:row['turnovers']=np.nan
        state_rows.append(row)
    for x in q:
        d=x['team_side'];x.update(flags[d]);x.update({k:coverage[d][k] for k in ('off_events','off_known_events','def_events','def_known_events','off_shot_events','off_known_shot_events','def_shot_events','def_known_shot_events','supported_event_checked_possessions','supported_possession_event_mismatches')});x['coexistence_eligible']=eligible[d] and eligible[OTHER[d]] and flags[OTHER[d]]['player_shooting_ok'];x['event_eligible']=eligible[d];x['event_reason']='EVENT_SHOOTING_REFERENCE_MATCHED' if eligible[d] else 'LINEUP_REFERENCE_REVIEW'
    return rows,pair_rows,state_rows


def add_event_rates(t):
    t=t.copy();t['minutes']=t.seconds/60;t['plus_minus']=t.points_for-t.points_against
    for p in ('off_','def_'):
        t=shooting_rates(t,p);t[p+'tov_pct']=div(t[p+'turnovers'],t[p+'possessions'])
        other='def_' if p=='off_' else 'off_';den=t[p+'opponent_dreb'].where(t['sample'].ne('event'),t[other+'dreb'])
        t[p+'oreb_pct']=div(t[p+'oreb'],t[p+'oreb']+den)
    t['ortg']=div(t.off_points,t.off_possessions);t['drtg']=div(t.def_points,t.def_possessions);t['net_rating']=t.ortg-t.drtg;t['sample_minutes']=(t.off_possession_seconds+t.def_possession_seconds)/60
    return t


def build_opponent_tables(data,comp,*,box_only=False,source_csv=False,player_frames=None):
    data=Path(data)
    pf=build_player_tables(data,comp,box_only=True) if player_frames is None else player_frames
    out=box_profiles(pf)
    quality=[];rows=[];pairs=[];position_onoff=[];root=data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)
    available=not box_only and (root/'manifest.json').exists()
    if available:frames=load_lineup_snapshot(data,comp,source_csv=source_csv);events=load_events(data,comp,source_csv)
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game)
        q=[dict(competition_id=comp,game_id=game,team_side=s,organisation_id=rec.get('team_'+s.lower()+'_organisation_id'),event_eligible=False,event_reason='BOX_ONLY' if box_only else 'NO_RECONSTRUCTION',stint_eligible=False,possession_eligible=False) for s in SIDES]
        if available:
            try:
                teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams);require(n is not None,'INVALID_PERIOD_REFERENCE')
                players=read_game_table(path,'box_players',comp,game);require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
                roster={s:set(players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES};require(all(len(roster[s])>=5 and players[players.team_side.eq(s)].organisation_id.eq(teams[s]['organisation_id']).all() for s in SIDES),'PLAYER_TEAM_MISMATCH')
                _,qq=game_data(comp,game,teams,periods,n,roster,frames,rec);require(rec.get('game_play_by_play_status_code')=='VALID','PBP_METADATA_NOT_VALID')
                stints=frames['stints'][game];records,lookup,flags=validate_events(read_game_table(path,'pbp',comp,game),*(events[k][game] for k in EVENT_TABLES),stints,roster,teams,players)
                rr,pp,oo=event_game(comp,game,teams,players,stints,frames,records,lookup,flags,qq);rows.extend(rr);pairs.extend(pp);position_onoff.extend(oo);q=qq
            except (ValueError,KeyError,TypeError,AttributeError) as exc:
                for x in q:x['event_reason']=str(exc)
        quality.extend(q)
    raw=pd.DataFrame(rows,columns=BASE+['sample','kind','size','group','state']+list(VALUES));pair=pd.DataFrame(pairs,columns=BASE+['defender_player_id','opponent_player_id','opponent_position','seconds']+list(COUNTS_E))
    for kind in ('lineup','onoff','tactical'):
        sub=raw[raw.kind.eq(kind)].drop(columns='kind');extra=['sample','size','group','state'];gkeys=BASE[:-1]+extra;ckeys=['competition_id','organisation_id']+extra
        for level,keys in [('game',gkeys),('competition',ckeys)]:
            t=aggregate(sub,keys,VALUES);out[f'{kind}_shooting_{level}_stats']=add_event_rates(t) if not t.empty else t
        out[f'{kind}_shooting_period_stats']=add_event_rates(sub) if not sub.empty else sub
    for level,keys in [('game',BASE[:-1]+['defender_player_id','opponent_player_id','opponent_position']),('competition',['competition_id','organisation_id','opponent_organisation_id','defender_player_id','opponent_player_id','opponent_position'])]:
        t=aggregate(pair,keys,('seconds',)+COUNTS_E)
        if not t.empty:t=shooting_rates(t);t['minutes']=t.seconds/60;t['points_per40_shared_minutes']=div(t.points,t.seconds,2400)
        out[f'opponent_coexistence_{level}_stats']=t
    extra=['defender_player_id','state','position_level','position_bucket'];cols=('opponent_player_seconds',)+COUNTS_E
    po=pd.DataFrame(position_onoff,columns=BASE+extra+list(cols))
    for level,keys in [('game',BASE[:-1]+extra),('competition',['competition_id','organisation_id']+extra)]:
        t=aggregate(po,keys,cols)
        if not t.empty:
            t=shooting_rates(t);t['opponent_player_minutes']=t.opponent_player_seconds/60;t['points_per40_opponent_player_minutes']=div(t.points,t.opponent_player_seconds,2400)
        out[f'opponent_position_onoff_{level}_stats']=t
    q=pd.DataFrame(quality);bq=pf['player_analytics_quality'][['game_id','team_side','player_box_eligible']].copy();bq['team_side']=bq.team_side.map(OTHER)
    out['opponent_analytics_quality']=q.merge(bq.rename(columns={'player_box_eligible':'opponent_box_eligible'}),on=['game_id','team_side'],how='left',validate='one_to_one')
    schedule=schedule_games(data,comp)
    identity=pd.concat([schedule[[f'team_{s}_organisation_id',f'team_{s}_code']].rename(columns={f'team_{s}_organisation_id':'organisation_id',f'team_{s}_code':'team_code'}) for s in ('a','b')],ignore_index=True)
    codes=identity.groupby('organisation_id').team_code.agg(lambda x:x.dropna().iloc[0] if x.dropna().nunique()==1 else None)
    for name,t in out.items():
        if 'organisation_id' in t and 'team_code' not in t:t['team_code']=t.organisation_id.map(codes)
        if 'opponent_organisation_id' in t and 'opponent_team_code' not in t:t['opponent_team_code']=t.opponent_organisation_id.map(codes)
        if name.startswith('lineup_shooting_'):t['players']=t.group
        if name.startswith('onoff_shooting_'):t['player_id']=pd.to_numeric(t.group,errors='raise').astype('Int64')
        if name.startswith('tactical_shooting_'):t['tactic']=t.group
    return out
