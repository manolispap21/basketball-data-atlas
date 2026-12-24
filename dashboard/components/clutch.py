"""Opt-in clutch explorer, with separate scoring and possession samples."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.team_profile import value
from ..services.queries import QueryBusy
from ..services.clutch import load, views, VIEWS, ids
from ..charts.clutch import comparison

LOG=logging.getLogger(__name__)


def key(part,comp,org,player,game):return dict(type='clutch-'+part,competition=comp,organisation=org,player=player,game=game)


def panel(row):
    comp=row.ids[0];org=row.ids[1] if row.kind in ('teams','players') else 0;player=row.ids[2] if row.kind=='players' else 0;game=row.ids[1] if row.kind=='games' else 0
    def k(p):return key(p,comp,org,player,game)
    opts=views(org,player,game)
    if dag is None:return notice('Clutch unavailable','Install requirements-dashboard.txt.')
    return html.Details([html.Summary('Clutch analytics'),html.P('Last 5 minutes of Q4 and all overtime periods, score difference ≤ 5. Event scoring uses the pre-event score; possession ratings use supported non-empty possessions starting in the window, with the score before the first linked event. The two samples are not interchangeable. Five-player rows omit unknown/mixed lineups; do not sum overlapping player rows. No published row does not imply zero clutch minutes.',className='muted'),html.Div([html.Label(['View',dcc.Dropdown(id=k('view'),value=opts[0],options=[dict(label=VIEWS[v],value=v) for v in opts],clearable=False,className='catalog-select')]),html.Button('Load / refresh clutch',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),dcc.Loading(html.Div(id=k('content')),delay_show=180),dcc.Store(id=k('chart-data')),html.Div(id=k('chart'))],className='page-section grid-glossary lineup-explorer')


def cell(r,k,d=0,signed=False,pct=False):
    v=r.get(k);return num(v,value(v,decimals=d,signed=signed,percent=pct))


def label_rows(entities,comp,rows,shooting):
    # Existing lineup_labels resolves five-player groups in one snapshot;
    # for single players use exact per-team directories.
    if not rows:return []
    if not shooting and rows[0]['kind']=='lineup':
        _,labeled=entities.lineup_labels(comp,[dict(r,players=r['group'],size=5) for r in rows])
        return [dict(r,display_name=x['lineup_names']) for r,x in zip(rows,labeled)]
    if not shooting and rows[0]['kind']=='team':return [dict(r,display_name=str(r.get('team_code') or r['organisation_id'])) for r in rows]
    names={}
    for org in {r['organisation_id'] for r in rows}:
        _,members,_=entities.team_members(comp,int(org),'players',complete=True)
        names.update({(org,m.ids[-1]):m.title for m in members})
    out=[]
    for r in rows:
        pid=int(r['player_id']) if shooting else ids(r)[0]
        out.append(dict(r,display_name=names.get((r['organisation_id'],pid),f'ID {pid}'),display_player=pid))
    return out


PERF=[('GP represented','games',0),('MIN','minutes',1),('PTS for','points_for',0),('PTS against','points_against',0),('+/-','plus_minus',0),('Off poss.','off_possessions',0),('Def poss.','def_possessions',0),('ORtg','ortg',1),('DRtg','drtg',1),('NetRtg','net_rating',1),('Off poss. points','off_possession_points',0),('Def poss. points','def_possession_points',0),('Event sample GP','event_sample_games',0),('Poss. eligible GP','possession_eligible_games',0),('Poss. sample GP','possession_sample_games',0)]
SHOOT=[('GP with shot events','games',0),('PTS','points',0),('FGM','fg_made',0),('FGA','fg_attempted',0),('FG%','fg_pct',1),('2PM','fg2_made',0),('2PA','fg2_attempted',0),('2P%','fg2_pct',1),('3PM','fg3_made',0),('3PA','fg3_attempted',0),('3P%','fg3_pct',1),('FTM','ft_made',0),('FTA','ft_attempted',0),('FT%','ft_pct',1),('eFG%','efg_pct',1),('TS%','ts_pct',1)]


def render_stats(rows,comp,prefix,view):
    shooting=view.startswith('shooting');has_game='game_id' in rows[0];period=view=='periods';has_player=shooting or rows[0].get('kind')=='player';has_lineup=rows[0].get('kind')=='lineup'
    fields=[f for f in (SHOOT if shooting else PERF) if f[1] in rows[0]]
    h=['Team']+(['Game','Opponent','W/L'] if has_game else [])+(['Period'] if period else [])+(['Player'] if has_player else ['Lineup'] if has_lineup else [])
    out=[]
    for r in rows:
        org=int(r['organisation_id']);data=[dcc.Link(str(r.get('team_code') or org),href=f'/teams/{comp}/{org}')]
        if has_game:data += [dcc.Link(str(r['game_id']),href=f"/games/{comp}/{int(r['game_id'])}"),dcc.Link(str(r['opponent_organisation_id']),href=f"/teams/{comp}/{int(r['opponent_organisation_id'])}"),'W' if r['win'] else 'L']
        if period:data += [cell(r,'period_number')]
        if has_player:
            pid=r['display_player'];data += [dcc.Link(r['display_name']+' · '+str(pid),href=f'/players/{comp}/{org}/{pid}')]
        elif has_lineup:data += [r['display_name']]
        data += [cell(r,k,d,k in ('plus_minus','net_rating'),k.endswith('_pct')) for _,k,d in fields];out.append(data)
    visible=['GP with shot events','PTS','FGM','FGA','FG%','3PM','3PA','3P%','FTM','FTA','FT%','TS%'] if shooting else ['GP represented','MIN','+/-','Off poss.','Def poss.','ORtg','DRtg','NetRtg']
    return interactive_table(h+[f[0] for f in fields],out,prefix,visible_headers=h+visible)


def render_quality(rows,comp):
    if not rows:return notice('Quality unavailable','No verified diagnostic rows. No eligibility inference is made.')
    out=[]
    for r in rows:
        org=r.get('organisation_id');team=dcc.Link(str(org),href=f'/teams/{comp}/{int(org)}') if org else '—'
        out.append([r['team_side'],team,*['Yes' if r[k] else 'No' for k in ('clutch_eligible','stint_eligible','possession_eligible')],r.get('clutch_reason')])
    return html.Div([html.P('Eligibility indicates whether the source permits the analysis, not whether the game had a clutch situation. Player shooting requires its own reference check.',className='muted'),interactive_table(['Side','Team','Clutch eligible','Stint eligible','Possession eligible','Reason'],out,f'clutch-quality-{comp}-{rows[0]["game_id"]}')])


def register_clutch_callbacks(app,queries,entities):
    if dag is None:return
    def k(p):return key(p,MATCH,MATCH,MATCH,MATCH)
    @app.callback(Output(k('content'),'children'),Output(k('chart-data'),'data'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('view'),'value'),prevent_initial_call=True)
    def display(clicks,identity,view):
        if not clicks:raise PreventUpdate
        comp,org,player,game=(identity[x] for x in ('competition','organisation','player','game'))
        try:
            sections=load(queries,comp,org,player,game,view);out=[html.H4(VIEWS[view])];chart=None
            if 'stats' in sections:
                s=sections['stats'];rows=label_rows(entities,comp,s['rows'],view.startswith('shooting'))
                out.append(html.P(s['message'],className='muted'))
                if 'coverage_counts' in sections:
                    o=sections['coverage_counts'];out.append(html.P('Matched game-count coverage: '+o['message']+'. GP represented counts rows with observed clutch sample, not all games played. Coverage counts may be absent from older schemas.',className='muted'))
                if rows:
                    out.append(render_stats(rows,comp,f'clutch-{comp}-{org}-{player}-{game}-{view}',view))
                    if view in ('team','players','periods') and (org or game):chart=dict(identity=identity,rows=rows,view=view)
                else:out.append(notice('No verified clutch rows','Missing/empty publication or no represented clutch sample. Not a zero performance.'))
            if 'quality' in sections:
                q=sections['quality'];out += [html.H4('Game quality'),html.P(q['message'],className='muted'),render_quality(q['rows'],comp)]
            return html.Div(out),chart
        except (ValueError,QueryBusy) as exc:return notice('Clutch unavailable',str(exc)),None
        except Exception:
            LOG.exception('Clutch load failed');return notice('Clutch unavailable','Inspect the local server log and reload.'),None
    @app.callback(Output(k('chart'),'children'),Input(k('chart-data'),'data'),Input('theme-choice','value'),State(k('load'),'id'))
    def chart(data,theme,identity):
        if not data or data.get('identity')!=identity:return None
        return dcc.Graph(figure=comparison(data['rows'],data['view'],theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-clutch','scale':2}})
