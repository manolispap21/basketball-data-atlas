"""Read verified shooter buckets and competition-wide player percentiles."""
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .grid_queries import competition_id
from .competition_overview import publication_token
from .team_opponents import DIMENSIONS, SHOTS
from .team_visuals import SHOT_METRICS
from ..metric_display import coverage_message
from analytics.scouting_profile import FEATURES, LABELS

SCOPES={'COMPETITION':'Competition (all eligible players)', 'POSITION_FAMILY':'Declared position family', 'POSITION_EXACT':'Exact declared position'}
RANK_COLUMNS=('competition_id','player_id','scope','peer_group','metric','direction','interpretation','value','peer_count','percentile','status')


def queries(comp,org,pid,dimension):
    comp=competition_id(comp)
    if any(type(x) is not int or not 0<x<10**18 for x in (org,pid)) or dimension not in DIMENSIONS:
        raise QueryInputError('Invalid player identity or shot dimension.')
    return (PageQuery('shots','shot_profile_competition_stats',(comp,),SHOTS,
                      (('statistic_system','asc'),('bucket','asc'),('state','asc')),
                      (('organisation_id','=',org),('direction','=','OFF'),('kind','=','SHOOTER'),('group','=',str(pid)),('dimension','=',dimension)),page_size=MAX_ROWS),
            PageQuery('scouting','scouting_player_percentiles',(comp,),RANK_COLUMNS,
                      (('scope','asc'),('metric','asc')),(('player_id','=',pid),),page_size=MAX_ROWS))


def checked(page,q):
    if len(page.coverage)!=1 or page.coverage[0].get('competition_id')!=q.competitions[0]:
        raise QueryInputError('Unexpected publication coverage.')
    token=publication_token(page)
    msg=coverage_message(page.summary,page.source_freshness,page.coverage)
    if page.has_more:
        return {'rows':[],'message':msg+' More than 200 rows; no partial display.','receipt':token}
    if not token:
        return {'rows':[],'message':msg,'receipt':None}
    seen=set()
    for r in page.rows:
        if r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters):
            raise QueryInputError('Unexpected player or shot identity.')
        key=tuple(r.get(k) for k,_ in q.order_by)
        if key in seen: raise QueryInputError('Duplicate player visual identity.')
        seen.add(key)
    return {'rows':page.rows,'message':msg,'receipt':token}


def load(service,comp,org,pid,dimension):
    qs=queries(comp,org,pid,dimension)
    batch=service.batch(qs)
    if len(batch.pages)!=len(qs): raise QueryInputError('Incomplete player visuals response.')
    shots,ranks=(checked(p,q) for p,q in zip(batch.pages,qs))
    return dict(identity=[qs[0].competitions[0],org,pid],dimension=dimension,shots=shots,ranks=ranks,wall_ms=round(batch.total_ms,1))


def radar_rows(rows,scope,kind):
    if scope not in SCOPES or kind not in FEATURES: raise QueryInputError('Unknown radar selection.')
    from math import isfinite
    def number(x): return type(x) in (int,float) and isfinite(x)
    relevant={r['metric']:r for r in rows if r.get('scope')==scope}
    out=[]
    for metric in FEATURES[kind]:
        r=relevant.get(metric,{}); p=r.get('percentile'); status=r.get('status','NO_PLAYER_ROW')
        if status=='ELIGIBLE' and not (number(p) and 0<=p<=100 and number(r.get('peer_count')) and r['peer_count']>0):
            raise QueryInputError('Invalid eligible percentile or peer count.')
        out.append(dict(metric=metric,label=LABELS[metric],percentile=p if status=='ELIGIBLE' else None,
                        value=r.get('value'),peer_count=r.get('peer_count'),peer_group=r.get('peer_group'),status=status,direction=r.get('direction')))
    return out
