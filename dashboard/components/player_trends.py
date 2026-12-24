"""Advanced player rates, sample-aware splits and interactive game log."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from ..player_display import PLAYER_VIEWS, PLAYER_NOTES
from ..services.player_trends import load, splits, number
from ..services.queries import QueryBusy
from ..services.team_profile import value, game_outcome
from ..services.player_profile import minutes_seconds
from ..charts.player_trends import trend_chart
from .interactive_table import interactive_table, num
from .competition_overview import team_link, game_link, table
from .common import notice

LOG=logging.getLogger(__name__)


def options(view):
    return [{'label':r.label,'value':r.field} for r in PLAYER_VIEWS[view][2]]


def panel(row):
    comp,org,pid=row.ids
    def key(n): return {'type':'player-trends-'+n,'competition':comp,'organisation':org,'player':pid}
    view=next(iter(PLAYER_VIEWS))
    return html.Section([html.H2('Advanced player statistics & trends'),html.P('Select a published rate family and load. Player per-100 exposures are minute-scaled estimates, not actual on-court possessions.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id=key('view'),value=view,clearable=False,options=[{'label':v[0],'value':k} for k,v in PLAYER_VIEWS.items()],className='catalog-select')]),html.Button('Load / refresh advanced stats',id=key('load'),n_clicks=0,type='button',className='button')],className='comparison-controls'),
        dcc.Loading(html.Div([dcc.Store(id=key('data')),html.Div(id=key('status'),role='status')]),delay_show=180),
        html.Div(id=key('content')),html.Div([html.Label(['Trend metric',dcc.Dropdown(id=key('metric'),value=PLAYER_VIEWS[view][3],options=options(view),clearable=False,className='catalog-select')]),html.Label(['Rolling window',dcc.Dropdown(id=key('window'),value=3,clearable=False,options=[{'label':f'{n} played games','value':n} for n in (3,5,10)],className='catalog-select')])],className='comparison-controls'),html.Div(id=key('chart'))],className='page-section player-trends')


def fmt(r,v): return value(v,decimals=1,percent=r.formatter=='bdaPercent',signed=r.formatter=='bdaSignedDecimal')


def render(comp,view,data):
    rates=PLAYER_VIEWS[view][2]; s=data.get('summary'); rows=data['rows']
    out=[html.P(PLAYER_NOTES[view],className='muted')]
    if s is not None:
        out.extend([html.H3('Published advanced rates'),html.P(f"Played GP: {value(s.get('games_played'))} · Listed GP: {value(s.get('listed_games'))} · Team player-box coverage: {value(s.get('team_player_box_coverage_pct'),decimals=1,percent=True)}. Coverage is team-wide.",className='muted'),table(('Metric','Value','Matched GP','Exposure','Definition'),[[r.label,fmt(r,s.get(r.field)),value(s.get(r.field+'_games')),value(s.get(r.field+'_denominator'),decimals=2),r.formula+' · '+r.denominator] for r in rates])])
    if not rows: return html.Div(out+[notice('No verified games','Check publication coverage. Missing data are not zeros.')])
    groups={r.field:splits(rows,r.field) for r in rates}
    out.extend([html.H3('Wins vs losses'),html.P('Played games only; All includes unknown team outcomes. Pooled matched numerator/denominator pairs. Exposure is metric-specific; GP counts matched pairs, including valid zero exposures.',className='muted'),table(('Metric','All','GP / exposure','Wins','GP / exposure','Losses','GP / exposure'),[[r.label,*[v for group in ('All','Wins','Losses') for v in (fmt(r,groups[r.field][group]['value']),f"{groups[r.field][group]['games']} / {value(groups[r.field][group]['exposure'],decimals=2)}")]] for r in rates])])
    headers=('Date','Opponent','Game','W/L','Participation','MIN','Time reference',*[x for r in rates for x in (r.label,r.label+' exposure')])
    game_rows=[]
    for row in rows:
        p=row.get('participation')=='PLAYED'
        sec=row.get('seconds_played'); mins=sec/60 if p and number(sec) and minutes_seconds(sec)!='—' else None
        cells=[value(row.get('game_date_time')),team_link(comp,row.get('opp_organisation_id'),row.get('opp_team_code') or 'Unknown opponent'),game_link(comp,row['game_id']),game_outcome(row),value(row.get('participation')),num(mins,minutes_seconds(sec) if p else '—'),value(row.get('minutes_reference_ok'))]
        for r in rates:
            v=row.get(r.field) if p else None; d=row.get(r.field+'_denominator') if p else None
            cells.extend((num(v,fmt(r,v)),num(d,value(d,decimals=2))))
        game_rows.append(cells)
    out.extend([html.Details([html.Summary('Advanced game log'),interactive_table(headers,game_rows,'player-advanced-games')]),html.H3('Performance trend'),html.P('Rolling window uses consecutive played games, not listed DNPs; missing rate inputs remain gaps. Hover shows eligible sample and exposure.',className='muted')])
    return html.Div(out)


def register_player_trends_callbacks(app,service):
    def key(n): return {'type':'player-trends-'+n,'competition':MATCH,'organisation':MATCH,'player':MATCH}
    @app.callback(Output(key('data'),'data'),Output(key('status'),'children'),Output(key('metric'),'options'),Output(key('metric'),'value'),Input(key('load'),'n_clicks'),Input(key('view'),'value'),State(key('load'),'id'),prevent_initial_call=True)
    def read(clicks,view,identity):
        if not clicks: raise PreventUpdate
        opts=options(view) if view in PLAYER_VIEWS else []; default=PLAYER_VIEWS[view][3] if opts else None
        try:
            d=load(service,identity['competition'],identity['organisation'],identity['player'],view)
            return d,html.P(d['message'],className='muted'),opts,default
        except (ValueError,QueryBusy) as exc: return None,notice('Advanced statistics unavailable',str(exc)),opts,default
        except Exception:
            LOG.exception('Advanced player read failed');return None,notice('Advanced statistics unavailable','Inspect the local server log and retry.'),opts,default
    def current(data,view,identity): return data and data.get('view')==view and data.get('identity')==[identity[k] for k in ('competition','organisation','player')]
    @app.callback(Output(key('content'),'children'),Input(key('data'),'data'),Input(key('view'),'value'),State(key('load'),'id'))
    def show(data,view,identity):
        if not current(data,view,identity): return None
        if not data['receipt']: return notice('No verified publication','Inspect coverage above.')
        return render(identity['competition'],view,data)
    @app.callback(Output(key('chart'),'children'),Input(key('data'),'data'),Input(key('view'),'value'),Input(key('metric'),'value'),Input(key('window'),'value'),Input('theme-choice','value'),State(key('load'),'id'))
    def chart(data,view,metric,window,theme,identity):
        if not current(data,view,identity) or not data['receipt']: return None
        rate=next((r for r in PLAYER_VIEWS[view][2] if r.field==metric),None)
        if rate is None or window not in (3,5,10): return None
        return dcc.Graph(figure=trend_chart(data['rows'],rate,window,theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-player-trend','scale':2}})
