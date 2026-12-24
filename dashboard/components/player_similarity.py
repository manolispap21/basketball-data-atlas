"""Opt-in player similarity and bounded feature comparisons."""
import logging
from dash import Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.player_similarity import request,load,target_options,TOP,COVERAGE
from ..services.scouting_discovery import METRICS
from ..services.queries import QueryInputError,QueryBusy
from ..charts.player_similarity import comparison
LOG=logging.getLogger(__name__)


def dropdown(id,options,**kw): return dcc.Dropdown(id=id,options=options,className='catalog-select',**kw)
def opts(items): return [dict(label=l,value=v) for l,v in items]
def name(r): return ' '.join(str(r.get(k) or '') for k in ('first_name','last_name')).strip() or f"Player {r['player_id']}"
def key(r): return f"{r['competition_id']}:{r['player_id']}"
def cell(v,dec=1,suffix=''): return num(v,'—' if v is None else f'{v:.{dec}f}{suffix}')


def panel(row=None):
    target=target_options([row]) if row is not None else []
    return html.Details([html.Summary('Player similarity'),html.P('Find statistically similar player-edition profiles. Role and production are compared using published competition-relative percentiles, not raw totals. Only compatible editions and identical scouting policies are accepted.',className='muted'),
        html.Div([html.Label(['Search target by name or ID',dcc.Input(id='similarity-search',type='text',maxLength=160,placeholder='Player name',className='catalog-input')]),html.Button('Search targets',id='similarity-search-button',n_clicks=0,type='button',className='button button-secondary')],className='catalog-controls'),
        html.P(id='similarity-search-status',className='muted'),
        html.Div([html.Label(['Target player and edition',dropdown('similarity-target',target,value=target[0]['value'] if target else None,placeholder='Select target')]),
        html.Label(['Additional editions (optional)',dropdown('similarity-editions',[],multi=True,placeholder='Target edition is always included')]),
        html.Label(['Similarity mode',dropdown('similarity-mode',opts([('Role / style','role'),('Production','production')]),value='role',clearable=False)]),
        html.Label(['Position',dropdown('similarity-position',opts([('Same position family','family'),('Same exact position','exact'),('Any position','any')]),value='family',clearable=False)]),
        html.Label(['Minimum shared features',dropdown('similarity-coverage',opts([(f'{v:.0%}',v) for v in COVERAGE]),value=.8,clearable=False)]),
        html.Label(['Results',dropdown('similarity-top',opts([(str(v),v) for v in TOP]),value=10,clearable=False)])],className='catalog-controls lineup-controls'),
        html.Button('Find similar players',id='similarity-load',n_clicks=0,type='button',className='button'),
        dcc.Loading(html.Div(id='similarity-results',children=html.P('Select a target and find similar players.',className='muted')),delay_show=180)],className='page-section')


def render(result):
    rows,details,meta=result['rows'],result['details'],result['meta']
    coverage=[html.Li(f'Edition {c}: VERIFIED · receipt {h}') for c,h in meta['receipt_sha256'].items()]
    coverage += [html.Li(f'Edition {c}: {reason}') for c,reason in meta['skipped_competitions'].items()]
    status=html.Div([html.H3('Similar players · '+str(meta['target_name'])),html.P(f"Mode: {meta['mode']} · Position: {meta['position_filter']} · {meta['counts'].get('ELIGIBLE',0)} eligible player-edition candidates. Source freshness: {meta['source_freshness']}",className='muted'),
        html.P('Score = 100 minus RMS percentile distance, including a 50-point gap penalty for each missing feature. This is not a probability, quality rating or projection. A player can appear in several editions. Target identity is excluded across all editions.',className='muted'),
        html.Details([html.Summary('Edition coverage & candidate exclusions'),html.Ul(coverage),html.Ul([html.Li(f'{k}: {v}') for k,v in meta['counts'].items()])])])
    if not rows:return html.Div([status,notice('No eligible matches','Change position, feature coverage or editions.')])
    headers=['Rank','Player','Edition','Season','Position','GP','MIN','Similarity','Shared features','Total features','Coverage %','Distance (pp)','Player ID']
    data=[[cell(r['rank'],0),name(r),dcc.Link(r.get('competition_name') or f"Edition {r['competition_id']}",href=f"/competitions/{r['competition_id']}"),r.get('competition_season'),r.get('position_family'),cell(r['games_played'],0),cell(r['minutes']),cell(r['similarity_score'],2),cell(r['shared_features'],0),cell(r['total_features'],0),cell(r['coverage_pct'],1,'%'),cell(r['distance_pp'],2),str(r['player_id'])] for r in rows]
    return html.Div([status,interactive_table(headers,data,'similarity-ranked',visible_headers=set(headers[:9])),
        dcc.Store(id='similarity-data',data=result),html.Label(['Compare a match',dropdown('similarity-match',opts([(f"#{r['rank']} · {name(r)} · {r.get('competition_name') or r['competition_id']}",key(r)) for r in rows]),value=key(rows[0]),clearable=False)]),html.Div(id='similarity-detail')])


def detail(result, selected, theme):
    if not result or not selected: return notice('No match selected','Choose a candidate.')
    r=next((x for x in result['rows'] if key(x)==selected),None)
    if r is None:return notice('No match selected','Reload the similarity query.')
    d=[x for x in result['details'] if key(x)==selected]
    headers=['Metric','Target value','Candidate value','Target percentile','Candidate percentile','Gap (pp)','Shared']
    data=[[METRICS[x['metric']].label if x['metric'] in METRICS else x['metric'],cell(x['target_value'],2),cell(x['candidate_value'],2),cell(x['target_percentile']),cell(x['candidate_percentile']),cell(x['absolute_percentile_gap']), 'Yes' if x['shared'] else 'No'] for x in d]
    return html.Div([dcc.Graph(figure=comparison(d,result['meta']['target_name'],name(r),theme),config={'displaylogo':False}),interactive_table(headers,data,'similarity-features')])


def register_similarity_callbacks(app,service,entities):
    @app.callback(Output('similarity-editions','options'),Input('similarity-editions','id'))
    def editions(_):
        _,choices=entities.edition_choices();return opts([(l,v) for v,l in choices])
    @app.callback(Output('similarity-target','options'),Output('similarity-target','value'),Output('similarity-search-status','children'),Input('similarity-search-button','n_clicks'),State('similarity-search','value'),prevent_initial_call=True)
    def search(clicks,text):
        if not clicks:raise PreventUpdate
        if not isinstance(text,str) or not text.strip():return [],None,'Enter a name or ID.'
        try:
            page=entities.search(text.strip(),kind='players'); options=target_options(page.entries)
            return options,None,f'{page.total} indexed entries. Showing first {len(page.entries)} entries (deduplicated by edition/player); refine the search if needed.' if page.total else page.message
        except ValueError as exc:return [],None,str(exc)
    @app.callback(Output('similarity-results','children'),Input('similarity-load','n_clicks'),*[State('similarity-'+s,'value') for s in ('target','editions','mode','position','top','coverage')],prevent_initial_call=True)
    def run(clicks,*args):
        if not clicks:raise PreventUpdate
        try:return render(load(service,request(*args)))
        except (ValueError,QueryBusy) as exc:return notice('Similarity unavailable',str(exc))
        except Exception:
            LOG.exception('Similarity query failed');return notice('Similarity unavailable','Query failed; see local server log and retry.')
    @app.callback(Output('similarity-detail','children'),Input('similarity-match','value'),Input('theme-choice','value'),State('similarity-data','data'))
    def show(selected,theme,result):return detail(result,selected,theme)
