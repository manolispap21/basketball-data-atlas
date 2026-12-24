"""Published game flow and shot charts with independent availability indicators."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, num
from .competition_overview import team_link
from ..services.team_profile import value
from ..services.game_flow import load, located, select_shots
from ..services.queries import QueryBusy, QueryInputError
from ..charts.game_flow import score_chart, shot_chart

LOG=logging.getLogger(__name__)

def panel(row):
    comp,game=row.ids
    def key(n):return {'type':'game-flow-'+n,'competition':comp,'game':game}
    return html.Section([html.H2('Game flow & shot charts'),html.P('Published reconstruction analytics. Separate from the processed PBP and box-score views; publication integrity does not guarantee current source freshness.',className='muted'),html.Button('Load / refresh game flow & shots',id=key('load'),n_clicks=0,type='button',className='button'),dcc.Loading(html.Div([dcc.Store(id=key('data')),html.Div(id=key('status'),role='status')]),delay_show=180),html.Div(id=key('flow')),shot_controls(key),html.Div(id=key('shots'))],className='page-section')

def graph(fig,name):return dcc.Graph(figure=fig,config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-game-'+name,'scale':2}})
def n(v,d=0):return num(v,value(v,decimals=d))
def clock(t):return '—' if t is None else f'{int(t)//60}:{int(t)%60:02d}'
def timecell(t):return num(t,clock(t))
def labels(sections):return [str(r.get('team_code') or 'Team '+r['team_side']) for r in sorted(sections['summary']['rows'],key=lambda x:x['team_side'])]

def render_flow(data,theme):
    s=data['sections']; events=s['events']['rows']; summary=s['summary']['rows'];runs=s['runs']['rows'];comp,game=data['identity']
    body=[html.H3('Score progression & scoring runs'),*[html.P(k.title()+': '+s[k]['message'],className='muted') for k in ('events','summary','runs')]]
    if not events:return html.Div(body+[notice('No verified score chain','No fallback to processed running scores.')])
    ls=labels(s)
    body.extend([graph(score_chart(events,data['total_seconds'],ls,theme),'score'),graph(score_chart(events,data['total_seconds'],ls,theme,True),'margin'),html.P('Lead changes ignore intervening ties; ties after opening exclude the opening 0–0. Runs are maximal unanswered scoring sequences and may cross periods.',className='muted')])
    headers=('Team','Largest lead','Largest deficit','Final margin','Lead changes','Ties after opening','Leading time','Trailing time','Tied time','Largest run','Largest run allowed')
    cells=[[team_link(comp,r['organisation_id'],r.get('team_code') or r['team_side']),*[n(r[k]) for k in ('largest_lead','largest_deficit','final_margin','lead_changes','ties_after_opening')],*[timecell(r[k]) for k in ('leading_seconds','trailing_seconds','tied_seconds')],n(r['largest_unanswered_run']),n(r['largest_unanswered_run_allowed'])] for r in summary]
    body.append(interactive_table(headers,cells,f'game-flow-summary-{comp}-{game}'))
    body.append(html.H4('Unanswered scoring runs'))
    if runs:
        headers=('Team','Points','Scoring events','Start period','End period','Start elapsed','End elapsed','First event #','Last event #','Before (A–B)','After (A–B)')
        cells=[[team_link(comp,r['organisation_id'],r.get('team_code') or r['team_side']),n(r['points']),n(r['scoring_events']),n(r['start_period']),n(r['end_period']),timecell(r['start_elapsed']),timecell(r['end_elapsed']),n(r['first_event_index']),n(r['last_event_index']),f"{r['score_a_before']}–{r['score_b_before']}",f"{r['score_a_after']}–{r['score_b_after']}"] for r in runs]
        body.append(interactive_table(headers,cells,f'game-flow-runs-{comp}-{game}'))
    else:body.append(html.P('No scoring runs in the verified chain.'))
    return html.Div(body)

def shot_options(data,entities):
    rows=data['sections']['shots']['rows'] if data else []
    teams={str(int(r['organisation_id'])):r.get('team_code') or str(r['organisation_id']) for r in rows}
    players={}
    for r in rows:
        if r.get('player_identity_verified') is not True or r.get('player_id') is None:continue
        pid=str(int(r['player_id']))
        if pid not in players:
            entry=entities.detail('players',(data['identity'][0],int(r['organisation_id']),int(pid)))[1]
            players[pid]=entry.title if entry else 'Player ID '+pid
    choices=[ [('All teams','all'),*[(v,k) for k,v in teams.items()]],
              [('All periods','all'),*[(f'Q{int(p)}' if p<=4 else f'OT{int(p)-4}',str(int(p))) for p in sorted({r['period_number'] for r in rows})]],
              [('All shots','all'),('Made','1'),('Missed','0')],
              [('All shooters','all'),*[(v,k) for k,v in sorted(players.items())]] ]
    return [[{'label':a,'value':b} for a,b in options] for options in choices]

FILTERS=('team','period','outcome','player')

def shot_controls(key):
    return html.Div([html.Label([label,dcc.Dropdown(id=key(n),options=options,value='all',clearable=False,className='catalog-select')]) for n,label,options in zip(FILTERS,('Team','Period','Outcome','Verified shooter'),shot_options(None,None))],className='comparison-controls')

def render_shots(data,theme,team,period,outcome,player,entities):
    s=data['sections']; comp,game=data['identity']; rows=select_shots(s['shots']['rows'],team,period,outcome,player)
    eligible=data['frame_eligible']; plotted=sum(located(r,eligible) for r in rows)
    body=[html.H3('Shot chart & attempt log'),html.P(s['shots']['message'],className='muted'),html.P(s['calibration']['message'],className='muted'),html.P(f"Calibration: {data['frame_reason']} · {plotted} / {len(rows)} selected field-goal attempts plotted. Free throws excluded. Empirical coordinates are estimates, not official tracking. Unlocated or inconsistent attempts remain in the table; original shot value is never recoded.",className='muted')]
    if not rows:return html.Div(body+[notice('No matching published attempts','No shot facts for this selection; absence is not zero attempts.')])
    if not eligible:body.append(notice('Spatial frame unavailable','No court locations can be verified for this game. The attempt log remains available.'))
    else:body.append(graph(shot_chart(rows,eligible,theme,team_order=sorted({r['organisation_id'] for r in s['shots']['rows']})),'shots'))
    cache={}
    def shooter(r):
        pid=r.get('player_id');org=r['organisation_id']
        if r.get('player_identity_verified') is not True or pid is None:return 'Unknown / unverified'
        k=(comp,int(org),int(pid))
        if k not in cache:cache[k]=entities.detail('players',k)[1]
        entry=cache[k]
        return dcc.Link(entry.title,href=entry.path) if entry else f'ID {pid}'
    headers=('Event #','Period','Clock remaining','Team','Shooter','Shot value','Result','PTS','Source zone','Shot style','System','Geometry status','Plotted','Native X','Native Y','X (m est.)','Y (m est.)','Distance (m est.)')
    cells=[[n(r['event_index']),n(r['period_number']),timecell(r['clock_seconds']),team_link(comp,r['organisation_id'],r.get('team_code') or str(r['organisation_id'])),shooter(r),n(r['shot_value']),'Made' if r['made'] else 'Missed',n(r['points']),r.get('source_zone'),r.get('shot_style'),r.get('statistic_system'),r.get('geometry_status'),'Yes' if located(r,eligible) else 'No',*[n(r.get(k),2) for k in ('shot_x','shot_y','court_x_m_est','court_y_m_est','shot_distance_m_est')]] for r in rows]
    body.append(interactive_table(headers,cells,f'game-shot-log-{comp}-{game}'))
    return html.Div(body)

def register_game_flow_callbacks(app,service,entities):
    def key(n):return {'type':'game-flow-'+n,'competition':MATCH,'game':MATCH}
    @app.callback(Output(key('data'),'data'),Output(key('status'),'children'),*[Output(key(n),'options') for n in FILTERS],*[Output(key(n),'value') for n in FILTERS],Input(key('load'),'n_clicks'),State(key('load'),'id'),prevent_initial_call=True)
    def read(clicks,identity):
        if not clicks:raise PreventUpdate
        try:
            data=load(service,identity['competition'],identity['game'])
            return data,html.P(f"Loaded in {data['wall_ms']} ms · Reload after publication updates.",className='muted'),*shot_options(data,entities),*(['all']*4)
        except (ValueError,QueryBusy) as exc:return None,notice('Game analytics unavailable',str(exc)),*shot_options(None,None),*(['all']*4)
        except Exception:
            LOG.exception('Game flow read failed');return None,notice('Game analytics unavailable','Inspect local server log; retry.'),*shot_options(None,None),*(['all']*4)
    def current(data,identity):return data and data.get('identity')==[identity['competition'],identity['game']]
    @app.callback(Output(key('flow'),'children'),Input(key('data'),'data'),Input('theme-choice','value'),State(key('load'),'id'))
    def flow(data,theme,identity):return render_flow(data,theme) if current(data,identity) else None
    @app.callback(Output(key('shots'),'children'),Input(key('data'),'data'),Input('theme-choice','value'),Input(key('team'),'value'),Input(key('period'),'value'),Input(key('outcome'),'value'),Input(key('player'),'value'),State(key('load'),'id'))
    def shots(data,theme,team,period,outcome,player,identity):return render_shots(data,theme,team,period,outcome,player,entities) if current(data,identity) else None
