"""One focused page for published competition rankings."""
import logging
from dash import Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.leaderboards import METRICS, options, metric_for, query, ranked_rows
from ..services.competition_overview import publication_token
from ..services.queries import QueryBusy, QueryInputError
from ..metric_display import coverage_message

LOG=logging.getLogger(__name__)
DEFAULT='players:players_box:points_per_game'


def panel():
    return html.Section([
        html.H2('Statistical leaderboards'),
        html.P('Select one competition edition, a metric and the minimum eligible sample. Rankings use the full filtered publication before selecting the Top N.',className='muted'),
        html.Div([
            html.Label(['Competition edition',dcc.Dropdown(id='leaders-comp',options=[],placeholder='Select competition',className='catalog-select')]),
            html.Label(['Entity',dcc.Dropdown(id='leaders-kind',options=[dict(label='Players',value='players'),dict(label='Teams',value='teams')],value='players',clearable=False,className='catalog-select')]),
            html.Label(['Metric',dcc.Dropdown(id='leaders-metric',options=options('players'),value=DEFAULT,clearable=False,className='catalog-select')]),
            html.Label(['Minimum sample games',dcc.Input(id='leaders-gp',type='number',min=0,max=10000,step=1,value=3,className='grid-input')]),
            html.Label([html.Span('Minimum exposure',id='leaders-sample-label'),dcc.Input(id='leaders-sample',type='number',min=0,max=10000000,step='any',value=0,disabled=True,className='grid-input')]),
            html.Label(['Results',dcc.Dropdown(id='leaders-limit',options=[dict(label=f'Top {n}',value=n) for n in (25,50,100,200)],value=50,clearable=False,className='catalog-select')]),
            html.Button('Show leaders',id='leaders-load',n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),
        html.P(id='leaders-catalog-status',className='muted'),html.P(id='leaders-metric-note',className='muted'),
        dcc.Loading(html.Div(id='leaders-results',children=html.P('Select an edition and choose Show leaders.',className='muted')),delay_show=180),
    ],className='page-section')


def render(page,q,m):
    coverage=coverage_message(page.summary,page.source_freshness,page.coverage)
    if not publication_token(page): return notice('Leaderboard unavailable',coverage)
    ranked=ranked_rows(page,q,m)
    if not ranked: return notice('No qualifying entries',coverage+' Try reducing the minimum sample.')
    comp=q.competitions[0]
    headers=['Rank']+(['Player','Team'] if m.kind=='players' else ['Team'])+[m.label,'Published GP','Sample GP']+[label for _,label in m.samples]
    def cell(v,fmt): return num(v,'—' if v is None else format(v,fmt))
    data=[]
    for rank,r in ranked:
        org=r['organisation_id']; team=dcc.Link(r.get('team_name') or f'Team {org}',href=f'/teams/{comp}/{org}')
        name=' '.join(str(r.get(k) or '') for k in ('first_name','last_name')).strip()
        identities=[dcc.Link(name or f"Player {r['player_id']}",href=f"/players/{comp}/{org}/{r['player_id']}"),team] if m.kind=='players' else [team]
        v=r[m.field]
        data.append([cell(rank,'d'),*identities,num(v,f'{v:.2f}{m.unit}'),cell(r.get('games_played'),'.0f'),cell(r.get(m.games),'.0f'),*[cell(r.get(k),'.2f') for k,_ in m.samples]])
    filters='; '.join(f'{k} {op} {v}' for k,op,v in q.filters if v is not None)
    return html.Div([html.H3(f'{m.group} · {m.label} · Edition {comp}'),
        html.P(f'{len(data)} ranked entries. '+('Additional qualifying entries exist; only the requested Top N is displayed. A boundary tie may be split by stable IDs.' if page.has_more else 'All qualifying entries displayed.')+' Ranking uses unrounded values; equal values share a rank. Table filters only affect displayed entries.',className='muted'),
        html.P(f"{'Lowest' if m.ascending else 'Highest'} first · {filters}",className='muted'),
        html.P(coverage,className='muted'),interactive_table(headers,data,'leaders-ranked')])


def register_leaderboard_callbacks(app,service,entities):
    @app.callback(Output('leaders-comp','options'),Output('leaders-catalog-status','children'),Input('leaders-comp','id'))
    def competitions(_):
        result,choices=entities.edition_choices()
        return [dict(label=label,value=value) for value,label in choices],result.message if not result.created_utc else f'Catalog: {result.created_utc} · select an exact edition ID.'

    @app.callback(Output('leaders-metric','options'),Output('leaders-metric','value'),Input('leaders-kind','value'))
    def metrics(kind):
        opts=options(kind)
        return opts,opts[0]['value'] if opts else None

    @app.callback(Output('leaders-sample-label','children'),Output('leaders-sample','disabled'),Output('leaders-sample','value'),Output('leaders-metric-note','children'),Input('leaders-metric','value'))
    def sample(key):
        m=METRICS.get(key) if isinstance(key,str) else None
        if m is None:return 'Minimum exposure',True,0,''
        label='Minimum '+(' / '.join(s for _,s in m.samples)) if m.samples else 'Minimum exposure (not applicable)'
        return label,not bool(m.samples),m.minimum,m.note or 'Minimum games refers to the published sample for this metric.'

    @app.callback(Output('leaders-results','children'),Input('leaders-load','n_clicks'),State('leaders-kind','value'),State('leaders-metric','value'),State('leaders-comp','value'),State('leaders-gp','value'),State('leaders-sample','value'),State('leaders-limit','value'),prevent_initial_call=True)
    def load(clicks,kind,key,comp,games,minimum,limit):
        if not clicks:raise PreventUpdate
        try:
            m=metric_for(kind,key); q=query(kind,key,comp,games,minimum,limit)
            return render(service.page(q),q,m)
        except (QueryInputError,QueryBusy) as exc: return notice('Leaderboard unavailable',str(exc))
        except Exception:
            LOG.exception('Leaderboard failed')
            return notice('Leaderboard unavailable','Query failed; see local server log and retry.')
