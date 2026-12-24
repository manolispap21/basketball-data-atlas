"""Compact model diagnostic views; all estimates come from the verified publication."""
from dash import html
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.rapm_reliability import number, ROLES, HOLDOUT, TEMPORAL, TUNING, CURVE


def cell(v,dec=3):return num(v,f'{v:.{dec}f}' if number(v) else '—')


def detail(title,children):return html.Details([html.Summary(title),*children],className='grid-glossary')


def single_columns():
    return ['Valid bootstrap draws','Valid LOGO fits',*[f'{r.upper()} {s}' for r in ROLES for s in ('2.5%','97.5%','LOGO max shift')]]


def single_cells(r):
    return [cell(r.get('bootstrap_valid_draws'),0),cell(r.get('loo_valid_fits'),0),*[cell(r.get(f'rapm_{role}_{s}'),2) for role in ROLES for s in ('bootstrap_p025','bootstrap_p975','loo_max_abs_shift')]]


def multi_columns():return [f'{r.upper()} {s}' for r in ROLES for s in ('bootstrap support %','2.5%','97.5%')]


def multi_cells(r):
    out=[]
    for role in ROLES:
        c=r.get(f'bootstrap_{role}_coverage')
        out.extend([cell(100*c if number(c) else None,1),cell(r.get(f'bootstrap_{role}_p025'),2),cell(r.get(f'bootstrap_{role}_p975'),2)])
    return out


def single_panel(m,d,key):
    headers=['Model','Pooled nested CV RMSE (PPP)']
    nested=interactive_table(headers,[[k,cell(v)] for k,v in sorted(d['nested_scores'].items(),key=lambda kv:kv[1])],key+'-nested-summary')
    alpha=interactive_table(['Alpha','Pooled tuning CV RMSE (PPP)','Selected'],[[cell(k),cell(v),'Yes' if k==m['alpha'] else 'No'] for k,v in sorted(d['alpha_scores'].items())],key+'-alpha-summary')
    fold_headers=['Model','Fold','Alpha','Train games','Test games','Test possessions','RMSE (PPP)','Unseen role exposures']
    folds=interactive_table(fold_headers,[[r['model'],cell(r['fold'],0),cell(r['alpha']),cell(r['train_games'],0),cell(r['test_games'],0),cell(r['test_possessions'],0),cell(r['rmse_ppp']),cell(r['unseen_player_role_exposures'],0)] for r in d['nested']],key+'-folds')
    return detail('Model reliability & validation',[
        html.P(f"Game-cluster bootstrap: {m['bootstrap_reps']} draws. Leave-one-game-out (LOGO) shifts are maximum absolute changes, not standard errors. RAPM percentile intervals are conditional on model/sample and fixed alpha; they are not guarantees of future impact. APM intervals are not published."),
        html.P(f"Design rank {m['design_rank']} / {m['design_columns']} · Rank deficiency {m['rank_deficiency']} · Selected alpha {m['alpha']:g} · Grid boundary: {m.get('alpha_at_grid_boundary')}. Lower RMSE is better; all RMSEs are points per possession (PPP), not per 100."),
        html.H4('Nested game-held-out CV · baseline comparison'),nested,
        html.H4('Full-sample alpha tuning · not independent holdout'),alpha,
        detail('Nested CV fold breakdown',[folds]),
        html.P('Player intervals and valid draw counts are available via Visible columns in the ratings table. Missing intervals remain blank; an interval crossing zero is not proof of no effect.',className='muted')])


def field_table(rows,fields,key):
    text={'model','subset','window','selected_by_validation'}
    ints={'possessions','games','train_games','train_possessions','test_games','test_possessions','test_known_possessions','validation_games','validation_possessions','validation_known_possessions','repeat'}
    return interactive_table([k.replace('_',' ') for k in fields],[[str(r[k]) if k in text else cell(r[k],0 if k in ints else 3) for k in fields] for r in rows],key)


def multi_panel(entry,w,d):
    return detail('Model reliability & validation',[
        html.P(f"Validation starts {entry['validation_start']} · Temporal holdout starts {entry['test_start']} · Ends before {entry['as_of_exclusive']}. Holdout comparisons use pre-holdout models; final ratings are refitted through cutoff and are not independently validated by these same games."),
        html.P(f"Bootstrap intervals are published only for the primary window ({entry['primary_window']}); selected window: {w}. Support below 90% is not sufficient for published bounds. No multi-cohort LOGO estimates are published. Intervals are conditional, not forecasts."),
        html.H4('Common-sample holdout · RAPM vs team ridge vs mean'),
        html.P('Negative RAPM minus team RMSE favors RAPM. Bounds are paired game-bootstrap percentiles for RMSE differences. Subsets overlap except the unknown-role buckets; do not sum overlapping subsets.',className='muted'),
        field_table(d['holdout'],HOLDOUT,'multi-rapm-holdout'),
        detail('Temporal test metrics by window',[field_table(d['temporal'],TEMPORAL,'multi-rapm-temporal')]),
        detail('Validation alpha grid',[field_table(d['tuning'],TUNING,'multi-rapm-tuning')]),
        detail('Exploratory learning curve · validation only',[html.P('Fixed ALL-window alpha tuned on this same validation sample. Not independent holdout evidence.',className='muted'),field_table(d['curve'],CURVE,'multi-rapm-curve')])])
