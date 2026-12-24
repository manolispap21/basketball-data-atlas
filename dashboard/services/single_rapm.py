"""Read published edition RAPM; never refit or rank disconnected components together."""
from math import isfinite, isclose
from .queries import PageQuery, QueryInputError
from .interactive_tables import collect_pages
from .competition_overview import publication_token
from ..metric_display import coverage_message

EFFECTS = tuple(f'{model}_{role}' for model in ('rapm','apm') for role in ('off','def','net'))
PLAYER = ('competition_id','player_id','first_name','last_name','team_codes','games','off_possessions','def_possessions','component_id','sample_flag','alpha',*EFFECTS)
SUMMARY = ('competition_id','model','sample','games','players','possessions','alpha','connected_components','intercept_pp100','apm_intercept_pp100','design_columns','design_rank','rank_deficiency','bootstrap_reps','alpha_at_grid_boundary','rapm_nested_cv_rmse_ppp','apm_nested_cv_rmse_ppp','baseline_nested_cv_rmse_ppp','team_ridge_nested_cv_rmse_ppp','rapm_beats_mean_baseline','rapm_beats_team_baseline')
METRICS = {'rapm_net':'Net RAPM','rapm_off':'Offensive RAPM','rapm_def':'Defensive RAPM','apm_net':'Net APM','apm_off':'Offensive APM','apm_def':'Defensive APM'}


def number(v):return type(v) in (int,float) and isfinite(v)
def integer(v,minimum=0):return number(v) and v>=minimum and int(v)==v


def requests(comp):
    if type(comp) is not int or comp<=0:raise QueryInputError('Select a positive edition ID.')
    return {'summary':PageQuery('rapm','rapm_model_summary',(comp,),SUMMARY,(('competition_id','asc'),),page_size=200),
            'players':PageQuery('rapm','rapm_player_ratings',(comp,),PLAYER,(('component_id','asc'),('player_id','asc')),page_size=200)}


def validate(pages,qs):
    for name,q in qs.items():
        p=pages[name]
        if p.job!=q.job or p.table!=q.table or p.offset or p.has_more or len(p.coverage)!=1 or p.coverage[0].get('competition_id')!=q.competitions[0]:raise QueryInputError('Unexpected RAPM result scope.')
        if p.coverage[0].get('missing_columns'):raise QueryInputError('Publication lacks required RAPM columns.')
        if not publication_token(p) and p.rows:raise QueryInputError('Unverified RAPM rows.')
        if any(r.get('competition_id')!=q.competitions[0] for r in p.rows):raise QueryInputError('Wrong RAPM edition.')
    s,p=pages['summary'],pages['players']
    if not s.rows and not p.rows:return None,[]
    if len(s.rows)!=1 or not publication_token(s) or publication_token(s)!=publication_token(p):raise QueryInputError('Inconsistent RAPM publication.')
    m=s.rows[0];rows=p.rows
    if not all(integer(m.get(k),1) for k in ('games','players','possessions','connected_components','design_columns')) or not all(integer(m.get(k)) for k in ('design_rank','rank_deficiency')) or not number(m.get('alpha')) or m['alpha']<=0:raise QueryInputError('Invalid model summary.')
    if m['games']<5 or m['players']!=len(rows) or m['design_columns']!=2*m['players'] or m['design_rank']+m['rank_deficiency']!=m['design_columns']:raise QueryInputError('Model sample/count mismatch.')
    seen=set();components=set();off=deff=0
    for r in rows:
        if not all(integer(r.get(k),1) for k in ('player_id','component_id','games')) or not all(integer(r.get(k)) for k in ('off_possessions','def_possessions')):raise QueryInputError('Invalid player exposure.')
        pid=r['player_id'];o=r['off_possessions'];d=r['def_possessions']
        if pid in seen or r['games']>m['games'] or max(o,d)>m['possessions'] or o+d==0 or r.get('alpha')!=m['alpha']:raise QueryInputError('Inconsistent player sample.')
        expected='ADEQUATE_EXPOSURE_HEURISTIC' if min(o,d)>=100 and r['games']>=5 else 'LOW_EXPOSURE'
        if r.get('sample_flag')!=expected:raise QueryInputError('Inconsistent exposure flag.')
        seen.add(pid);components.add(r['component_id']);off+=o;deff+=d
        for model in ('rapm','apm'):
            a,b,n=(r.get(model+'_'+k) for k in ('off','def','net'))
            for v,valid in ((a,o>0),(b,d>0),(n,o>0 and d>0)):
                if (valid and not number(v)) or (not valid and v is not None):raise QueryInputError('Invalid role-specific coefficient.')
            if n is not None and not isclose(a+b,n,abs_tol=1e-7):raise QueryInputError('Net effect mismatch.')
    if len(components)!=m['connected_components'] or off!=5*m['possessions'] or deff!=5*m['possessions']:raise QueryInputError('Model exposure totals mismatch.')
    return m,rows


def load(service,comp):
    qs=requests(comp)
    pages,*_=service._run(lambda session:{k:collect_pages(q,lambda p:service._read(session,p)) for k,q in qs.items()})
    m,rows=validate(pages,qs)
    return m,rows,{k:coverage_message(p.summary,p.source_freshness,p.coverage) for k,p in pages.items()}


def ranked(rows,metric,games=5,possessions=100,component=0,player=0):
    if metric not in METRICS or not all(integer(x) and x<=10**12 for x in (games,possessions,component,player)):raise QueryInputError('Invalid RAPM filters.')
    selected=[r for r in rows if (not component or r['component_id']==component) and r['games']>=games and min(r['off_possessions'],r['def_possessions'])>=possessions and number(r.get(metric))]
    selected.sort(key=lambda r:(r['component_id'],-r[metric],r['player_id']))
    out=[];previous=None;position=rank=0
    for r in selected:
        k=(r['component_id'],r[metric])
        if previous is None or k[0]!=previous[0]:position=rank=1
        else:
            position+=1
            if k!=previous:rank=position
        if not player or r['player_id']==player:out.append((rank,r))
        previous=k
    return out
