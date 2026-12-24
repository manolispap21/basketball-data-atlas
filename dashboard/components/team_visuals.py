"""Explicit read action, local chart controls, no new materialization."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from ..services.team_visuals import (POSITION_VIEWS, TACTICAL_VIEWS, TACTICS, POSITION_METRICS, SHOT_METRICS, load_visuals)
from ..services.team_opponents import DIMENSIONS, VIEWS
from ..services.queries import QueryInputError, QueryBusy
from ..charts.team_visuals import position_chart, tactical_chart, shot_chart
from .common import notice

LOG = logging.getLogger(__name__)


def panel(row):
    comp,org=row.ids
    def key(n): return {'type':'team-visuals-'+n,'competition':comp,'organisation':org}
    def choice(n,label,options,default):
        return html.Label([label,dcc.Dropdown(id=key(n),options=[{'label':v,'value':k} for k,v in options.items()],value=default,clearable=False,className='catalog-select')])
    return html.Section([
        html.H2('Team comparisons'),
        html.P('Read team opponent and tactical profiles in one verified session. Shot dimension changes require a reload; other chart controls reuse the loaded rows. These charts are independent of other table filters.',className='muted'),
        html.Div([choice('dimension','Shot dimension',DIMENSIONS,'VALUE'),html.Button('Load / refresh team comparisons',id=key('load'),n_clicks=0,type='button',className='button')],className='competition-controls'),
        dcc.Loading(html.Div([dcc.Store(id=key('data')),html.Div(id=key('status'),role='status')]),delay_show=180),
        html.Div([choice('level','Position level',{k:VIEWS[k] for k in POSITION_VIEWS},POSITION_VIEWS[0]),choice('position-metric','Position metric',POSITION_METRICS,'points_per_covered_game'),choice('tactic','Tactical criterion',TACTICS,'declared_center'),choice('shot-metric','Shot metric',SHOT_METRICS,'attempt_share_pct')],className='team-visual-controls'),
        html.Div(id=key('charts'))],className='page-section team-visuals')


def render(data, level, metric, tactic, shot_metric, theme):
    ds=data['datasets']; dimension=data['dimension']
    def graph(f, name):
        return dcc.Graph(figure=f,config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-team-'+name,'scale':2}},style={'minWidth':0})
    def rows(k): return ds[k]['rows']
    return html.Div([
        html.H3('Opponent production by position'),html.P('Declared positions only, not defensive matchups. Covered GP and represented GP may differ. Unknown remains separate.',className='muted'),
        graph(position_chart(rows(level),metric,theme),'position'),
        html.H3('Tactical comparisons'),html.P('Event plus/minus and supported possession ratings describe distinct samples. States from different criteria overlap; do not sum them. Small samples and unknown states limit interpretation.',className='muted'),
        graph(tactical_chart(rows(TACTICAL_VIEWS[0]),tactic,'event',theme),'tactical-events'),
        graph(tactical_chart(rows(TACTICAL_VIEWS[1]),tactic,'supported_full_event_checked',theme),'tactical-possessions'),
        html.H3('Shooting profiles'),html.P('Shot attempts exclude free throws. Source systems remain separate; attempt share is relative to that direction and system. Missing buckets are not inferred as zero. The available game samples may differ.',className='muted'),
        graph(shot_chart(rows('shots_OFF_'+dimension),rows('shots_DEF_'+dimension),dimension,shot_metric,theme),'shots')],className='comparison-charts')


def register_team_visuals_callbacks(app,queries):
    def key(n): return {'type':'team-visuals-'+n,'competition':MATCH,'organisation':MATCH}
    @app.callback(Output(key('data'),'data'),Output(key('status'),'children'),Input(key('load'),'n_clicks'),State(key('dimension'),'value'),State(key('load'),'id'),prevent_initial_call=True)
    def load(clicks,dimension,identity):
        if not clicks: raise PreventUpdate
        try:
            data=load_visuals(queries,identity['competition'],identity['organisation'],dimension)
            status=html.Div([html.P(f"Loaded {DIMENSIONS[dimension]} · {data['wall_ms']} ms. Reload after dataset updates.")]+[html.P(f"{VIEWS[k]}: {len(v['rows'])} rows. {v['message']}",className='muted') for k,v in data['datasets'].items()])
            return data,status
        except (QueryInputError,QueryBusy) as exc: return None,notice('Team comparisons unavailable',str(exc))
        except Exception:
            LOG.exception('Team comparison read failed');return None,notice('Team comparisons unavailable','Inspect the local server log and retry.')
    @app.callback(Output(key('charts'),'children'),Input(key('data'),'data'),Input(key('level'),'value'),Input(key('position-metric'),'value'),Input(key('tactic'),'value'),Input(key('shot-metric'),'value'),Input(key('dimension'),'value'),Input('theme-choice','value'),State(key('load'),'id'))
    def show(data,level,metric,tactic,shot_metric,dimension,theme,identity):
        if not data or (data.get('competition'),data.get('organisation'))!=(identity['competition'],identity['organisation']): return None
        if data.get('dimension')!=dimension: return notice('Shot dimension changed','Load / refresh team comparisons to read the selected dimension.')
        if level not in POSITION_VIEWS or metric not in POSITION_METRICS or tactic not in TACTICS or shot_metric not in SHOT_METRICS: return notice('Invalid chart selection','Choose an available metric.')
        try: return render(data,level,metric,tactic,shot_metric,theme)
        except Exception:
            LOG.exception('Team comparison render failed');return notice('Chart unavailable','Inspect the local server log and reload.')
