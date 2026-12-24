"""Read exact entity-edition rows and compare like-for-like published metrics."""
from dataclasses import dataclass
import math
from .leaderboards import METRICS
from .queries import PageQuery, QueryInputError
from .grid_queries import competition_id
from .entity_catalog import parse_detail
from .competition_overview import publication_token
from ..metric_display import coverage_message

MAX_ENTITIES = 4

def groups(kind):
    return tuple(dict.fromkeys(m.group for m in METRICS.values() if m.kind == kind))


def metrics(kind, group):
    return {k:m for k,m in METRICS.items() if m.kind == kind and m.group == group}


def identities(kind, selected):
    if kind not in ('players','teams') or not isinstance(selected,(list,tuple)) or not 2 <= len(selected) <= MAX_ENTITIES:
        raise QueryInputError('Select two to four players or teams.')
    result=[]
    for path in selected:
        parsed=parse_detail(path)
        if parsed is None or parsed[0]!=kind or path != '/'+kind+'/'+ '/'.join(map(str,parsed[1])):
            raise QueryInputError('Select valid entity-edition entries of the same type.')
        competition_id(parsed[1][0]); result.append(parsed[1])
    if len(set(result)) != len(result):raise QueryInputError('Select distinct entity-edition entries.')
    return tuple(result)


def options(entries):
    return [dict(value=r.path,label=f'{r.title} · '+(dict(r.fields).get('team_name','')+' · ' if r.kind=='players' and dict(r.fields).get('team_name') else '')+f'{r.competition} · IDs {"/".join(map(str,r.ids))}') for r in entries]


def merge_options(old, selected, new):
    """Keep selected entries when searching for a different name."""
    keep=set(selected or [])
    by_key={o['value']:o for o in (old or []) if o['value'] in keep}
    by_key.update({o['value']:o for o in new})
    return list(by_key.values())


@dataclass(frozen=True)
class Comparison:
    kind:str
    group:str
    ids:tuple
    chart_metric:str


def request(kind, selected, group, chart_metric):
    ids=identities(kind,selected)
    ms=metrics(kind,group)
    if not isinstance(chart_metric,str) or chart_metric not in ms:
        raise QueryInputError('Select a metric from the selected family.')
    return Comparison(kind,group,ids,chart_metric)


def queries(q):
    ms=list(metrics(q.kind,q.group).values())
    if not ms:raise QueryInputError('Invalid metric family.')
    keys=('organisation_id','player_id') if q.kind=='players' else ('organisation_id',)
    names=('team_name','first_name','last_name') if q.kind=='players' else ('team_name',)
    columns=tuple(dict.fromkeys(('competition_id',*keys,*names,'games_played',*(c for m in ms for c in (m.field,m.games,*(s for s,_ in m.samples))))))
    return tuple(PageQuery(ms[0].job,ms[0].table,(ids[0],),columns,tuple((k,'asc') for k in keys),tuple((k,'=',v) for k,v in zip(keys,ids[1:])),page_size=2) for ids in q.ids)


def numeric(v):return type(v) in (int,float) and math.isfinite(v)


def metric_value(row,m):
    v=row.get(m.field);gp=row.get(m.games)
    samples=[(label,row.get(k)) for k,label in m.samples]
    # A published numeric rate with nonpositive/unknown required exposure is not usable.
    valid=numeric(v) and numeric(gp) and gp>0 and all(numeric(s) and s>0 for _,s in samples)
    return dict(value=v if valid else None,games=gp,samples=samples)


def load(service,q,entities):
    if request(q.kind,['/'+q.kind+'/'+ '/'.join(map(str,i)) for i in q.ids],q.group,q.chart_metric)!=q:
        raise QueryInputError('Invalid comparison request.')
    # Catalog supplies context only, never analytics values.
    entries=[]
    for ids in q.ids:
        _,r=entities.detail(q.kind,ids)
        if r is None:raise QueryInputError('Selected entry no longer exists in the catalog; search again.')
        entries.append(r)
    qs=queries(q); pages=service.batch(qs).pages
    if len(pages)!=len(qs):raise QueryInputError('Incomplete comparison result.')
    result=[];receipts={}
    for r,p,query in zip(entries,pages,qs):
        if (p.job,p.table,p.offset)!=(query.job,query.table,0) or p.has_more or len(p.rows)>1:
            raise QueryInputError('Unexpected or duplicate comparison row.')
        token=publication_token(p)
        if token:
            if p.coverage[0].get('competition_id')!=r.ids[0]:raise QueryInputError('Incorrect coverage edition.')
            prev=receipts.setdefault((r.ids[0],p.job),token)
            if prev!=token:raise QueryInputError('Publication changed during comparison.')
        row=p.rows[0] if token and p.rows else {}
        if row:
            keys=('competition_id','organisation_id','player_id') if q.kind=='players' else ('competition_id','organisation_id')
            if tuple(row.get(k) for k in keys)!=r.ids:raise QueryInputError('Unexpected comparison identity.')
        elif p.rows and not token:
            raise QueryInputError('Unverified comparison rows.')
        label=r.title+' · '+(dict(r.fields).get('team_name','')+' · ' if q.kind=='players' and dict(r.fields).get('team_name') else '')+r.competition
        result.append(dict(path=r.path,label=label,name=r.title,edition=r.ids[0],status='VERIFIED_ROW' if row else 'NO_ENTITY_ROW' if token else 'UNAVAILABLE',coverage=coverage_message(p.summary,p.source_freshness,p.coverage),receipt=token,games=row.get('games_played'),values={k:metric_value(row,m) for k,m in metrics(q.kind,q.group).items()}))
    return result
