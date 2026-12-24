"""Bounded game-level splits; never sum overlapping sub-lineups or average ratings."""
import json
from collections import defaultdict
from dataclasses import replace
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .lineup_explorer import METHODS, positive, exact_players
from .competition_overview import publication_token
from ..metric_display import coverage_message

COUNTS=('off_possessions','def_possessions','off_points','def_points')
BASE=('seconds','points_for','points_against')
MAX_SOURCE_ROWS=10000


def selected_ids(ids):
    if ids is None: return set()
    if not isinstance(ids,list) or len(ids)>64: raise QueryInputError('Select at most 64 player IDs.')
    result={positive(i) for i in ids}
    if len(result)!=len(ids): raise QueryInputError('Duplicate selected player.')
    return result


def request(comp,org,mode,method,include=None,exclude=None,any_of=None,player=0,game=0,group_min=1):
    positive(comp);positive(org)
    if method not in METHODS or mode not in ('exact','custom','onoff'): raise QueryInputError('Unknown analysis mode.')
    inc,exc,any_ids=map(selected_ids,(include,exclude,any_of))
    if type(group_min) is not int or not 1<=group_min<=5 or (any_ids and group_min>len(any_ids)) or (not any_ids and group_min!=1):raise QueryInputError('Invalid minimum number of group players.')
    if inc&exc or any_ids&exc or len(inc)>5: raise QueryInputError('Conflicting player selection.')
    if game:positive(game)
    f=[('organisation_id','=',org)]
    if game:f.append(('game_id','=',game))
    cols=('competition_id','organisation_id','game_id','win'); order=(('game_id','asc'),)
    if mode=='onoff':
        positive(player)
        if inc or exc or any_ids:raise QueryInputError('ON/OFF uses exactly one player.')
        f.append(('player_id','=',player));cols+=('player_id','unknown_seconds','possession_eligible')
        cols+=tuple(s+'_'+k for s in ('on','off') for k in BASE+tuple(method+'_'+k for k in COUNTS))
        return PageQuery('onoff','onoff_game_stats',(comp,),cols,order,tuple(f),page_size=MAX_ROWS)
    if player: raise QueryInputError('Unexpected player selection.')
    if mode=='exact':
        if not 2<=len(inc)<=5 or exc or any_ids:raise QueryInputError('Exact combination requires 2–5 included players only.')
        f.extend((('size','=',len(inc)),('players','=',exact_players(sorted(inc),len(inc)))))
    else:
        if not (inc or exc or any_ids):raise QueryInputError('Choose at least one inclusion, exclusion or any-of condition.')
        f.append(('size','=',5))
    cols+=('size','players','possession_eligible')+BASE
    # Custom subsets of exact fives only: terminal credit is additive across
    # distinct fives. Full-possession credit is NOT equivalent to a custom
    # predicate holding across changing fives; do not expose those ratings.
    if mode=='exact' or method=='terminal': cols+=tuple(method+'_'+k for k in COUNTS)
    return PageQuery('lineups','lineup_game_stats',(comp,),cols,order+(('players','asc'),),tuple(f),page_size=MAX_ROWS)


def validate(rows,q):
    seen=set(); wins={}
    for r in rows:
        if r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters):raise QueryInputError('Unexpected game/scope identity.')
        gid=positive(r.get('game_id'));win=r.get('win')
        if type(win) is not int or win not in (0,1) or (gid in wins and wins[gid]!=win):raise QueryInputError('Invalid or inconsistent game result.')
        wins[gid]=win
        if q.job=='lineups':
            try:
                ids=json.loads(r['players'])
                if exact_players(ids,r['size'])!=r['players']:raise ValueError()
            except (ValueError,TypeError,KeyError):raise QueryInputError('Invalid lineup identity.') from None
        key=(gid,r.get('players') if q.job=='lineups' else r.get('player_id'))
        if key in seen:raise QueryInputError('Duplicate game/lineup identity.')
        seen.add(key)
        if type(r.get('possession_eligible')) is not bool:raise QueryInputError('Invalid possession eligibility.')
        for k in q.columns:
            if k.endswith(('seconds','points_for','points_against','off_possessions','def_possessions','off_points','def_points')):
                v=r.get(k)
                if type(v) not in (int,float) or not 0<=v<10**12 or v!=int(v):raise QueryInputError('Invalid additive count: '+k)
        for state in ('on_','off_') if q.job=='onoff' else ('',):
            if not r['possession_eligible'] and any(r.get(state+m+'_'+k,0) for m in METHODS for k in COUNTS):raise QueryInputError('Ineligible possession counts.')


