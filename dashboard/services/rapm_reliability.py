"""Published uncertainty and validation diagnostics. No fitting or possession scans."""
from dataclasses import replace
from math import ceil, isclose, sqrt
from collections import defaultdict
import json
from . import single_rapm as single
from .queries import PageQuery, QueryInputError
from .interactive_tables import collect_pages
from .competition_overview import publication_token
from ..metric_display import coverage_message

ROLES=('off','def','net')
SINGLE_UNCERTAINTY=('bootstrap_valid_draws','loo_valid_fits',*(f'rapm_{r}_{s}' for r in ROLES for s in ('bootstrap_p025','bootstrap_p975','loo_max_abs_shift')))
MULTI_UNCERTAINTY=tuple(f'bootstrap_{r}_{s}' for r in ROLES for s in ('coverage','p025','p975'))
CV=('competition_id','fold','alpha','train_games','test_games','test_possessions','sse','rmse_ppp','test_game_ids')
NESTED=(*CV,'model','unseen_player_role_exposures')
HOLDOUT=('subset','possessions','games','coverage_pct','rapm_rmse','team_ridge_rmse','mean_rmse','rapm_minus_team_rmse','delta_p025','delta_p975')
TEMPORAL=('window','model','alpha','validation_rmse_ppp','selected_by_validation','train_games','train_possessions','test_games','test_possessions','test_rmse_ppp','test_mae_ppp','test_known_possessions','test_known_rmse_ppp')
TUNING=('window','model','alpha','train_games','train_possessions','validation_games','validation_possessions','validation_rmse_ppp')
CURVE=('model','fraction','repeat','alpha','train_games','train_possessions','validation_possessions','validation_rmse','validation_known_possessions')
MODELS=('RAPM','APM','TEAM_RIDGE','BASELINE')
number=single.number
integer=single.integer


def require(ok,message):
    if not ok: raise QueryInputError(message)


def equal(a,b):return number(a) and number(b) and isclose(a,b,rel_tol=1e-8,abs_tol=1e-9)


def interval(lo,hi,expected):
    require((number(lo) and number(hi) and lo<=hi) if expected else lo is None and hi is None,'Invalid or unexpected bootstrap interval.')


def validate_single_uncertainty(m,rows):
    reps=m.get('bootstrap_reps');games=m['games']
    require(integer(reps,20),'Invalid bootstrap repetitions.')
    for r in rows:
        draws=r.get('bootstrap_valid_draws');loo=r.get('loo_valid_fits')
        require(integer(draws) and draws<=reps and integer(loo) and loo<=games,'Invalid uncertainty support.')
        for role in ROLES:
            prefix='rapm_'+role
            interval(r.get(prefix+'_bootstrap_p025'),r.get(prefix+'_bootstrap_p975'),draws>=max(20,int(.8*reps)))
            v=r.get(prefix+'_loo_max_abs_shift')
            require(number(v) and v>=0 if loo else v is None,'Invalid leave-one-game-out shift.')


def validate_cv(m,rows,key):
    groups=defaultdict(list);folds={};seen=set()
    for r in rows:
        k=r.get(key);f=r.get('fold');n=r.get('test_possessions');a=r.get('alpha');err=r.get('sse');rmse=r.get('rmse_ppp')
        require(integer(f,1) and f<=5 and integer(n,1) and number(a) and a>=0 and number(err) and err>=0 and number(rmse) and rmse>=0 and equal(rmse,sqrt(err/n)), 'Invalid CV fold statistics.')
        require(integer(r.get('train_games'),1) and integer(r.get('test_games'),1) and r['train_games']+r['test_games']==m['games'],'Invalid grouped CV game counts.')
        try: ids=json.loads(r['test_game_ids'])
        except (ValueError,TypeError,KeyError) as exc:raise QueryInputError('Invalid fold game IDs.') from exc
        require(isinstance(ids,list) and len(ids)==r['test_games'] and all(integer(i,1) for i in ids) and len(set(ids))==len(ids),'Invalid fold membership.')
        signature=(frozenset(ids),n)
        require(f not in folds or folds[f]==signature,'Different samples within CV fold.')
        folds[f]=signature
        require((k,f) not in seen,'Duplicate CV fold.');seen.add((k,f));groups[k].append(r)
    require(set(folds)==set(range(1,6)) and all(len(g)==5 for g in groups.values()),'Incomplete CV folds.')
    all_ids=[i for ids,_ in folds.values() for i in ids]
    require(len(all_ids)==len(set(all_ids))==m['games'] and sum(n for _,n in folds.values())==m['possessions'],'CV folds do not partition model sample.')
    return {k:sqrt(sum(r['sse'] for r in g)/sum(r['test_possessions'] for r in g)) for k,g in groups.items()}


def single_diagnostics(m,rows,alpha,nested):
    validate_single_uncertainty(m,rows)
    a=validate_cv(m,alpha,'alpha');n=validate_cv(m,nested,'model')
    require(all(number(k) and k>0 for k in a) and m['alpha'] in a and equal(a[m['alpha']],min(a.values())),'Invalid selected CV alpha.')
    require(set(n)==set(MODELS) and all(equal(v,m.get(k.lower()+'_nested_cv_rmse_ppp')) for k,v in n.items()),'Nested CV summary mismatch.')
    return dict(alpha=alpha,nested=nested,alpha_scores=a,nested_scores=n)


