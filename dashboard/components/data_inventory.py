"""Explicit-load metadata inventory. No write or refresh of source data."""
import logging
from dash import html,dcc,Input,Output,State
from dash.exceptions import PreventUpdate
from analytics.materialization.registry import REGISTRY
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.data_inventory import VIEWS
from ..services.queries import QueryBusy
LOG=logging.getLogger(__name__)


def panel():
    return html.Section([html.H2('Dataset inventory & quality'),html.P('Inspect the published catalog. No live verification, source freshness check or download is performed here.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id='inventory-view',options=[dict(label=v,value=k) for k,v in VIEWS.items()],value='editions',clearable=False,className='catalog-select')]),
        html.Label(['Competition edition',dcc.Dropdown(id='inventory-edition',options=[dict(label='All competitions',value='ALL')],value='ALL',clearable=False,className='catalog-select')]),
        html.Label(['Analytics job',dcc.Dropdown(id='inventory-job',options=[dict(label='All jobs',value='ALL')]+[dict(label=k,value=k) for k,v in REGISTRY.items() if v.scope=='competition'],value='ALL',clearable=False,className='catalog-select')]),
        html.Button('Load inventory',id='inventory-load',n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),
        html.P('For publication/table details choose one competition. For quality also choose a job. For global cohorts choose All competitions and All jobs.',className='muted'),dcc.Loading(html.Div(id='inventory-result'),delay_show=180)],className='page-section')


def render(result,view):
    out=[html.H3(VIEWS[view]),html.P(f'Snapshot: {result.created} · Source freshness: {result.freshness} · Live verification: NOT_PERFORMED',className='muted'),html.P(result.note,className='muted')]
    if not result.rows:return html.Div(out+[notice('No indexed entries','No rows match this snapshot and scope. This is not a live check.')])
    data=[]
    for r in result.rows:
        row=[]
        for h,v in zip(result.headers,r):
            if h=='Competition' and type(r[0]) is int:row.append(dcc.Link(v,href=f'/competitions/{r[0]}'))
            elif type(v) in (int,float):row.append(num(v,f'{v:,}' if type(v) is int else f'{v:.2f}'))
            else:row.append(v)
        data.append(row)
    return html.Div(out+[interactive_table(result.headers,data,'inventory-'+view)])


def register_inventory_callbacks(app,service,entities):
    @app.callback(Output('inventory-edition','options'),Input('inventory-edition','id'),Input('refresh-catalog','n_clicks'))
    def options(_id,_refresh):
        _,choices=entities.edition_choices()
        return [dict(label='All competitions',value='ALL')]+[dict(label=l,value=v) for v,l in choices]
    @app.callback(Output('inventory-result','children'),Input('inventory-load','n_clicks'),State('inventory-view','value'),State('inventory-edition','value'),State('inventory-job','value'),prevent_initial_call=True)
    def load(clicks,view,edition,job):
        if not clicks:raise PreventUpdate
        try:return render(service.read(view,edition,job),view)
        except FileNotFoundError:return notice('Catalog unavailable','No published catalog found. Build or install a dataset first.')
        except (ValueError,QueryBusy) as exc:return notice('Inventory unavailable',str(exc))
        except Exception:
            LOG.exception('Inventory read failed');return notice('Inventory unavailable','Inspect the local server log and retry.')
