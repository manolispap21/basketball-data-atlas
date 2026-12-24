"""Community AG Grid preview. Scope changes replace the grid and its block cache."""
import importlib.util
import logging
from dash import MATCH, Input, Output, State, dcc, html, no_update
from ..services.grid_queries import BLOCK_SIZE, SPECS, block_response, block_status, check_receipt, competition_id, grid_query
from ..services.queries import QueryBusy, QueryInputError
from ..metric_display import metric_display, TABLE_NOTES
from .grid_outputs import output_panel, register_output_callbacks

LOG=logging.getLogger(__name__)
# Register component assets before Dash constructs its initial index.
if importlib.util.find_spec('dash_ag_grid') is not None:
    import dash_ag_grid as dag
else:
    dag = None


def preview(comp=None):
    if dag is None:
        return html.Div('Install requirements-dashboard.txt to enable interactive tables.', className='notice')
    return html.Section([
        html.H2('Interactive statistics preview'),
        html.P('Select a table, then load. The competition ID is prefilled from the catalog.' if comp is not None else 'Select a competition ID and table, then load. Browse Competitions to find an ID by name.', className='muted'),
        html.Div([
            html.Label(['Competition ID',dcc.Input(id='grid-competition',type='text',value=str(comp) if comp is not None else '208853',readOnly=comp is not None,className='grid-input')]),
            html.Div([html.Span('Table'),dcc.Dropdown(id='grid-dataset',options=[{'label':s.label,'value':k} for k,s in SPECS.items()],value='players',clearable=False,className='output-select')],className='grid-choice',style={'flex':'1 1 320px','minWidth':0}),
            html.Button('Load / reload table',id='grid-apply',n_clicks=0,className='button button-secondary',type='button'),
        ],className='grid-controls'),
        html.P('Click headers to sort; Shift-click for multiple columns. Numeric filters apply across all rows and use original values. Reload after data updates.',className='muted'),
        html.Div(id='grid-host',children=html.P('Choose Load / reload table to start.',className='muted')),
    ],className='page-section')


def make_grid(dataset,comp,revision):
    spec=SPECS[dataset]
    identity={'dataset':dataset,'competition':comp,'revision':revision}
    columns=[]
    for col in spec.columns:
        numeric=col.kind in ('number','integer')
        metric=metric_display(dataset,col.field)
        definition={'field':col.field,'headerName':col.label,'headerTooltip':metric.tooltip,
                    'sortable':True,'resizable':True,'minWidth':75,'width':metric.width,'filter':False,
                    'cellDataType':False, 'valueFormatter':{'function':f'{metric.formatter}(params.value)'},
                    'tooltipField':col.field,'useValueFormatterForExport':False}
        if numeric:
            definition.update(filter='agNumberColumnFilter',type='numericColumn',
                filterParams={'maxNumConditions':1,'filterOptions':['equals','notEqual','lessThan','lessThanOrEqual','greaterThan','greaterThanOrEqual','inRange','blank','notBlank'],
                              'inRangeInclusive':True,'buttons':['apply','reset'],'closeOnApply':True})
        if col.field==spec.default_sort: definition['sort']='desc'
        if col.kind=='key': definition['hide']=True
        if dataset=='lineups' and col.field=='players':
            columns.append(dict(field='lineup_names',headerName='Players (catalog)',headerTooltip='Names from the catalog snapshot; unresolved identities retain their IDs. Not a live verified roster.',width=450,minWidth=200,sortable=False,filter=False,tooltipField='lineup_names'))
            definition['hide']=True
        columns.append(definition)
    return html.Div([
        html.H2(f'{spec.label} · Competition {comp}'),
        html.P(TABLE_NOTES[dataset]+(' Player names are display-only catalog metadata; sorting and exports retain original IDs.' if dataset=='lineups' else ''),className='muted grid-method-note'),
        html.Details([html.Summary('Metric definitions & display conventions'),
            html.P('— = missing or undefined value; 0 = recorded zero. Percent filters use the 0–100 scale. Display rounding does not change sorting, filtering or stored values. Availability is reported separately from individual metric values.'),
            html.Dl([item for col in spec.columns if col.kind != 'key' for item in (html.Dt(col.label), html.Dd(metric_display(dataset,col.field).tooltip))])],className='grid-glossary'),
        dcc.Store(id={'type':'analytics-grid-receipt',**identity}),
        html.P('Loading rows…',id={'type':'analytics-grid-status',**identity},role='status',className='grid-status'),
        dag.AgGrid(id={'type':'analytics-grid',**identity},columnDefs=columns,
            rowModelType='infinite',enableEnterpriseModules=False,className='ag-theme-alpine bda-grid',
            defaultColDef={'sortable':True,'resizable':True},
            dashGridOptions={'pagination':True,'paginationPageSize':BLOCK_SIZE,'paginationPageSizeSelector':False,
                             'cacheBlockSize':BLOCK_SIZE,'maxBlocksInCache':2,'maxConcurrentDatasourceRequests':1,
                             'infiniteInitialRowCount':1,'animateRows':False,'suppressFieldDotNotation':True,
                             'tooltipShowDelay':350,'tooltipHideDelay':12000,'enableBrowserTooltips':False},
            style={'height':'540px','width':'100%'})],className='grid-panel')


def register_grid_callbacks(app,service,entities=None):
    register_output_callbacks(app,service,entities)
    @app.callback(Output('grid-host','children'),Input('grid-apply','n_clicks'),
                  State('grid-competition','value'),State('grid-dataset','value'),prevent_initial_call=True)
    def load(clicks,comp,dataset):
        if not clicks: return no_update
        try:
            comp=competition_id(comp)
            if not isinstance(dataset,str) or dataset not in SPECS: raise QueryInputError('Unsupported table.')
            return [make_grid(dataset,comp,clicks), output_panel(dataset,{'dataset':dataset,'competition':comp,'revision':clicks})]
        except QueryInputError as exc:
            return html.P(str(exc),role='alert',className='notice')

    pattern={'dataset':MATCH,'competition':MATCH,'revision':MATCH}
    @app.callback(Output({'type':'analytics-grid',**pattern},'getRowsResponse'),
                  Output({'type':'analytics-grid-status',**pattern},'children'),
                  Output({'type':'analytics-grid-receipt',**pattern},'data'),
                  Input({'type':'analytics-grid',**pattern},'getRowsRequest'),
                  State({'type':'analytics-grid',**pattern},'id'),
                  State({'type':'analytics-grid-receipt',**pattern},'data'))
    def rows(request,identity,receipt):
        if request is None: return no_update,no_update,no_update
        try:
            query=grid_query(identity['dataset'],identity['competition'],request)
            page=service.page(query)
            consistent, current = check_receipt(page, receipt)
            if not consistent:
                return {'rowData':[],'rowCount':0},'Publication changed or is no longer available. Reload the table; previously displayed blocks may be stale.',receipt
            response=block_response(page)
            message=block_status(page)
            if identity['dataset']=='lineups' and entities is not None and page.rows:
                meta,response['rowData']=entities.lineup_labels(identity['competition'],page.rows)
                message += f" Names: catalog {meta.created_utc or meta.state}; not live verified."
            return response,message,current
        except QueryBusy:
            return {'rowData':[],'rowCount':0},'Data busy or update in progress. No results loaded. Reload to retry.',no_update
        except QueryInputError as exc:
            return {'rowData':[],'rowCount':0},f'Invalid request: {exc} Reload to retry.',no_update
        except Exception:
            LOG.exception('Grid query failed')
            return {'rowData':[],'rowCount':0},'Query unavailable or failed. No results loaded; see local server log and reload to retry.',no_update
