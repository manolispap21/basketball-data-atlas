"""Competition charts and indexed coverage, with an explicit bounded load action."""
from collections import Counter
import logging
from dash import MATCH, Input, Output, State, dcc, html
from ..services.competition_visuals import METHODS, FACTORS, load_comparison
from ..services.grid_queries import TEAM_RATING_SOURCES
from ..services.queries import QueryBusy, QueryInputError
from ..charts.competition import rating_scatter, factor_bars, method_bars
from .interactive_table import interactive_table, num
from .common import notice

LOG=logging.getLogger(__name__)


def coverage_panel(service,comp):
    status,rows=service.competition_coverage(comp)
    if status.created_utc is None:
        return notice('Catalog coverage unavailable',status.message)
    summary=Counter(r[2] for r in rows)
    desc=' · '.join(f'{k}: {v}' for k,v in sorted(summary.items())) or 'No indexed table entries'
    return html.Details([html.Summary('Analytics coverage (catalog) · '+str(len(rows))+' indexed tables'),
        html.P(desc,className='muted'),html.P(f'Snapshot: {status.created_utc} · Source freshness: {status.freshness} · Live publication verification: NOT_PERFORMED. Counts are table entries, not games; previous-only row counts refer to previous publications.',className='muted'),
        interactive_table(('Job','Table','Availability','Indexed rows','Diagnostic'),[[j,t,a,num(n,'—' if n is None else f'{n:,}'),'Yes' if d else 'No'] for j,t,a,n,d in rows],'competition-coverage') if rows else notice('No indexed coverage','No table metadata for this competition.')],className='competition-coverage')


def panel(comp,service):
    def key(n): return {'type':'competition-visuals-'+n,'competition':comp}
    return html.Section([html.H2('Competition comparisons'),
        html.P('Load published team metrics in one verified read session. These charts use all eligible teams (up to 200), independent of the interactive table filters. Different possession methods may cover different games; they are not paired comparisons.',className='muted'),
        html.Button('Load / refresh comparisons',id=key('load'),n_clicks=0,className='button'),
        dcc.Loading(html.Div([dcc.Store(id=key('data')),html.Div(id=key('status'),role='status')]),delay_show=180),
        html.Div([html.Label(['Possession method',dcc.Dropdown(id=key('method'),options=[{'label':TEAM_RATING_SOURCES[k][2],'value':k} for k in METHODS],value=METHODS[0],clearable=False,className='catalog-select')]),
                  html.Label(['Four Factor',dcc.Dropdown(id=key('factor'),options=[{'label':v[0],'value':k} for k,v in FACTORS.items()],value='efg',clearable=False,className='catalog-select')]),
                  html.Label(['Team for method comparison',dcc.Dropdown(id=key('team'),options=[],value=None,placeholder='Choose a team',className='catalog-select')])],className='comparison-controls'),
        html.Div(id=key('charts')), coverage_panel(service,comp)],className='page-section competition-comparisons')


def register_visual_callbacks(app,queries):
    def key(n): return {'type':'competition-visuals-'+n,'competition':MATCH}
    @app.callback(Output(key('data'),'data'),Output(key('status'),'children'),Output(key('team'),'options'),Output(key('team'),'value'),Input(key('load'),'n_clicks'),State(key('load'),'id'),prevent_initial_call=True)
    def load(clicks,identity):
        if not clicks: return None,None,[],None
        try:
            data=load_comparison(queries,identity['competition']); datasets=data['datasets']; teams={}
            for k in METHODS:
                for r in datasets[k]['rows']:
                    org=r.get('organisation_id')
                    if type(org) is int and org>0: teams.setdefault(org,r.get('team_name') or f'Team {org}')
            options=[{'label':f'{name} · {org}','value':org} for org,name in sorted(teams.items(),key=lambda x:(str(x[1]).casefold(),x[0]))]
            status=html.Div([html.P(f"Loaded competition {data['competition']} · {data['wall_ms']} ms. Reload after updates.")]+[html.P(f"{TEAM_RATING_SOURCES[k][2] if k in METHODS else 'Four Factors'}: {len(v['rows'])} teams. {v['message']}",className='muted') for k,v in datasets.items()])
            return data,status,options,options[0]['value'] if options else None
        except (QueryInputError,QueryBusy) as exc:
            return None,notice('Comparison unavailable',str(exc)),[],None
        except Exception:
            LOG.exception('Competition comparison failed');return None,notice('Comparison unavailable','Inspect the local server log and retry.'),[],None

    @app.callback(Output(key('charts'),'children'),Input(key('data'),'data'),Input(key('method'),'value'),Input(key('factor'),'value'),Input(key('team'),'value'),Input('theme-choice','value'))
    def charts(data,method,factor,team,theme):
        if not data or method not in METHODS or factor not in FACTORS: return None
        try:
            datasets=data['datasets']
            def graph(fig,label): return dcc.Graph(figure=fig,config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':label,'scale':2}},style={'minWidth':0})
            return html.Div([graph(rating_scatter(datasets[method]['rows'],method,theme),'bda-ratings'),
                html.P('Four Factors use box-score values; TOV% uses estimated possessions. Metric denominators may differ. Opponent bars are not league averages.',className='muted'),
                graph(factor_bars(datasets['factors']['rows'],factor,theme),'bda-four-factors'),
                graph(method_bars(datasets,team,theme),'bda-methods') if type(team) is int else notice('Choose a team','Select a team to compare possession methods.')],className='comparison-charts')
        except Exception:
            LOG.exception('Competition chart rendering failed');return notice('Chart unavailable','Inspect the local server log and reload comparisons.')
