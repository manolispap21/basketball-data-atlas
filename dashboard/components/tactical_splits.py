"""Opt-in W/L and custom known-five analysis, independent of Dash data access."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.team_profile import value
from ..services.queries import QueryBusy, QueryInputError
from ..services.lineup_explorer import METHODS
from ..services.tactical_splits import load

LOG=logging.getLogger(__name__)


def key(part,comp,org,player):return dict(type='tactical-split-'+part,competition=comp,organisation=org,player=player)


def panel(row,entities):
    comp,org=row.ids[:2];player=row.ids[2] if row.kind=='players' else 0
    def k(p):return key(p,comp,org,player)
    if dag is None:return notice('Tactical splits unavailable','Install requirements-dashboard.txt.')
    _,members,_=entities.team_members(comp,org,'players',complete=True)
    opts=[dict(label=f'{m.title} ({m.ids[-1]})',value=m.ids[-1]) for m in members]
    modes=[dict(label='Exact combination (2–5 players)',value='exact'),dict(label='Custom known-five conditions',value='custom'),dict(label='Player ON/OFF',value='onoff')]
    controls=[html.Label(['View',dcc.Dropdown(id=k('mode'),options=modes if not player else modes[-1:],value='onoff' if player else 'exact',clearable=False,className='catalog-select')]),html.Label(['Possession method',dcc.Dropdown(id=k('method'),options=[dict(label=v,value=m) for m,v in METHODS.items()],value='supported_full',clearable=False,className='catalog-select')]),html.Label(['Include all selected players (or one for ON/OFF)',dcc.Dropdown(id=k('include'),options=opts,value=[player] if player else [],disabled=bool(player),multi=True,className='catalog-select')]),html.Label(['Exclude every selected player (custom only)',dcc.Dropdown(id=k('exclude'),options=opts,value=[],disabled=bool(player),multi=True,className='catalog-select')]),html.Label(['Role group (custom only)',dcc.Dropdown(id=k('any'),options=opts,value=[],disabled=bool(player),multi=True,className='catalog-select')]),html.Label(['Minimum players from role group',dcc.Dropdown(id=k('group-min'),options=[dict(label=str(i),value=i) for i in range(1,6)],value=1,clearable=False,disabled=bool(player),className='catalog-select')]),html.Label(['Game ID (optional)',dcc.Input(id=k('game'),type='number',min=1,step=1,placeholder='All games',className='grid-input')]),html.Button('Run / refresh split',id=k('load'),n_clicks=0,type='button',className='button')]
    return html.Details([html.Summary('Custom tactical analysis & W/L splits'),html.P('Pool game-level counts, not ratings. Exact combinations use published 2–5 player rows; custom conditions partition known exact fives only. Unknown lineups are not treated as exclusions. Custom ratings are available for the terminal method only: full-possession eligibility can span changes of the other teammates. Choose player IDs as tactical roles; no automatic role inference.',className='muted'),html.Div(controls,className='catalog-controls lineup-controls'),dcc.Loading(html.Div(id=k('content')),delay_show=180)],className='page-section grid-glossary lineup-explorer')


FIELDS=[('GP represented','games',0),('GP with positive time','time_games',0),('MIN','minutes',1),('PTS for','points_for',0),('PTS against','points_against',0),('+/-','plus_minus',0),('+/- /40','pm_per40',1),('Off poss.','off_possessions',0),('Def poss.','def_possessions',0),('ORtg','ortg',1),('DRtg','drtg',1),('NetRtg','net_rating',1),('Sample GP','sample_games',0),('Sample PTS','off_points',0),('Sample opp PTS','def_points',0),('Unknown MIN (same game universe)','unknown_minutes',1)]


def render(result,mode,method,comp,org,player,selection):
    rows=result['rows'];out=[html.P(f'{result["source_rows"]:,} source game rows · {METHODS[method]} · {selection} · {result["message"]}',className='muted')]
    if not rows:return html.Div(out+[notice('No verified rows','No eligible published game-level rows for this selection. Not a zero performance.')])
    fields=[f for f in FIELDS if any(f[1] in r for r in rows)]
    data=[[r['outcome'],r['state'],*[num(r.get(k),value(r.get(k),decimals=d,signed=k in ('plus_minus','pm_per40','net_rating'))) for _,k,d in fields]] for r in rows]
    if mode=='custom':out.append(html.P('Matches and other known fives partition only represented known-lineup time. GP counts overlap between groups. '+('Terminal credit is additive over distinct fives.' if method=='terminal' else 'Full-possession custom ratings deliberately omitted; choose Terminal for a terminal-attribution comparison.'),className='muted'))
    if mode=='onoff':out.append(html.P('ON and OFF use the same represented game universe. Unknown time is excluded from both; OFF is not inferred by subtracting ON from total game time. Difference rows compare pooled rates, not counts.',className='muted'))
    out.append(interactive_table(['Result','State']+[f[0] for f in fields],data,f'tactical-{comp}-{org}-{player}',visible_headers=['Result','State','GP represented','MIN','+/-','Off poss.','Def poss.','ORtg','DRtg','NetRtg']))
    return html.Div(out)


def register_tactical_callbacks(app,queries,entities):
    if dag is None:return
    def k(p):return key(p,MATCH,MATCH,MATCH)
    @app.callback(Output(k('content'),'children'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('mode'),'value'),State(k('method'),'value'),State(k('include'),'value'),State(k('exclude'),'value'),State(k('any'),'value'),State(k('game'),'value'),State(k('group-min'),'value'),prevent_initial_call=True)
    def display(clicks,identity,mode,method,inc,exc,any_ids,game,group_min):
        if not clicks:raise PreventUpdate
        comp,org,profile=(identity[x] for x in ('competition','organisation','player'))
        try:
            _,members,_=entities.team_members(comp,org,'players',complete=True)
            names={m.ids[-1]:m.title for m in members}
            if profile and (mode!='onoff' or inc!=[profile]):raise QueryInputError('Select the current player.')
            selected=(inc or [])+(exc or [])+(any_ids or [])
            if not set(selected)<=set(names):raise QueryInputError('Selected players must belong to this indexed team edition.')
            selection='; '.join(label+': '+', '.join(names[p] for p in ids) for label,ids in [('Include',inc),('Exclude',exc),(f'At least {group_min} of',any_ids)] if ids)
            if mode=='onoff':
                if len(inc or [])!=1 or exc or any_ids:raise QueryInputError('ON/OFF requires one included player and no other conditions.')
                player=inc[0];inc=[]
            else:player=0
            result=load(queries,comp,org,mode,method,inc,exc,any_ids,player,game or 0,group_min)
            return render(result,mode,method,comp,org,profile,selection)
        except (ValueError,QueryBusy) as exc:return notice('Tactical analysis unavailable',str(exc))
        except Exception:
            LOG.exception('Tactical analysis failed');return notice('Tactical analysis unavailable','Inspect the local server log and reload.')
