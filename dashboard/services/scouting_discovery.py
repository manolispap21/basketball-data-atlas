"""Bounded multi-edition discovery over published scouting profiles."""
from dataclasses import dataclass
import json
import math
from .queries import PageQuery, QueryInputError
from .grid_queries import competition_id
from .leaderboards import threshold

@dataclass(frozen=True)
class Metric:
    label: str
    status: str
    denominator: str | None
    games: str | None
    unit: str = ''
    lower: bool = False

METRICS = {}
for field,label in [('points','Points'),('reb_offensive','Offensive rebounds'),('reb_defensive','Defensive rebounds'),('reb_total','Rebounds'),('assists','Assists'),('steals','Steals'),('blocks','Blocks'),('fg3_attempted','3PA'),('turnovers','Turnovers')]:
    k=field+'_per40'
    METRICS[k]=Metric(label+' / 40',k+'_status',k+'_denominator',k+'_games',lower=field=='turnovers')
for k,label in [('ts_pct','True shooting'),('efg_pct','Effective FG'),('fg2_pct','2P'),('fg3_pct','3P'),('ft_pct','FT'),('three_point_attempt_rate_pct','3PA rate'),('ft_attempt_rate_pct','FT attempt rate'),('tov_pct','Turnover rate'),('estimated_usg_pct','Estimated usage'),('estimated_ast_pct','Estimated assist'),('estimated_oreb_pct','Estimated ORB'),('estimated_dreb_pct','Estimated DRB'),('estimated_blk_pct','Estimated BLK')]:
    METRICS[k]=Metric(label+' %',k+'_status',k+'_denominator',k+'_games','%',k=='tov_pct')
for short in ('ts','efg'):
    k='relative_'+short+'_percentage_points'; source=short+'_pct'
    METRICS[k]=Metric('Relative '+short.upper(),'relative_'+short+'_status',source+'_denominator',source+'_games',' pp')
METRICS['true_shooting_added_points']=Metric('True shooting added points','relative_ts_status','ts_pct_denominator','ts_pct_games')
DEFAULT='points_per40'
BASE=('competition_id','player_id','organisation_id','organisation_ids','team_count','team_codes','first_name','last_name','competition_name','competition_season','competition_gender','competition_age','position_exact','position_family','position_status','games_played','minutes','base_status','competition_box_coverage_pct','team_player_box_coverage_pct')
POSITIONS={'all':None,'G':('position_family','G'),'F':('position_family','F'),'C':('position_family','C'),**{p:('position_exact',p) for p in ('PG','SG','SF','PF')}}
MAX_EDITIONS=16

def metric(key):
    if not isinstance(key,str) or key not in METRICS: raise QueryInputError('Select a supported scouting metric.')
    return METRICS[key]

def options():
    return [dict(label=m.label,value=k) for k,m in METRICS.items()]

def query(editions,position,games,minutes,sort,direction,criteria,limit):
    if not isinstance(editions,(list,tuple)) or not 1<=len(editions)<=MAX_EDITIONS: raise QueryInputError('Select 1–16 competition editions.')
    ids=tuple(competition_id(c) for c in editions)
    if len(set(ids))!=len(ids): raise QueryInputError('Duplicate competition selection.')
    if not isinstance(position,str) or position not in POSITIONS: raise QueryInputError('Select a supported declared position.')
    if direction not in ('asc','desc') or type(limit) is not int or limit not in (25,50,100,200): raise QueryInputError('Invalid ordering or result limit.')
    games=threshold(games,integer=True); minutes=threshold(minutes)
    metric(sort)
    if not isinstance(criteria,(tuple,list)) or len(criteria)>3: raise QueryInputError('Use at most three metric criteria.')
    filters=[('base_status','=','ELIGIBLE'),('games_played','>=',games),('minutes','>=',minutes)]
    if POSITIONS[position]: filters.append((POSITIONS[position][0],'=',POSITIONS[position][1]))
    keys=[sort]
    for c in criteria:
        if not isinstance(c,(list,tuple)) or len(c)!=3: raise QueryInputError('Invalid metric criterion.')
        k,op,v=c; metric(k)
        if op not in ('>=','<=') or type(v) not in (int,float) or not math.isfinite(v) or abs(v)>10_000_000: raise QueryInputError('Enter a finite metric threshold.')
        filters.append((k,op,v)); keys.append(k)
    columns=list(BASE)
    for k in dict.fromkeys(keys):
        m=metric(k); columns.extend((k,m.status,m.denominator,m.games))
        filters.extend(((m.status,'=','ELIGIBLE'),(k,'not_null',None)))
    return PageQuery('scouting','scouting_player_profiles',ids,tuple(dict.fromkeys(c for c in columns if c)),((sort,direction),('competition_id','asc'),('player_id','asc')),tuple(dict.fromkeys(filters)),page_size=limit)

def verified_coverage(page,q):
    if page.job!=q.job or page.table!=q.table or page.offset!=0 or page.page_size!=q.page_size or len(page.rows)>q.page_size: raise QueryInputError('Unexpected scouting result.')
    coverage={}
    for c in page.coverage:
        cid=c.get('competition_id')
        if type(cid) is not int or cid not in q.competitions or cid in coverage: raise QueryInputError('Invalid competition coverage.')
        if c.get('missing_columns'): raise QueryInputError('A selected publication lacks required columns. Reduce the selection; no partial schema ranking displayed.')
        coverage[cid]=c
    if set(coverage)!=set(q.competitions): raise QueryInputError('Incomplete coverage metadata.')
    return {cid for cid,c in coverage.items() if c.get('availability') in ('AVAILABLE','EMPTY') and isinstance(c.get('receipt_sha256'),str) and c['receipt_sha256']}

def organisations(row):
    try: ids=json.loads(row['organisation_ids'])
    except (KeyError,ValueError,TypeError): raise QueryInputError('Invalid organisation list.')
    if not isinstance(ids,list) or not ids or any(type(x) is not int or x<=0 for x in ids) or len(set(ids))!=len(ids) or row.get('team_count')!=len(ids): raise QueryInputError('Invalid organisation identity.')
    if (len(ids)==1 and row.get('organisation_id')!=ids[0]) or (len(ids)>1 and row.get('organisation_id') is not None): raise QueryInputError('Ambiguous organisation identity.')
    return ids

def result_rows(page,q):
    valid=verified_coverage(page,q); seen=set(); previous=None; result=[]
    sort,direction=q.order_by[0]
    for r in page.rows:
        cid,pid=r.get('competition_id'),r.get('player_id'); v=r.get(sort)
        if type(cid) is not int or cid not in valid or type(pid) is not int or pid<=0 or (cid,pid) in seen: raise QueryInputError('Invalid or duplicate scouting identity.')
        organisations(r)
        for k,op,x in q.filters:
            y=r.get(k)
            if op=='not_null': ok=type(y) in (int,float) and math.isfinite(y)
            elif op=='=': ok=y==x
            else: ok=type(y) in (int,float) and math.isfinite(y) and (y>=x if op=='>=' else y<=x)
            if not ok: raise QueryInputError('Returned scouting row does not satisfy the requested filters.')
        if previous is not None and (v<previous if direction=='asc' else v>previous): raise QueryInputError('Invalid scouting sort order.')
        previous=v; seen.add((cid,pid)); result.append(r)
    return result
