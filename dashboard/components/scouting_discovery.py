"""Scouting page: explicit edition selection and server-side eligibility filters."""
import logging
from dash import Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.scouting_discovery import DEFAULT, METRICS, POSITIONS, options, query, result_rows, organisations
from ..services.queries import QueryInputError, QueryBusy
from ..metric_display import coverage_message
LOG=logging.getLogger(__name__)

def dropdown(id,opts,**kw): return dcc.Dropdown(id=id,options=opts,className='catalog-select',**kw)
def number(id,value):return dcc.Input(id=id,type='number',value=value,step='any',className='grid-input')
def panel():
    opts=options()
    return html.Section([html.H2('Player discovery'),html.P('Select up to 16 editions. Only published eligible scouting profiles and eligible selected metrics qualify. Cross-edition values are descriptive, not strength-adjusted rankings.',className='muted'),
        html.Div([html.Label(['Competition editions',dropdown('discover-editions',[],multi=True,placeholder='Choose editions')]),
        html.Label(['Declared position',dropdown('discover-position',[dict(label='All positions' if p=='all' else p,value=p) for p in POSITIONS],value='all',clearable=False)]),
        html.Label(['Minimum games',number('discover-games',3)]),html.Label(['Minimum minutes',number('discover-minutes',60)]),
        html.Label(['Sort metric',dropdown('discover-sort',opts,value=DEFAULT,clearable=False)]),
        html.Label(['Sort direction',dropdown('discover-direction',[dict(label='Highest first',value='desc'),dict(label='Lowest first',value='asc')],value='desc',clearable=False)]),
        html.Label(['Results',dropdown('discover-limit',[dict(label=str(n),value=n) for n in (25,50,100,200)],value=50,clearable=False)])],className='catalog-controls lineup-controls'),
        html.P(id='discover-catalog-status',className='muted'),
        html.Details([html.Summary('Additional metric criteria (all must match)'),*[html.Div([dropdown(f'discover-criterion-{i}',opts,placeholder='Optional metric'),dropdown(f'discover-op-{i}',[dict(label='At least',value='>='),dict(label='At most',value='<=')],value='>=',clearable=False),number(f'discover-value-{i}',None)],className='catalog-controls lineup-controls') for i in range(3)]]),
        html.Button('Find players',id='discover-load',n_clicks=0,type='button',className='button'),
        dcc.Loading(html.Div(id='discover-results',children=html.P('Choose editions and Find players.',className='muted')),delay_show=180)],className='page-section')

def render(page,q):
    rows=result_rows(page,q); sort=q.order_by[0][0]
    keys=list(dict.fromkeys([sort,*[k for k,op,v in q.filters if k in METRICS]]))
    def cell(v,unit=''):return num(v,'—' if v is None else f'{v:.2f}{unit}')
    headers=['Player','Edition','Season','Gender','Age','Teams','Position','GP','MIN']
    for k in keys: headers.extend([METRICS[k].label,METRICS[k].label+' · sample GP',METRICS[k].label+' · exposure'])
    headers+=['Competition box coverage','Team box coverage']
    data=[]
    for r in rows:
        cid,pid=r['competition_id'],r['player_id']; ids=organisations(r)
        name=' '.join(str(r.get(k) or '') for k in ('first_name','last_name')).strip() or f'Player {pid}'
        # Multi-team profiles are pooled; link the edition rather than pretend one team represents the pooled values.
        player=dcc.Link(name,href=f'/players/{cid}/{ids[0]}/{pid}') if len(ids)==1 else f'{name} (multiple teams · ID {pid})'
        d=[player,dcc.Link(r.get('competition_name') or f'Edition {cid}',href=f'/competitions/{cid}'),r.get('competition_season'),r.get('competition_gender'),r.get('competition_age'),r.get('team_codes'),r.get('position_exact') or r.get('position_family'),cell(r.get('games_played')),cell(r.get('minutes'))]
        for k in keys:
            m=METRICS[k]; d.extend([cell(r.get(k),m.unit),cell(r.get(m.games)),cell(r.get(m.denominator))])
        d.extend([cell(r.get('competition_box_coverage_pct'),'%'),cell(r.get('team_player_box_coverage_pct'),'%')]);data.append(d)
    coverage=coverage_message(page.summary,page.source_freshness,page.coverage)
    coverage_rows=[html.Li(f"Edition {c['competition_id']}: {c.get('availability')}" + (' (missing receipt)' if c.get('availability') in ('AVAILABLE','EMPTY') and not c.get('receipt_sha256') else '')) for c in page.coverage]
    return html.Div([html.H3('Discovery results'),html.P(coverage,className='muted'),html.Details([html.Summary('Edition coverage'),html.Ul(coverage_rows)]),
        html.P(f'{len(rows)} matching player-edition entries displayed. '+('Additional qualifying entries exist. ' if page.has_more else '')+'Sorted across verified available editions before limiting results. Differences in age, competition and opposition are not adjusted. Table filters affect displayed entries only. Published eligibility rules still apply even if minimum games/minutes are reduced.',className='muted'),
        interactive_table(headers,data,'scouting-discovery',visible_headers=set(headers[:9]+[METRICS[k].label for k in keys])) if data else notice('No qualifying entries','Check edition coverage and reduce or change criteria.')])

def register_discovery_callbacks(app,service,entities):
    @app.callback(Output('discover-editions','options'),Output('discover-catalog-status','children'),Input('discover-editions','id'))
    def editions(_):
        status,choices=entities.edition_choices()
        return [dict(label=l,value=v) for v,l in choices],status.message if not status.created_utc else f'Catalog: {status.created_utc}'
    @app.callback(Output('discover-results','children'),Input('discover-load','n_clicks'),*[State('discover-'+s,'value') for s in ('editions','position','games','minutes','sort','direction','limit')],*[State(f'discover-{s}-{i}','value') for i in range(3) for s in ('criterion','op','value')],prevent_initial_call=True)
    def load(clicks,editions,position,games,minutes,sort,direction,limit,*values):
        if not clicks: raise PreventUpdate
        try:
            criteria=[tuple(values[i:i+3]) for i in range(0,9,3) if values[i] is not None]
            q=query(editions,position,games,minutes,sort,direction,criteria,limit)
            return render(service.page(q),q)
        except (QueryInputError,QueryBusy) as exc: return notice('Discovery unavailable',str(exc))
        except Exception:
            LOG.exception('Player discovery failed'); return notice('Discovery unavailable','Query failed; see local server log and retry.')
