"""Community AG Grid for complete, bounded profile and overview datasets."""
import re
from dash import MATCH, Input, Output, State, dcc, html
try:
    import dash_ag_grid as dag
except ImportError:
    dag = None
from ..services.interactive_tables import MAX_TABLE_ROWS, NumericCell, num
from ..services.queries import QueryInputError

LINK = re.compile(r'^/(?:competitions/[1-9][0-9]*|teams/[1-9][0-9]*/[1-9][0-9]*|players/[1-9][0-9]*/[1-9][0-9]*/[1-9][0-9]*|games/[1-9][0-9]*/[1-9][0-9]*)$')

def grid_data(headers, rows):
    if len(rows) > MAX_TABLE_ROWS:
        raise QueryInputError('Complete table exceeds the row limit; no partial display.')
    if any(len(r) != len(headers) for r in rows):
        raise ValueError('Table row/column mismatch')
    columns = []
    result = []
    for i, h in enumerate(headers):
        field = f'c{i}'
        numeric = any(isinstance(r[i], NumericCell) for r in rows)
        columns.append(dict(field=field, headerName=h, minWidth=90, width=145 if numeric else 180,
                            sortable=True, resizable=True, cellDataType=False,
                            filter='agNumberColumnFilter' if numeric else 'agTextColumnFilter',
                            filterParams={'maxNumConditions': 2 if numeric else 5, 'defaultJoinOperator': 'AND'},
                            cellRenderer='BdaProfileCell',
                            headerTooltip=('Filters use unrounded numeric values; minutes use decimal minutes; score/shooting cells use points/makes.' if numeric else h),
                            tooltipValueGetter={'function': 'bdaProfileLabel(params)'}))
    for row in rows:
        record = {'_labels':{}, '_links':{}}
        for i, v in enumerate(row):
            field = f'c{i}'
            if isinstance(v, NumericCell):
                raw, label = v.raw, v.label
            elif isinstance(v, dcc.Link):
                label = str(v.children); raw = label
                if LINK.fullmatch(v.href or ''):
                    record['_links'][field] = v.href
            else:
                label = '—' if v is None or v == '' else str(v)
                raw = None if label == '—' else label
            record[field] = raw
            record['_labels'][field] = label
        result.append(record)
    return columns, result


def interactive_table(headers, rows, key, *, visible_headers=None):
    if dag is None:
        return html.P('Install requirements-dashboard.txt to enable interactive tables.',className='notice')
    columns, data = grid_data(headers, rows)
    visible = [c['field'] for c in columns if visible_headers is None or c['headerName'] in visible_headers]
    if visible_headers is not None:
        for c in columns: c['hide'] = c['field'] not in visible
    def ident(part): return {'type':'profile-grid-'+part,'key':key}
    return html.Div([
        html.P(f'{len(data):,} rows · Click headers to sort (Shift for multiple columns). Use column filters for search or numeric ranges. Sorting and filters cover all loaded rows, not just the current page. Score/made-attempted columns sort by points/makes; MIN filters use decimal minutes.',className='muted'),
        html.Details([html.Summary('Visible columns'),dcc.Checklist(id=ident('columns'),options=[{'label':c['headerName'],'value':c['field']} for c in columns],value=visible,className='profile-grid-columns')]),
        dag.AgGrid(id=ident('table'),columnDefs=columns,rowData=data,rowModelType='clientSide',enableEnterpriseModules=False,
                   className='ag-theme-alpine bda-grid',defaultColDef={'sortable':True,'resizable':True},
                   dashGridOptions={'pagination':True,'paginationPageSize':50,'paginationPageSizeSelector':[25,50,100], 'animateRows':False,'tooltipShowDelay':350},
                   style={'height':f'{min(560, max(180, 95+35*len(data)))}px','width':'100%'})],className='profile-interactive-table')


def register_interactive_callbacks(app):
    if dag is None: return
    def ident(part): return {'type':'profile-grid-'+part,'key':MATCH}
    app.clientside_callback('''function(visible, defs) {
        if (!defs || !Array.isArray(visible)) return window.dash_clientside.no_update;
        return defs.map(c => Object.assign({}, c, {hide: !visible.includes(c.field)}));
    }''',Output(ident('table'),'columnDefs'),Input(ident('columns'),'value'),State(ident('table'),'columnDefs'),prevent_initial_call=True)
