"""Read-only combined impact profiles. Keep team and model scopes separate."""
from dataclasses import replace
from math import isclose
from .queries import QueryInputError
from .lineup_explorer import positive
from .comparisons import identities
from .player_impact import impact_query, PRODUCTION
from . import single_rapm as single, rapm_reliability as reliability
from .interactive_tables import collect_pages
from .competition_overview import publication_token
from ..metric_display import coverage_message

METHOD = 'supported_full'


def selection(paths, *, profile=False):
    if profile:
        if not isinstance(paths,(tuple,list)) or len(paths)!=1 or not isinstance(paths[0],str):
            raise QueryInputError('Select one player edition.')
        from .entity_catalog import parse_detail
        parsed=parse_detail(paths[0])
        if not parsed or parsed[0]!='players' or paths[0]!='/players/'+'/'.join(map(str,parsed[1])):
            raise QueryInputError('Invalid player edition.')
        ids=(parsed[1],)
    else:
        ids=identities('players',paths)
    for i in ids:
        for v in i:positive(v)
    return ids


def model_queries(comp):
    q=single.requests(comp)
    q['players']=replace(q['players'],columns=(*q['players'].columns,*reliability.SINGLE_UNCERTAINTY))
    return q


def team_queries(ids):
    c,o,p=ids
    return {v:replace(impact_query(c,o,p,0,v,'competition',METHOD),page_size=2) for v in ('onoff','production')}


def checked_page(page,q):
    if (page.job,page.table,page.offset)!=(q.job,q.table,0) or page.has_more or len(page.coverage)!=1 or page.coverage[0].get('competition_id')!=q.competitions[0]:
        raise QueryInputError('Unexpected impact publication scope or incomplete result.')
    token=publication_token(page)
    if page.rows and not token:raise QueryInputError('Unverified impact rows.')
    if any(r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters) for r in page.rows):
        raise QueryInputError('Wrong player or edition in impact rows.')
    return token


def status(page,token,row):
    return dict(state='AVAILABLE' if row else 'NO_PLAYER_ROW' if token else 'UNAVAILABLE',
                receipt=token,coverage=coverage_message(page.summary,page.source_freshness,page.coverage))


def valid_rate(row,key):
    v,n,d,g=(row.get(k) for k in (key,key+'_numerator',key+'_denominator',key+'_games'))
    if not (single.number(n) and single.number(d) and d>0 and single.integer(g,1)):
        if v is not None:raise QueryInputError('Observed rate has no positive matched sample.')
        return None
    if not single.number(v) or not isclose(v,100*n/d,rel_tol=1e-8,abs_tol=1e-8):
        raise QueryInputError('Observed rate disagrees with its matched sample.')
    return v


def validate_onoff(r):
    for state in ('on','off'):
        prefix=state+'_'+METHOD+'_'
        values={}
        for side,metric in (('off','ortg'),('def','drtg')):
            n,d=r.get(prefix+side+'_points'),r.get(prefix+side+'_possessions')
            v=r.get(prefix+metric)
            if single.number(n) and single.number(d) and d>0:
                if not single.number(v) or not isclose(v,100*n/d,rel_tol=1e-8,abs_tol=1e-8):raise QueryInputError('ON/OFF rating disagrees with sample.')
            elif v is not None:raise QueryInputError('ON/OFF rating lacks positive exposure.')
            values[metric]=v
        expected=values['ortg']-values['drtg'] if all(single.number(x) for x in values.values()) else None
        v=r.get(prefix+'net_rating')
        if not same_number(v,expected):raise QueryInputError('ON/OFF net rating mismatch.')
    a,b=(r.get(s+'_'+METHOD+'_net_rating') for s in ('on','off'))
    expected=a-b if single.number(a) and single.number(b) else None
    if not same_number(r.get(METHOD+'_net_rating_diff'),expected):raise QueryInputError('ON minus OFF mismatch.')


def same_number(a,b):
    return a is None if b is None else single.number(a) and isclose(a,b,rel_tol=1e-8,abs_tol=1e-8)


def load(service,entities,paths,*,profile=False):
    ids=selection(paths,profile=profile)
    entries=[]
    for i in ids:
        _,e=entities.detail('players',i)
        if e is None or e.ids!=i:raise QueryInputError('Selected player no longer exists in catalog.')
        entries.append(e)
    def work(session):
        models={};receipts={};out=[]
        for comp in dict.fromkeys(i[0] for i in ids):
            qs=model_queries(comp)
            pages={k:collect_pages(q,lambda p:service._read(session,p)) for k,q in qs.items()}
            tokens={k:checked_page(p,qs[k]) for k,p in pages.items()}
            m,rows=single.validate(pages,qs)
            if m is not None:reliability.validate_single_uncertainty(m,rows)
            models[comp]=(m,{r['player_id']:r for r in rows},pages['players'],tokens['players'])
        for i,e,path in zip(ids,entries,paths):
            m,ratings,mp,mt=models[i[0]];rating=ratings.get(i[2],{})
            result=dict(ids=i,name=e.title,edition=e.competition,team=dict(e.fields).get('team_name',''),path=path,
                        model=m or {},rapm=rating,onoff={},production={},sources={'rapm':status(mp,mt,rating)})
            for k,q in team_queries(i).items():
                p=service._read(session,q);token=checked_page(p,q)
                if len(p.rows)>1:raise QueryInputError('Duplicate player-team-edition rows.')
                if token:
                    rk=(i[0],q.job)
                    if receipts.setdefault(rk,token)!=token:raise QueryInputError('Publication changed during comparison.')
                r=p.rows[0] if p.rows else {}
                if r:
                    if k=='onoff':validate_onoff(r)
                    else:
                        for field in PRODUCTION:valid_rate(r,field)
                result[k]=r;result['sources'][k]=status(p,token,r)
            out.append(result)
        return out
    rows,*_=service._run(work)
    return rows


def common_model(rows):
    """Only a single connected model supports relative RAPM comparison."""
    return bool(rows) and all(r['rapm'] for r in rows) and len({(r['ids'][0],r['sources']['rapm']['receipt'],r['rapm']['component_id']) for r in rows})==1


def model_duplicates(rows):
    keys=[(r['ids'][0],r['ids'][2]) for r in rows if r['rapm']]
    return len(keys)!=len(set(keys))