def single_requests(comp):
    q=single.requests(comp)
    q['players']=replace(q['players'],columns=(*q['players'].columns,*SINGLE_UNCERTAINTY))
    q['alpha']=PageQuery('rapm','rapm_alpha_cv',(comp,),CV,(('alpha','asc'),('fold','asc')),page_size=200)
    q['nested']=PageQuery('rapm','rapm_nested_cv',(comp,),NESTED,(('model','asc'),('fold','asc')),page_size=200)
    return q


def load_single(service,comp):
    q=single_requests(comp)
    pages,*_=service._run(lambda session:{k:collect_pages(v,lambda p:service._read(session,p)) for k,v in q.items()})
    m,rows=single.validate({k:pages[k] for k in ('summary','players')},{k:q[k] for k in ('summary','players')})
    coverage={k:coverage_message(p.summary,p.source_freshness,p.coverage) for k,p in pages.items()}
    if m is None:return m,rows,coverage,None
    for k in ('alpha','nested'):
        p=pages[k]
        require(p.job=='rapm' and p.table==q[k].table and not p.has_more and not p.offset and publication_token(p)==publication_token(pages['summary']) and all(r.get('competition_id')==comp for r in p.rows),'Unverified or inconsistent CV publication.')
    return m,rows,coverage,single_diagnostics(m,rows,pages['alpha'].rows,pages['nested'].rows)


def validate_multi_uncertainty(entry,by,groups):
    for w,rows in groups.items():
        reps=by[w]['bootstrap_repeats']
        for r in rows:
            for role in ROLES:
                c=r.get(f'bootstrap_{role}_coverage');lo=r.get(f'bootstrap_{role}_p025');hi=r.get(f'bootstrap_{role}_p975')
                if reps:
                    require(number(c) and 0<=c<=1 and equal(c*reps,round(c*reps)),'Invalid bootstrap coverage.')
                    interval(lo,hi,round(c*reps)>=ceil(.9*reps))
                else:
                    require(c is None,'Unexpected bootstrap coverage for unbootstrapped window.')
                    interval(lo,hi,False)


def validate_holdout(rows):
    by={r['subset']:r for r in rows}
    require(len(by)==len(rows) and 'ALL' in by,'Missing or duplicate holdout subsets.')
    total=by['ALL']['possessions'];require(integer(total,1),'Invalid holdout size.')
    for r in rows:
        n=r['possessions'];g=r['games'];require(integer(n) and n<=total and integer(g) and g<=n and bool(n)==bool(g) and equal(r['coverage_pct'],100*n/total),'Invalid holdout subset counts.')
        for k in ('rapm_rmse','team_ridge_rmse','mean_rmse'):
            v=r[k];require(number(v) and v>=0 if n else v is None,'Invalid holdout RMSE.')
        d=r['rapm_minus_team_rmse']
        require(equal(d,r['rapm_rmse']-r['team_ridge_rmse']) if n else d is None,'Invalid holdout RMSE difference.')
        interval(r['delta_p025'],r['delta_p975'],g>1)
    return by


def multi_diagnostics(entry,by,groups,records):
    from analytics.rapm_final import frozen_choices
    import pandas as pd
    validate_multi_uncertainty(entry,by,groups)
    hold=records('final','holdout_common_sample_diagnostics',HOLDOUT)
    temporal=records('experiment','temporal_test_metrics',TEMPORAL)
    tuning=records('experiment','temporal_alpha_validation',TUNING)
    curve=records('final','validation_learning_curve',CURVE)
    h=validate_holdout(hold)
    choices,winners=frozen_choices(pd.DataFrame(tuning),pd.DataFrame(temporal))
    require(winners['RAPM']==entry['primary_window'] and all(w in by and equal(by[w]['alpha'],choices[w,'RAPM'][1]) for w in by),'Final model differs from frozen validation selection.')
    for r in temporal:
        n=r['test_possessions'];k=r['test_known_possessions']
        require(n==h['ALL']['possessions'] and r['test_games']==h['ALL']['games'] and integer(k) and k<=n and all(number(r[x]) and r[x]>=0 for x in ('test_rmse_ppp','test_mae_ppp')),'Invalid temporal holdout sample.')
        require(number(r['test_known_rmse_ppp']) and r['test_known_rmse_ppp']>=0 if k else r['test_known_rmse_ppp'] is None,'Invalid known-player holdout metric.')
        if r['model']=='MEAN' or r['selected_by_validation']:
            field={'MEAN':'mean_rmse','RAPM':'rapm_rmse','TEAM_RIDGE':'team_ridge_rmse'}[r['model']]
            require(equal(r['test_rmse_ppp'],h['ALL'][field]),'Temporal/common holdout mismatch.')
    for r in curve:
        require(r['model'] in ('RAPM','TEAM_RIDGE') and number(r['fraction']) and 0<r['fraction']<=1 and integer(r['repeat'],1) and integer(r['train_games'],1) and integer(r['train_possessions'],1) and integer(r['validation_possessions'],1) and integer(r['validation_known_possessions']) and r['validation_known_possessions']<=r['validation_possessions'] and number(r['validation_rmse']) and r['validation_rmse']>=0 and equal(r['alpha'],choices['ALL',r['model']][1]),'Invalid learning curve row.')
    return dict(holdout=hold,temporal=temporal,tuning=tuning,curve=curve)
