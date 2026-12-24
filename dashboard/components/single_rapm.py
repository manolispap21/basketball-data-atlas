"""Published single-competition impact explorer."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.single_rapm import ranked, METRICS, number, EFFECTS
from ..services.grid_queries import competition_id
from ..services.queries import QueryBusy, QueryInputError
from ..services.rapm_reliability import load_single
from .rapm_reliability import single_panel,single_columns,single_cells
LOG=logging.getLogger(__name__)
NOTE='APM uses minimum-norm OLS; RAPM uses ridge regularization on stable, event-checked ten-player possessions. Effects are points per 100 modeled possessions; positive defense means fewer opponent points, so net = offense + defense. Compare only within the same connected component and edition. Exposure thresholds are heuristics, not confidence guarantees.'


def key(part,comp,org,player):return dict(type='single-rapm-'+part,competition=comp,organisation=org,player=player)
def panel(row=None):
    comp=row.ids[0] if row else 0;org=row.ids[1] if row and row.kind=='players' else 0;player=row.ids[2] if org else 0
    def k(p):return key(p,comp,org,player)
    children=[html.P(NOTE,className='muted'),html.Div([
        html.Label(['Competition edition',dcc.Dropdown(id=k('edition'),options=[],value=None,className='catalog-select')]) if not comp else html.Div(dcc.Dropdown(id=k('edition'),options=[],value=str(comp)),style={'display':'none'}),
        html.Label(['Rank by',dcc.Dropdown(id=k('metric'),options=[dict(label=v,value=x) for x,v in METRICS.items()],value='rapm_net',clearable=False,className='catalog-select')]),
        html.Label(['Minimum model games',dcc.Input(id=k('games'),type='number',min=0,max=10000,step=1,value=0 if player else 5,className='grid-input')]),
        html.Label(['Minimum possessions per role',dcc.Input(id=k('poss'),type='number',min=0,max=10000000,step=1,value=0 if player else 100,className='grid-input')]),
        html.Label(['Component (0 = all, ranked separately)',dcc.Input(id=k('component'),type='number',min=0,max=10000,step=1,value=0,className='grid-input')]),
        html.Button('Load RAPM',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),dcc.Loading(html.Div(id=k('results')),delay_show=180)]
    return html.Details([html.Summary('Competition RAPM & APM'),*children],className='page-section grid-glossary') if row else html.Section([html.H2('Competition RAPM & APM'),*children],className='page-section')


def cell(v,dec=2):return num(v,f'{v:.{dec}f}' if number(v) else '—')
def render(m,rows,coverage,comp,metric,games,poss,component,player,diagnostics=None):
    out=[html.P(k+': '+v,className='muted') for k,v in coverage.items()]
    if m is None:return html.Div(out+[notice('No verified model','No single-edition RAPM model published. Not a zero impact estimate.')])
    out.extend([html.H4(f'Edition {comp} · Model sample'),html.P(f"{m['games']} games · {m['players']} players · {m['possessions']:,} possessions · {m['connected_components']} connected components · alpha {m['alpha']:g}"),html.P('Model: '+str(m.get('model'))+' · Sample: '+str(m.get('sample')),className='muted')])
    if m['connected_components']>1:out.append(notice('Disconnected player groups','Ranks are calculated separately in each component. Coefficients from disconnected groups are not a common ranking.'))
    if player:out.append(html.P('Player estimate pools the entire edition, regardless of team. Rank is relative to the selected eligible component sample.',className='muted'))
    if diagnostics is not None:out.append(single_panel(m,diagnostics,f'single-reliability-{comp}-{player}'))
    result=ranked(rows,metric,games,poss,component,player)
    if not result:return html.Div(out+[notice('No qualifying player estimates','Lower the sample threshold or select a different component or metric.')])
    headers=['Component','Rank','Player','Team codes','Games','Off possessions','Def possessions','Exposure flag',*[METRICS[k] for k in EFFECTS]]
    visible=headers[:8]+[METRICS[k] for k in EFFECTS if k.startswith('rapm') or k==metric]
    if diagnostics is not None:
        headers+=single_columns()
        if metric.startswith('rapm_'):
            role=metric.split('_')[1].upper()
            visible += ['Valid bootstrap draws','Valid LOGO fits',*[f'{role} {s}' for s in ('2.5%','97.5%','LOGO max shift')]]
    data=[]
    for rank,r in result:
        name=' '.join(str(r.get(k) or '') for k in ('first_name','last_name')).strip() or f"Player {r['player_id']}"
        data.append([cell(r['component_id'],0),cell(rank,0),name+' · '+str(r['player_id']),r.get('team_codes'),cell(r['games'],0),cell(r['off_possessions'],0),cell(r['def_possessions'],0),r.get('sample_flag'),*[cell(r.get(k)) for k in EFFECTS],*(single_cells(r) if diagnostics is not None else [])])
    out.extend([html.P(f'Ranked by {METRICS[metric]}; higher is more positive for all six effects. Equal unrounded values share ranks. Table sorting does not change model ranks.',className='muted'),interactive_table(headers,data,f'single-rapm-{comp}-{player}',visible_headers=visible)])
    return html.Div(out)


def register_single_rapm_callbacks(app,service,entities):
    @app.callback(Output(key('edition',0,0,0),'options'),Input(key('edition',0,0,0),'id'))
    def editions(_):
        _,choices=entities.edition_choices();return [dict(label=l,value=v) for v,l in choices]
    def k(p):return key(p,MATCH,MATCH,MATCH)
    @app.callback(Output(k('results'),'children'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('edition'),'value'),State(k('metric'),'value'),State(k('games'),'value'),State(k('poss'),'value'),State(k('component'),'value'),prevent_initial_call=True)
    def run(clicks,identity,edition,metric,games,poss,component):
        if not clicks:raise PreventUpdate
        try:
            comp=identity['competition'] or competition_id(edition)
            # Validate controls before accessing the publication.
            ranked([],metric,games,poss,component,identity['player'])
            m,rows,coverage,diagnostics=load_single(service,comp)
            return render(m,rows,coverage,comp,metric,games,poss,component,identity['player'],diagnostics)
        except (ValueError,QueryBusy) as exc:return notice('RAPM unavailable',str(exc))
        except Exception:
            LOG.exception('Single-edition RAPM failed');return notice('RAPM unavailable','Inspect local server log and retry.')
