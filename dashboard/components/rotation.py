"""Lazy rotation explorer with a verified per-game player timeline."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.rotation import load, lineup_ids
from ..services.queries import QueryBusy
from ..services.team_profile import value
from ..charts.rotation import timeline, label

LOG=logging.getLogger(__name__)


def key(part,comp,org,player,game):
    return dict(type='rotation-'+part,competition=comp,organisation=org,player=player,game=game)


def panel(row):
    comp=row.ids[0];game=row.ids[1] if row.kind=='games' else 0
    org=0 if game else row.ids[1];player=row.ids[2] if row.kind=='players' else 0
    def k(part):return key(part,comp,org,player,game)
    views={'game':'Game rotation'} if game else {'totals':'Competition totals','games':'Game log',**({} if player else {'opening':'Opening & closing lineups'})}
    if dag is None:return notice('Rotation unavailable','Install requirements-dashboard.txt.')
    return html.Details([html.Summary('Rotations · starters & closers'),
        html.P('Observed player spells use known lineups only. Grey intervals indicate unknown lineup time; blank intervals outside those gaps are not observed ON time. Opening/closing refer to the first positive-duration stint of Q1 and the last positive-duration stint of the final period, not reported starters.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id=k('view'),value=next(iter(views)),options=[dict(label=l,value=v) for v,l in views.items()],clearable=False,className='catalog-select')]),html.Button('Load / refresh rotations',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),
        dcc.Loading(html.Div(id=k('content')),delay_show=180),dcc.Store(id=k('chart-data')),html.Div(id=k('chart'))],className='page-section grid-glossary lineup-explorer')


def cell(r,k,d=0,signed=False,percent=False):
    v=r.get(k);return num(v,value(v,decimals=d,signed=signed,percent=percent))


def state(v):return 'Yes' if v==1 else 'No' if v==0 else 'Unknown'


def render_summary(rows,comp,mode,table_id):
    totals=mode=='totals'
    fields=[('GP','games',0),('MIN/GP','minutes_per_game',1),('Starts','starter',0),('Known start GP','starter_known_games',0),('Start %','starter_pct',1),('Closes','closer',0),('Known close GP','closer_known_games',0),('Close %','closer_pct',1),('Known time %','known_time_pct',1)] if totals else []
    fields += [('MIN','minutes',1),('+/-','plus_minus',0),('PTS for','points_for',0),('PTS against','points_against',0),('Period spells','period_spells',0),('Observed entries','observed_entries',0),('Observed exits','observed_exits',0),('Unknown boundaries','unknown_boundaries',0),('Known team seconds','known_team_seconds',0),('Game seconds','game_seconds',0)]
    ident=['Player']+([] if totals else ['Game','W/L','Starter','Closer','Reported starter'])
    data=[]
    for r in rows:
        prefix=[dcc.Link(label(r),href=f"/players/{comp}/{r['organisation_id']}/{r['player_id']}")]
        if not totals:prefix += [dcc.Link(str(r['game_id']),href=f"/games/{comp}/{r['game_id']}"),'W' if r.get('win')==1 else 'L' if r.get('win')==0 else '—',*[state(r.get(k)) for k in ('starter','closer','reported_starter')]]
        data.append(prefix+[cell(r,k,d,signed=k=='plus_minus',percent=k.endswith('_pct')) for _,k,d in fields])
    return interactive_table(ident+[h for h,_,_ in fields],data,table_id,visible_headers=ident+['GP','MIN','MIN/GP','+/-','Starts','Known start GP','Start %','Closes','Known close GP','Close %','Period spells','Known time %'])


def render_opening(rows,comp,names,table_id,totals):
    data=[]
    for r in rows:
        ids=lineup_ids(r)
        players=' · '.join(names.get((r['organisation_id'],p),f'ID {p}') for p in ids) if ids else 'Unknown lineup'
        data.append([r.get('team_code') or str(r['organisation_id']),r['phase'].title(),players,state(r['lineup_known'])]+([cell(r,'games')] if totals else []))
    return interactive_table(['Team','Phase','Players','Known']+(['GP'] if totals else []),data,table_id)


def clock_label(seconds):
    return f'{int(seconds)//60}:{int(seconds)%60:02d}'


def render_spells(rows,comp,names,table_id):
    data=[]
    for r in rows:
        org,pid=r['organisation_id'],r['player_id']
        data.append([dcc.Link(names.get((org,pid),f'ID {pid}'),href=f'/players/{comp}/{org}/{pid}'),r.get('team_code') or str(org),cell(r,'period_number'),num(r['start_elapsed'],clock_label(r['start_elapsed'])),num(r['end_elapsed'],clock_label(r['end_elapsed'])),num(r['seconds'],clock_label(r['seconds'])),cell(r,'plus_minus',signed=True),cell(r,'points_for'),cell(r,'points_against'),r['start_reason'],r['end_reason']])
    return interactive_table(['Player','Team','Period','Start elapsed','End elapsed','Duration','+/-','PTS for','PTS against','Start reason','End reason'],data,table_id)


def register_rotation_callbacks(app,queries,entities):
    if dag is None:return
    def k(part):return key(part,MATCH,MATCH,MATCH,MATCH)
    @app.callback(Output(k('content'),'children'),Output(k('chart-data'),'data'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('view'),'value'),prevent_initial_call=True)
    def display(clicks,identity,view):
        if not clicks:raise PreventUpdate
        comp,org,player,game=(identity[n] for n in ('competition','organisation','player','game'))
        try:
            data=load(queries,comp,org,player,game,view);sections=data['sections'];out=[];chart=None
            prefix=f'rotation-{comp}-{org}-{player}-{game}-{view}'
            names={}
            if view=='game':
                names={(r['organisation_id'],r['player_id']):label(r) for r in sections['games']['rows']}
            elif view=='opening':
                _,members,_=entities.team_members(comp,org,'players',complete=True)
                names={(org,r.ids[-1]):r.title for r in members}
            for name,section in sections.items():
                rows=section['rows'];out.append(html.P(f'{name.replace("_"," ").title()} · {section["message"]}',className='muted'))
                if not rows:out.append(notice('No verified rotation rows','Missing or empty publication.'));continue
                if name in ('totals','games'):out.append(render_summary(rows,comp,name,prefix+'-'+name))
                elif name.startswith('opening'):out.append(render_opening(rows,comp,names,prefix+'-'+name,name=='opening'))
                else:out.append(render_spells(rows,comp,names,prefix+'-'+name))
            if view=='game' and data['duration']:
                chart=dict(identity=identity,rows=sections['games']['rows'],spells=sections['spells']['rows'],duration=data['duration'])
            return html.Div(out),chart
        except (ValueError,QueryBusy) as exc:return notice('Rotation unavailable',str(exc)),None
        except Exception:
            LOG.exception('Rotation load failed');return notice('Rotation unavailable','Inspect the local server log and reload.'),None
    @app.callback(Output(k('chart'),'children'),Input(k('chart-data'),'data'),Input('theme-choice','value'),State(k('load'),'id'))
    def chart(data,theme,identity):
        if not data or data.get('identity')!=identity:return None
        return dcc.Graph(figure=timeline(data['rows'],data['spells'],data['duration'],theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-rotation','scale':2}})
