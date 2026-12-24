"""Explicit, read-only chart and CSV actions tied to the active grid request."""
import logging
from dash import MATCH, Input, Output, State, dcc, html, no_update
from ..services.grid_queries import SPECS
from ..services.grid_outputs import chart_selection, export_selection, csv_content, numeric_fields, EXPORT_LIMIT, CHART_LIMIT
from ..services.queries import QueryInputError, QueryBusy
from ..metric_display import metric_display, coverage_message
from ..charts.ranking import ranking_figure

LOG = logging.getLogger(__name__)


def output_panel(dataset, identity):
    def key(name): return {'type':name, **identity}
    return html.Section([
        html.H2('Charts & exports'),
        html.P(f'Charts rank up to {CHART_LIMIT} matching rows by the selected metric (highest first). CSV exports all matching rows in grid sort order, up to {EXPORT_LIMIT:,}. Both use the latest requested filters and reverify the loaded publication. Refresh after changing filters.', className='muted'),
        html.Div([
            html.Div([html.Label('Chart metric'), dcc.Dropdown(id=key('output-metric'),options=[{'label':metric_display(dataset,f).name,'value':f} for f in numeric_fields(dataset)],value=SPECS[dataset].default_sort,clearable=False,className='output-select')],className='output-field'),
            html.Button('Generate / refresh chart',id=key('output-chart-button'),n_clicks=0,type='button',className='button button-secondary'),
            html.Button('Export filtered CSV',id=key('output-csv-button'),n_clicks=0,type='button',className='button button-secondary'),
        ],className='output-controls'),
        html.P('CSV uses original field names and values (including IDs), blank cells for null, and publication metadata. Formula-like text is escaped for spreadsheet safety.',className='muted'),
        dcc.Download(id=key('output-download')),
        html.P(id=key('output-export-status'),role='status',className='grid-status'),
        dcc.Loading(html.Div([dcc.Store(id=key('output-chart-data')),html.P(id=key('output-chart-status'),role='status',className='grid-status'),html.Div(id=key('output-chart-view'))]),delay_show=180),
    ],className='grid-output-panel')


def _error(exc):
    if isinstance(exc, (QueryInputError, QueryBusy)):
        return str(exc)
    LOG.exception('Grid output failed')
    return 'Output unavailable; see local server log and reload to retry.'


def register_output_callbacks(app,service,entities=None):
    pattern={'dataset':MATCH,'competition':MATCH,'revision':MATCH}
    def key(name): return {'type':name, **pattern}
    @app.callback(Output(key('output-chart-data'),'data'),Output(key('output-chart-status'),'children'),
                  Input(key('output-chart-button'),'n_clicks'),State(key('output-metric'),'value'),
                  State(key('analytics-grid'),'getRowsRequest'),State(key('analytics-grid-receipt'),'data'),
                  State(key('analytics-grid'),'id'),prevent_initial_call=True)
    def chart(clicks,metric,request,receipt,identity):
        if not clicks: return no_update,no_update
        try:
            d,c=identity['dataset'],identity['competition']
            result=chart_selection(service,d,c,request,receipt,metric)
            message=f'Chart snapshot: competition {c}; {len(result.rows)} '+('of more' if result.has_more else 'matching numeric rows')+'. '+coverage_message({'AVAILABLE':1} if result.coverage[0]['availability']=='AVAILABLE' else {'EMPTY':1},result.source_freshness,result.coverage)
            rows=result.rows
            if d=='lineups' and entities is not None and rows:
                meta,rows=entities.lineup_labels(c,rows)
                message += f' Names: catalog {meta.created_utc or meta.state}; not live verified.'
            return {'metric':metric,'rows':rows,'dataset':d,'competition':c},message
        except Exception as exc:
            return None,_error(exc)

    @app.callback(Output(key('output-chart-view'),'children'),Input(key('output-chart-data'),'data'),Input('theme-choice','value'))
    def view(data,theme):
        if not data: return None
        try:
            fig=ranking_figure(data['dataset'],data['metric'],data['rows'],theme,data.get('competition'))
            return dcc.Graph(figure=fig,config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-ranking','scale':2}},style={'minWidth':0})
        except Exception as exc:
            return html.P(_error(exc),role='alert')

    @app.callback(Output(key('output-download'),'data'),Output(key('output-export-status'),'children'),
                  Input(key('output-csv-button'),'n_clicks'),State(key('analytics-grid'),'getRowsRequest'),
                  State(key('analytics-grid-receipt'),'data'),State(key('analytics-grid'),'id'),prevent_initial_call=True)
    def export(clicks,request,receipt,identity):
        if not clicks: return no_update,no_update
        try:
            d,c=identity['dataset'],identity['competition']
            result=export_selection(service,d,c,request,receipt)
            if not result.rows: return no_update,'No matching rows; no CSV exported.'
            return {'content':csv_content(d,c,result),'filename':f'bda-{d}-{c}.csv','type':'text/csv;charset=utf-8'},f'CSV prepared: {len(result.rows):,} matching rows. Source freshness: {result.source_freshness}.'
        except Exception as exc:
            return no_update,_error(exc)
