"""Lazy player teammate tables and team/player pair heatmaps."""
import logging
import json
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.teammates import load_teammates, METRICS
from ..services.lineup_explorer import METHODS, METHOD_NOTES
from ..services.queries import QueryInputError, QueryBusy
from ..charts.teammates import pair_heatmap

LOG=logging.getLogger(__name__)


def key(part,comp,org,player): return dict(type='teammates-'+part,competition=comp,organisation=org,player=player)


def panel(row):
    comp,org=row.ids[:2]; player=row.ids[2] if row.kind=='players' else 0
    def k(part): return key(part,comp,org,player)
    if dag is None:return notice('Teammate explorer unavailable','Install requirements-dashboard.txt.')
    return html.Details([html.Summary('Teammate combinations & pair heatmap' if player else 'Teammate pair heatmap'),
        html.P('Only shared-court combinations in this edition and team. A pair includes any three other teammates. Only players represented in eligible pairs appear on the heatmap. Missing or excluded cells are blank; results overlap and are not causal player effects.',className='muted'),
        html.Div([
            html.Label(['Combination size',dcc.Dropdown(id=k('size'),options=[{'label':str(n),'value':n} for n in (2,3,4,5)],value=2,disabled=not bool(player),clearable=False,className='catalog-select')]),
            html.Label(['Possession method',dcc.Dropdown(id=k('method'),options=[{'label':v,'value':m} for m,v in METHODS.items()],value='supported_full',clearable=False,className='catalog-select')]),
            html.Label(['Minimum minutes',dcc.Input(id=k('minutes'),type='number',min=0,max=100000,step=.5,value=5,className='grid-input')]),
            html.Label(['Minimum possessions per side',dcc.Input(id=k('possessions'),type='number',min=0,max=1000000,step=1,value=10,className='grid-input')]),
            html.Button('Load / reload teammates',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),
        dcc.Loading(html.Div(id=k('status')),delay_show=180),dcc.Store(id=k('data')),
        html.Div(id=k('table')),
        html.Label(['Pair heatmap metric',dcc.Dropdown(id=k('metric'),options=[{'label':v,'value':m} for m,v in METRICS.items()],value='net_rating',clearable=False,className='catalog-select')]),
        html.Div(id=k('chart'))],className='page-section grid-glossary lineup-explorer')


def table(rows, names, comp, org, player, method, size):
    headers=['Teammates','GP','MIN','+/-','Off poss.','Def poss.','ORtg','DRtg','NetRtg']
    p=method+'_'; fields=['games','minutes','plus_minus',p+'off_possessions',p+'def_possessions',p+'ortg',p+'drtg',p+'net_rating']
    out=[]
    for r in rows:
        ids=[i for i in json.loads(r['players']) if i!=player]
        label=' · '.join(names.get(str(i),'ID '+str(i))+' ('+str(i)+')' for i in ids)
        cells=[dcc.Link(label,href=f'/players/{comp}/{org}/{ids[0]}') if len(ids)==1 and str(ids[0]) in names else label]
        for i,k in enumerate(fields):
            v=r.get(k); cells.append(num(v,'—' if v is None else format(v,'.0f' if i in (0,2,3,4) else '.1f')))
        out.append(cells)
    return interactive_table(headers,out,f'teammates-{comp}-{org}-{player}-{size}')


def register_teammate_callbacks(app,queries,entities):
    if dag is None:return
    def k(part):return key(part,MATCH,MATCH,MATCH)
    @app.callback(Output(k('status'),'children'),Output(k('table'),'children'),Output(k('data'),'data'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('size'),'value'),State(k('method'),'value'),State(k('minutes'),'value'),State(k('possessions'),'value'),prevent_initial_call=True)
    def load(clicks,identity,size,method,minutes,possessions):
        if not clicks:raise PreventUpdate
        comp,org,player=(identity[n] for n in ('competition','organisation','player'))
        try:
            rows,msg,receipt=load_teammates(queries,comp,org,player or None,size,method,minutes,possessions)
            status,members,_=entities.team_members(comp,org,'players',complete=True)
            names={str(r.ids[-1]):r.title for r in members}
            output=table(rows,names,comp,org,player,method,size) if player and rows else None
            data=dict(competition=comp,organisation=org,player=player,size=size,method=method,rows=rows if size==2 else [],names=names)
            return html.Div([html.P(f'{len(rows)} matching combinations · {METHODS[method]} · minimum {minutes} min, {possessions} possessions per side. {msg}'),html.P(METHOD_NOTES[method]+f' Names: catalog {status.created_utc or status.state}; metadata only. Reload after updates.',className='muted')]),output,data
        except (ValueError,QueryBusy) as exc:return notice('Teammate view unavailable',str(exc)),None,None
        except Exception:
            LOG.exception('Teammate view failed');return notice('Teammate view unavailable','Inspect the local server log and retry.'),None,None
    @app.callback(Output(k('chart'),'children'),Input(k('data'),'data'),Input(k('metric'),'value'),Input('theme-choice','value'),State(k('load'),'id'))
    def chart(data,metric,theme,identity):
        if not data or any(data.get(n)!=identity[n] for n in ('competition','organisation','player')):return None
        if data['size']!=2:return html.P('Choose pairs and reload to view the heatmap.',className='muted')
        try:
            return dcc.Graph(figure=pair_heatmap(data['rows'],data['names'],data['player'] or None,data['method'],metric,theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-pair-heatmap','scale':2}})
        except (ValueError,TypeError,KeyError) as exc:return notice('Heatmap unavailable',str(exc))
