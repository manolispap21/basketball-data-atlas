"""Player shot and role/production visuals from existing publications."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from ..services.player_visuals import DIMENSIONS, SHOT_METRICS, SCOPES, load, radar_rows
from ..services.queries import QueryBusy, QueryInputError
from ..services.team_profile import value
from ..charts.player_visuals import radar_chart, shot_chart
from .interactive_table import interactive_table, num
from .common import notice

LOG=logging.getLogger(__name__)


def panel(row):
    comp,org,pid=row.ids
    def key(n):return {'type':'player-visuals-'+n,'competition':comp,'organisation':org,'player':pid}
    def choice(n,label,options,default):
        return html.Label([label,dcc.Dropdown(id=key(n),options=[{'label':v,'value':k} for k,v in options.items()],value=default,clearable=False,className='catalog-select')])
    return html.Section([html.H2('Player visualizations'),html.P('Shooter profiles use this exact player/team/edition. Percentiles use the player across all teams in this edition, not team-specific percentiles. Role axes describe style, not overall quality.',className='muted'),
        html.Div([choice('dimension','Shot dimension',DIMENSIONS,'VALUE'),html.Button('Load / refresh player visualizations',id=key('load'),n_clicks=0,type='button',className='button')],className='comparison-controls'),
        dcc.Loading(html.Div([dcc.Store(id=key('data')),html.Div(id=key('status'),role='status')]),delay_show=180),
        html.Div([choice('shot-metric','Shot metric',SHOT_METRICS,'attempt_share_pct'),choice('scope','Percentile peer scope',SCOPES,'COMPETITION')],className='comparison-controls'),
        html.Div(id=key('shots')),html.Div(id=key('radars'))],className='page-section player-visuals')


def graph(f,name):
    return dcc.Graph(figure=f,config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-player-'+name,'scale':2}})


def n(v,d=0,p=False):return num(v,value(v,decimals=d,percent=p))


def render_shots(data,metric,theme):
    rows=data['shots']['rows'];dimension=data['dimension']
    body=[html.H3('Individual shot profiles'),html.P(data['shots']['message'],className='muted'),html.P('Verified shooter identity only. Field goals exclude free throws. Source systems remain separate; attempt share is within system and dimension. Geometric zones and distances are estimates. Represented GP counts games with attempts in that bucket, not total games played.',className='muted')]
    if not rows:return html.Div(body+[notice('No verified shooter rows','Missing data are not zero attempts.')])
    headers=('Source system','Bucket','State','Represented GP','FGM','FGA','PTS','Attempt share %','FG%','eFG%','Points / shot','Location %','Spatial coverage %','Mean distance (m, est.)')
    cells=[[r.get('statistic_system'),r.get('bucket'),r.get('state'),*[n(r.get(k)) for k in ('represented_games','fgm','fga','points')],*[n(r.get(k),1,True) for k in ('attempt_share_pct','fg_pct','efg_pct')],n(r.get('points_per_shot'),2),n(r.get('location_pct'),1,True),n(r.get('spatial_coverage_pct'),1,True),n(r.get('mean_shot_distance_m_est'),2)] for r in rows]
    return html.Div(body+[graph(shot_chart(rows,dimension,metric,theme),'shots'),interactive_table(headers,cells,'player-visuals-shots')])


def render_radars(data,scope,theme):
    rows=data['ranks']['rows']
    body=[html.H3('Competition percentile profiles'),html.P(data['ranks']['message'],className='muted'),html.P('Published scouting percentiles, not absolute player grades. Role: higher usage or shot rate does not mean better. Production: turnover percentage is ranked lower-is-better. Estimated rates are not tracking or actual on-court rates. Ineligible axes are absent, never zero; incomplete radars are markers only.',className='muted')]
    if not rows:return html.Div(body+[notice('No verified percentile rows','No fallback to a different peer scope.')])
    for kind in ('role','production'):
        axes=radar_rows(rows,scope,kind)
        body.extend([graph(radar_chart(rows,scope,kind,theme),kind),interactive_table(('Metric','Raw value','Percentile','Peers','Peer group','Direction','Status'),[[a['label'],n(a['value'],2),n(a['percentile'],1),n(a['peer_count']),a['peer_group'],a['direction'],a['status']] for a in axes],'player-visuals-'+kind)])
    return html.Div(body)


def register_player_visuals_callbacks(app,service):
    def key(n):return {'type':'player-visuals-'+n,'competition':MATCH,'organisation':MATCH,'player':MATCH}
    @app.callback(Output(key('data'),'data'),Output(key('status'),'children'),Input(key('load'),'n_clicks'),State(key('dimension'),'value'),State(key('load'),'id'),prevent_initial_call=True)
    def read(clicks,dimension,identity):
        if not clicks:raise PreventUpdate
        try:
            data=load(service,identity['competition'],identity['organisation'],identity['player'],dimension)
            return data,html.P(f"Loaded {DIMENSIONS[dimension]} · {data['wall_ms']} ms. Reload after publication updates.",className='muted')
        except (ValueError,QueryBusy) as exc:return None,notice('Player visualizations unavailable',str(exc))
        except Exception:
            LOG.exception('Player visualizations read failed');return None,notice('Player visualizations unavailable','Inspect local server log and retry.')
    def current(data,identity):return data and data.get('identity')==[identity[k] for k in ('competition','organisation','player')]
    @app.callback(Output(key('shots'),'children'),Input(key('data'),'data'),Input(key('dimension'),'value'),Input(key('shot-metric'),'value'),Input('theme-choice','value'),State(key('load'),'id'))
    def shots(data,dimension,metric,theme,identity):
        if not current(data,identity):return None
        if data['dimension']!=dimension:return notice('Shot dimension changed','Load / refresh player visualizations to read the selected dimension.')
        if metric not in SHOT_METRICS:return notice('Invalid metric','Select a shot metric.')
        return render_shots(data,metric,theme)
    @app.callback(Output(key('radars'),'children'),Input(key('data'),'data'),Input(key('scope'),'value'),Input('theme-choice','value'),State(key('load'),'id'))
    def radars(data,scope,theme,identity):
        if not current(data,identity):return None
        if scope not in SCOPES:return notice('Invalid peer scope','Select a valid scope.')
        try:return render_radars(data,scope,theme)
        except QueryInputError as exc:return notice('Percentiles unavailable',str(exc))