def summarize(rows,method,prefix='',ratings=True):
    games={r['game_id'] for r in rows}
    out=dict(games=len(games),time_games=len({r['game_id'] for r in rows if r[prefix+'seconds']>0}))
    for k in BASE:out[k]=sum(r[prefix+k] for r in rows) if rows else None
    out['minutes']=out['seconds']/60 if rows else None
    out['plus_minus']=out['points_for']-out['points_against'] if rows else None
    out['pm_per40']=2400*out['plus_minus']/out['seconds'] if out['seconds'] else None
    if ratings:
        p=prefix+method+'_'
        for k in COUNTS:out[k]=sum(r[p+k] for r in rows) if rows else None
        out['sample_games']=len({r['game_id'] for r in rows if r[p+'off_possessions'] or r[p+'def_possessions']})
        for side,rate in [('off','ortg'),('def','drtg')]:out[rate]=100*out[side+'_points']/out[side+'_possessions'] if out[side+'_possessions'] else None
        out['net_rating']=out['ortg']-out['drtg'] if out['ortg'] is not None and out['drtg'] is not None else None
    return out


def splits(rows,mode,method,include=None,exclude=None,any_of=None,group_min=1):
    inc,exc,any_ids=map(selected_ids,(include,exclude,any_of))
    out=[]
    for outcome,sub in [('All',rows),('Wins',[r for r in rows if r['win']==1]),('Losses',[r for r in rows if r['win']==0])]:
        if mode=='custom':
            groups=defaultdict(list)
            for r in sub:
                ids=set(json.loads(r['players']));match=inc<=ids and not exc&ids and (not any_ids or len(any_ids&ids)>=group_min)
                groups['Matches' if match else 'Other known fives'].append(r)
            for label in ('Matches','Other known fives'):out.append(dict(outcome=outcome,state=label,**summarize(groups[label],method,ratings=method=='terminal')))
        elif mode=='onoff':
            on=summarize(sub,method,'on_');off=summarize(sub,method,'off_')
            for label,result in [('ON',on),('OFF',off)]:out.append(dict(outcome=outcome,state=label,unknown_minutes=sum(r['unknown_seconds'] for r in sub)/60 if sub else None,**result))
            out.append(dict(outcome=outcome,state='ON − OFF',games=len({r['game_id'] for r in sub}),**{k:on[k]-off[k] if on[k] is not None and off[k] is not None else None for k in ('ortg','drtg','net_rating','pm_per40')}))
        else:out.append(dict(outcome=outcome,state='Combination',**summarize(sub,method)))
    return out


def load(service,comp,org,mode,method,include=None,exclude=None,any_of=None,player=0,game=0,group_min=1):
    q=request(comp,org,mode,method,include,exclude,any_of,player,game,group_min)
    def read(session):
        rows=[];first=None;token=None
        while True:
            p=service._read(session,replace(q,offset=len(rows),page_size=min(MAX_ROWS,MAX_SOURCE_ROWS-len(rows))))
            t=publication_token(p)
            if first is None:first=p;token=t
            if len(p.coverage)!=1 or p.coverage[0].get('competition_id')!=comp or t!=token:raise QueryInputError('Inconsistent publication coverage.')
            if not token:
                if p.rows:raise QueryInputError('Unverified rows.')
                return first,[],None
            rows.extend(p.rows)
            if len(rows)>MAX_SOURCE_ROWS or (len(rows)==MAX_SOURCE_ROWS and p.has_more):raise QueryInputError('More than 10,000 source rows. Select a single game or exact combination.')
            if not p.has_more:break
            if len(p.rows)!=p.page_size:raise QueryInputError('Incomplete source page.')
        validate(rows,q)
        return first,rows,token
    (p,rows,token),_,_,_=service._run(read)
    return dict(rows=splits(rows,mode,method,include,exclude,any_of,group_min) if rows else [],source_rows=len(rows),receipt=token,message=coverage_message(p.summary,p.source_freshness,p.coverage))
