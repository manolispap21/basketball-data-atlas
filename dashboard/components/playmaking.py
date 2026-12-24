"""Opt-in playmaking tables and directional assist matrices."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.team_profile import value
from ..services.queries import QueryBusy
from ..services.playmaking import load, VIEWS, CONTEXTS, COUNTS, RATES, TYPES, EDGE, label, unassisted
from ..charts.playmaking import matrix, METRICS

LOG=logging.getLogger(__name__)


def key(part,comp,org,player,game):return dict(type='playmaking-'+part,competition=comp,organisation=org,player=player,game=game)


def panel(row):
    comp=row.ids[0];org=row.ids[1] if row.kind in ('teams','players') else 0;player=row.ids[2] if row.kind=='players' else 0;game=row.ids[1] if row.kind=='games' else 0
    def k(p):return key(p,comp,org,player,game)
    def dropdown(part,opts,default):return dcc.Dropdown(id=k(part),value=default,options=[dict(label=l,value=v) for v,l in opts.items()],clearable=False,className='catalog-select')
    if dag is None:return notice('Playmaking unavailable','Install requirements-dashboard.txt.')
    views={v:l for v,l in VIEWS.items() if (v!='events' or game) and (v!='network' or org or game)}
    return html.Details([html.Summary('Playmaking & assist networks'),html.P('Linked credits are an observed subset, not every pass. Assisted FG percentages require complete assist classification. Unlinked assists are not automatically unassisted shots. Unassisted makes are complements within the matched classification sample only. FG and FT-only links are separate.',className='muted'),html.Div([html.Label(['View',dropdown('view',views,'stats')]),html.Label(['Network context (network only)',dropdown('context',CONTEXTS,'FG')]),html.Button('Load / refresh playmaking',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),dcc.Loading(html.Div(id=k('content')),delay_show=180),dcc.Store(id=k('data')),html.Div([html.Label(['Network metric',dropdown('metric',METRICS,'assists')]),html.Div(id=k('chart'))],id=k('chart-wrap'),style={'display':'none'})],className='page-section grid-glossary lineup-explorer')


def cell(r,k):
    v=r.get(k);return num(v,value(v,decimals=2 if k=='assist_turnover_ratio' else 1 if k in RATES else 0,percent=k.endswith('_pct')))


def player_link(comp,org,pid,name=None):
    if not pid:return '—'
    return dcc.Link(name or f'ID {pid}',href=f'/players/{comp}/{org}/{pid}')


def title(k):return {'fg_assisted_pct':'Assisted FG %','fg2_assisted_pct':'Assisted 2P %','fg3_assisted_pct':'Assisted 3P %','assist_turnover_ratio':'AST/TOV','fouls_drawn_per40':'FD/40','assist_points_created':'Linked points created','assists':'AST','turnovers':'TOV'}.get(k,k.replace('_',' ').title())


def stats_table(rows,comp,prefix,view,game):
    fields=list(COUNTS+RATES if view=='stats' else ('turnovers','fouls')+TYPES)
    if not game:fields=['games']+fields
    if view=='stats':fields+= [k+s for k in RATES for s in ('_numerator','_denominator')]+['unassisted_fg_made','unassisted_fg2_made','unassisted_fg3_made']
    if not game:fields+= [k+'_covered_games' for k in (COUNTS if view=='stats' else ('turnovers','fouls'))]+([k+'_denominator_covered_games' for k in RATES] if view=='stats' else [])
    h=['Team','Player / team'];out=[]
    for r in rows:
        if view=='stats':r=dict(r,**{'unassisted_'+k+'_made':unassisted(r,k+'_assisted_pct') for k in ('fg','fg2','fg3')})
        org=r['organisation_id'];name=' '.join(str(r[k]) for k in ('first_name','last_name') if r.get(k))
        out.append([dcc.Link(str(r.get('team_code') or org),href=f'/teams/{comp}/{org}'),player_link(comp,org,r['player_id'],name or None) if r['kind']=='player' else 'TEAM TOTAL',*[cell(r,k) for k in fields]])
    visible=['games','assists','linked_assists','unlinked_assists','assist_points_created','fg_assisted_pct','assist_turnover_ratio','turnovers','fouls'] if view=='stats' else ['games','turnovers','fouls','to_bad_pass','to_ball_handling','to_shot_clock','to_unknown','foul_personal','foul_offensive','foul_unknown']
    return interactive_table(h+[title(k) for k in fields],out,prefix,visible_headers=h+[title(k) for k in visible])


def network_table(rows,comp,prefix,game):
    h=['Team','Passer','Receiver','Context'];fields=list(EDGE)+([] if game else ['games','reference_eligible_team_games']);out=[]
    for r in rows:
        org=r['organisation_id'];out.append([dcc.Link(str(r.get('team_code') or org),href=f'/teams/{comp}/{org}'),*[player_link(comp,org,r[role+'_id'],label(r,role)) for role in ('passer','receiver')],r['context'],*[cell(r,k) for k in fields]])
    return interactive_table(h+[title(k) for k in fields],out,prefix)


def event_table(rows,comp,prefix):
    ids={'player_id','assist_receiver_id','linked_passer_id'} # linked stealer can be an opponent; do not guess team
    fields=['event_index','period_number','clock_seconds','elapsed_seconds','player_id','action_code','description','points','fg_assist_status','assist_receiver_id','linked_passer_id','assist_context','assist_points_created','assist_target_events','assist_source_zone','assist_geometry_zone','turnover_type','foul_type','linked_stealer_id','score_a_before','score_b_before','reference_ok','own_lineup_known','clutch'];out=[]
    numeric={'event_index','period_number','clock_seconds','elapsed_seconds','points','assist_points_created','linked_stealer_id','score_a_before','score_b_before'}
    for r in rows:
        org=r['organisation_id'];out.append([dcc.Link(str(r.get('team_code') or org),href=f'/teams/{comp}/{org}'),*[player_link(comp,org,r.get(k)) if k in ids else cell(r,k) if k in numeric else r.get(k) for k in fields]])
    return interactive_table(['Team']+[title(k) for k in fields],out,prefix,visible_headers=['Team']+[title(k) for k in fields[:11]])


def register_playmaking_callbacks(app,queries):
    if dag is None:return
    def k(p):return key(p,MATCH,MATCH,MATCH,MATCH)
    @app.callback(Output(k('content'),'children'),Output(k('data'),'data'),Output(k('chart-wrap'),'style'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('view'),'value'),State(k('context'),'value'),prevent_initial_call=True)
    def display(clicks,identity,view,context):
        if not clicks:raise PreventUpdate
        comp,org,player,game=(identity[x] for x in ('competition','organisation','player','game'))
        try:
            data=load(queries,comp,org,player,game,view,context);rows=data['rows'];prefix=f'playmaking-{comp}-{org}-{player}-{game}-{view}'
            info=[html.H4(VIEWS[view]+(' · '+CONTEXTS[context] if view=='network' else '')),html.P(data['message'],className='muted')]
            if not rows:return html.Div(info+[notice('No verified rows','No available publication rows for the selected scope.')]),None,{'display':'none'}
            table=network_table(rows,comp,prefix,game) if view=='network' else event_table(rows,comp,prefix) if view=='events' else stats_table(rows,comp,prefix,view,game)
            if view=='network':info.append(html.P('Blank matrix cells mean no published link in this scope, not zero passes. Games with an edge are not all reference-eligible team games.',className='muted'))
            return html.Div(info+[table]),dict(identity=identity,rows=rows) if view=='network' else None,{} if view=='network' else {'display':'none'}
        except (ValueError,QueryBusy) as exc:return notice('Playmaking unavailable',str(exc)),None,{'display':'none'}
        except Exception:
            LOG.exception('Playmaking read failed');return notice('Playmaking unavailable','Inspect the local server log and reload.'),None,{'display':'none'}
    @app.callback(Output(k('chart'),'children'),Input(k('data'),'data'),Input(k('metric'),'value'),Input('theme-choice','value'),State(k('load'),'id'))
    def chart(data,metric,theme,identity):
        if not data or data.get('identity')!=identity or metric not in METRICS:return None
        groups={}
        for r in data['rows']:groups.setdefault(r['organisation_id'],[]).append(r)
        return html.Div([html.Div([html.H4('Team '+str(rows[0].get('team_code') or org)),dcc.Graph(figure=matrix(rows,metric,theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':f'bda-assist-network-{org}','scale':2}})]) for org,rows in sorted(groups.items())])
