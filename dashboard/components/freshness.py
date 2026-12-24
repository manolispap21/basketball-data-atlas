"""Explicit local dry-run check, separate from the metadata inventory."""
import logging
from dash import html,dcc,Input,Output,State
from dash.exceptions import PreventUpdate
from analytics.materialization.registry import REGISTRY
from ..services.freshness import VIEWS
from ..services.queries import QueryBusy
from ..services.interactive_tables import num
from .common import notice
from .interactive_table import interactive_table
LOG=logging.getLogger(__name__)


def panel():
    return html.Details([html.Summary('Freshness & update detection'),html.P('Check one competition on demand. Reads and hashes local files; may take time. Does not download, reconstruct or execute analytics.',className='muted'),
        html.Div([html.Label(['Check',dcc.Dropdown(id='freshness-view',options=[dict(label=v,value=k) for k,v in VIEWS.items()],value='analytics',clearable=False,className='catalog-select')]),
        html.Label(['Competition edition',dcc.Dropdown(id='freshness-edition',options=[],placeholder='Select competition',className='catalog-select')]),
        html.Label(['Analytics job',dcc.Dropdown(id='freshness-job',options=[dict(label='All jobs (including RAPM)',value='ALL')]+[dict(label=k,value=k) for k,v in REGISTRY.items() if v.scope=='competition'],value='ALL',clearable=False,className='catalog-select')]),
        html.Button('Check local freshness',id='freshness-load',n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),
        html.P('For game input checks select All jobs. Run both checks before planning an update. Do not run external collection or reconstruction concurrently.',className='muted'),dcc.Loading(html.Div(id='freshness-result'),delay_show=180)],className='page-section')


def render(r,view,comp):
    rows=[]
    for row in r.rows:
        cells=[]
        for h,v in zip(r.headers,row):
            if h=='Game ID':cells.append(dcc.Link(str(v),href=f'/games/{comp}/{v}'))
            elif type(v) is int:cells.append(num(v,f'{v:,}'))
            else:cells.append(v)
        rows.append(cells)
    visible=[h for h in r.headers if 'SHA-256' not in h and h!='Current fingerprint']
    return html.Div([html.H3(VIEWS[view]),html.P('Competition '+str(comp)+' · Checked UTC: '+r.checked_utc,className='muted'),html.P(' · '.join(f'{k}: {v}' for k,v in sorted(r.counts.items())) or 'No matching games/jobs.'),html.P(r.note,className='muted'),interactive_table(r.headers,rows,'freshness-'+view,visible_headers=visible) if rows else notice('No entries','No completed games or matching jobs.')])


def register_freshness_callbacks(app,service,entities):
    @app.callback(Output('freshness-edition','options'),Input('freshness-edition','id'),Input('refresh-catalog','n_clicks'))
    def options(_id,_refresh):
        _,choices=entities.edition_choices()
        return [dict(label=l,value=v) for v,l in choices]
    @app.callback(Output('freshness-result','children'),Input('freshness-load','n_clicks'),State('freshness-view','value'),State('freshness-edition','value'),State('freshness-job','value'),prevent_initial_call=True)
    def load(clicks,view,edition,job):
        if not clicks:raise PreventUpdate
        try:return render(service.read(view,edition,job),view,edition)
        except (ValueError,QueryBusy,OSError) as exc:return notice('Freshness check unavailable',str(exc))
        except Exception:
            LOG.exception('Freshness check failed');return notice('Freshness check unavailable','Inspect the local server log and retry.')
