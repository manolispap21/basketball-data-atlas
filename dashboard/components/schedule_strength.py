"""Lazy, edition-scoped schedule strength and adjusted shooting views."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.schedule_strength import load, VIEWS, numeric
from ..services.grid_queries import competition_id
from ..services.queries import QueryBusy
LOG=logging.getLogger(__name__)
NOTE='Retrospective estimates, not predictions. Adjusted ratings use box-estimated possessions and ridge regression within connected schedule components. Opponent ratings exclude every game between the focal pair. Shooting references exclude all games involving the focal team and shrink toward a competition prior. Player adjustments pool all teams in an edition, using matched exposure; only TS% and eFG% are adjusted. Different components and editions are not a common strength scale.'


def key(part,comp,org,player,game):return dict(type='strength-'+part,competition=comp,organisation=org,player=player,game=game)
def panel(row=None):
    comp=row.ids[0] if row else 0;org=row.ids[1] if row and row.kind in ('teams','players') else 0;player=row.ids[2] if row and row.kind=='players' else 0;game=row.ids[1] if row and row.kind=='games' else 0
    views=['players'] if player else ['games'] if game else ['teams','games'] if org else ['teams','players','games']
    def k(p):return key(p,comp,org,player,game)
    return html.Details([html.Summary('Schedule strength & opponent-adjusted shooting'),html.P(NOTE,className='muted'),html.Div([html.Label(['Competition edition',dcc.Dropdown(id=k('edition'),options=[],value=None,className='catalog-select')]) if not comp else html.Div(dcc.Dropdown(id=k('edition'),options=[],value=str(comp)),style={'display':'none'}),html.Label(['View',dcc.Dropdown(id=k('view'),options=[dict(label=VIEWS[v],value=v) for v in views],value=views[0],clearable=False,className='catalog-select')]),html.Button('Load strength analysis',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),dcc.Loading(html.Div(id=k('results')),delay_show=180)],className='page-section grid-glossary')


def cell(v):return num(v,f'{v:.2f}' if numeric(v) else '—')
def label(k):return k.replace('_',' ').replace('pct','%').replace(' pp',' (pp)').replace('ortg','ORtg').replace('drtg','DRtg').title()


def render(rows,coverage,comp,view,entities,org=0,player=0,game=0):
    out=[html.H4(VIEWS[view]),*[html.P(k+': '+v,className='muted') for k,v in coverage.items()]]
    if not rows:return html.Div(out+[notice('No verified rows','No published strength analysis for this scope. Not a zero value.')])
    from ..services.schedule_strength import SPECS
    exclude={'competition_id','organisation_id','opp_organisation_id','game_id','player_id'}
    fields=[k for k in SPECS[view][1] if k not in exclude]
    names={}
    if view!='players':
        _,members,_=entities.competition_members(comp,'teams',complete=True)
        names={r.ids[1]:r.title for r in members}
    def team(oid):
        return dcc.Link(names.get(oid,f'Team {oid}'),href=f'/teams/{comp}/{int(oid)}')
    headers=['Player','Team(s)','Position'] if view=='players' else ['Team','Opponent','Game'] if view=='games' else ['Team']
    visible= {'teams':('component_id','rating_status','reference_games','adjusted_ortg','adjusted_drtg','adjusted_net_rating','sos_status','sos_opp_adjusted_net_rating','sos_coverage_pct'), 'games':('reference_component_id','sos_status','opp_adjusted_net_rating','ts_status','ts_expected_pct','efg_status','efg_expected_pct'), 'players':('games_played','ts_status','ts_matched_observed_pct','ts_expected_pct','ts_above_opponent_expected_pp','ts_opponent_adjusted_pct','efg_status','efg_above_opponent_expected_pp','sos_status','sos_opp_adjusted_net_rating')}[view]
    data=[]
    for r in rows:
        if view=='players':
            ids=r['organisations'];pid=r['player_id'];name=r['name']+' · '+str(pid)
            a=[dcc.Link(name,href=f'/players/{comp}/{ids[0]}/{pid}') if len(ids)==1 else name,r['team_codes'],r['position']]
        else:
            a=[team(r['organisation_id'])]
            if view=='games':a += [team(r['opp_organisation_id']),dcc.Link(str(r['game_id']),href=f'/games/{comp}/{int(r["game_id"])}')]
        data.append(a+[cell(r.get(k)) if not k.endswith('status') else r.get(k) for k in fields])
    out += [html.P('All verified rows in this scope. Sort/filter in the table; compare adjusted team ratings only within the same component. Unavailable or ineligible estimates are blank; use Visible columns for matched denominators and coverage.',className='muted'),interactive_table(headers+[label(k) for k in fields],data,f'strength-{comp}-{org}-{player}-{game}-{view}',visible_headers=headers+[label(k) for k in visible])]
    return html.Div(out)


def register_strength_callbacks(app,service,entities):
    @app.callback(Output(key('edition',0,0,0,0),'options'),Input(key('edition',0,0,0,0),'id'))
    def editions(_):
        _,choices=entities.edition_choices();return [dict(label=l,value=v) for v,l in choices]
    def k(p):return key(p,MATCH,MATCH,MATCH,MATCH)
    # All scopes use the same dropdown value property; fixed-edition dropdown is hidden.
    @app.callback(Output(k('results'),'children'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('view'),'value'),State(k('edition'),'value'),prevent_initial_call=True)
    def run(clicks,identity,view,edition):
        if not clicks:raise PreventUpdate
        try:
            comp=identity['competition'] or competition_id(edition);org,player,game=(identity[x] for x in ('organisation','player','game'))
            rows,coverage=load(service,comp,view,org,player,game);return render(rows,coverage,comp,view,entities,org,player,game)
        except (ValueError,QueryBusy) as exc:return notice('Strength analysis unavailable',str(exc))
        except Exception:
            LOG.exception('Strength analysis failed');return notice('Strength analysis unavailable','Inspect local server log and retry.')
