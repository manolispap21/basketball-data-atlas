"""One compact, lazy, server-paged lineup explorer shared by three profile types."""
import logging
from dash import MATCH, Input, Output, State, dcc, html, no_update
from .common import notice
from .analytics_grid import dag
from ..services.grid_queries import BLOCK_SIZE, block_response, block_status
from ..services.entity_catalog import schedule_organisation_id
from ..services.lineup_explorer import METHODS, METHOD_NOTES, spec_from_config, lineup_query, validate_page
from ..services.queries import QueryBusy, QueryInputError

LOG=logging.getLogger(__name__)


def ident(part, scope, comp, org, game, revision=None):
    value={'type':'lineup-explorer-'+part,'scope':scope,'competition':comp,'organisation':org,'game':game}
    if revision is not None: value['revision']=revision
    return value


def panel(row, entities, *, matchup=False):
    scope=row.kind; comp=row.ids[0]; org=row.ids[1] if scope=='teams' else 0; game=row.ids[1] if scope=='games' else 0
    if matchup: scope='matchup_'+scope
    def k(part): return ident(part,scope,comp,org,game)
    if dag is None: return notice('Lineup explorer unavailable','Install requirements-dashboard.txt.')
    player_control=dcc.Input(id=k('players'),type='text',placeholder='Optional: comma-separated player IDs',maxLength=120,className='catalog-input')
    # Team pages offer that roster; game pages offer both teams' rosters, so a combination is picked, never typed.
    if org: orgs=(org,)
    elif row.kind=='games':
        fields=dict(row.fields); orgs=tuple(o for o in (schedule_organisation_id(fields.get('team_a_organisation_id')),schedule_organisation_id(fields.get('team_b_organisation_id'))) if o and o!=org)
    else: orgs=()
    if orgs:
        try:
            members=[]
            for team in orgs:
                _,roster,_=entities.team_members(comp,team,'players',complete=True)
                members.extend(roster)
            if members:
                multiple=len(orgs)>1
                def label(r):
                    code=dict(r.fields).get('team_code') if multiple else None
                    return f'{r.title} · {code} ({r.ids[-1]})' if code else f'{r.title} ({r.ids[-1]})'
                player_control=dcc.Dropdown(id=k('players'),options=[{'label':label(r),'value':r.ids[-1]} for r in members],value=[],multi=True,placeholder='Any combination' if not multiple else 'Any combination (pick players from one team)',className='catalog-select')
        except ValueError:
            pass  # IDs remain an exact, bounded fallback.
    return html.Details([html.Summary('Lineup matchups · five vs five' if matchup else 'Lineup combinations · pairs, trios, quads & fives'),
        html.P('Compare exact opposing fives; ratings are from the selected team perspective. Both sides can appear as separate rows. Do not sum mirror rows.' if matchup else 'Rank combinations of 2–5 players. The selected players can share the court with any other teammates. Choose a sample and load. Results are not causal player effects.',className='muted'),
        html.Div([
            html.Label(['Combination size',dcc.Dropdown(id=k('size'),options=[{'label':n,'value':i} for i,n in [(2,'Pairs (2)'),(3,'Trios (3)'),(4,'Quads (4)'),(5,'Fives (5)')]],value=5,clearable=False,disabled=matchup,className='catalog-select')]),
            html.Label(['Possession method',dcc.Dropdown(id=k('method'),options=[{'label':v,'value':m} for m,v in METHODS.items()],value='supported_full',clearable=False,className='catalog-select')]),
            html.Label(['Minimum minutes',dcc.Input(id=k('minutes'),type='number',min=0,max=100000,value=0 if game else 5,step=0.5,className='grid-input')]),
            html.Label(['Minimum possessions per side',dcc.Input(id=k('possessions'),type='number',min=0,max=1000000,value=0 if game else 10,step=1,className='grid-input')]),
            html.Label(['Exact combination (optional)',player_control]),
            html.Label(['Period (optional)',dcc.Input(id=k('period'),type='number',min=1,max=100,step=1,disabled=matchup or not bool(game),placeholder='All',className='grid-input')]),
            html.Button('Load / reload combinations',id=k('load'),n_clicks=0,className='button',type='button'),
        ],className='catalog-controls lineup-controls'),
        html.P('Select five players to restrict the own lineup. Matchups do not have a period-level table. To include stint-only rows, set minimum possessions to zero.' if matchup else 'Leave the exact selection empty to rank every combination. To include stint-only rows, set minimum possessions to zero. Game period numbers: 1–4, 5+ = overtime.',className='muted'),
        dcc.Loading(html.Div(id=k('host')),delay_show=180)],className='page-section grid-glossary lineup-explorer')


def columns_for(spec,method):
    columns=[]
    visible={'team_name','minutes','plus_minus','games','period_number',method+'_off_possessions',method+'_def_possessions',method+'_ortg',method+'_drtg',method+'_net_rating',method+'_games'}
    for c in spec.columns:
        if c.field=='players':
            columns.append(dict(field='lineup_names',headerName='Players (catalog)',width=390,minWidth=200,sortable=False,filter=False,tooltipField='lineup_names'))
        if c.field=='opponent_players':
            columns.append(dict(field='opponent_team_name',headerName='Opponent (catalog)',width=180,sortable=False,filter=False))
            columns.append(dict(field='opponent_lineup_names',headerName='Opponent players (catalog)',width=390,minWidth=200,sortable=False,filter=False,tooltipField='opponent_lineup_names'))
        numeric=c.kind in ('number','integer')
        fmt='bdaText' if not numeric else 'bdaInteger' if c.kind=='integer' else 'bdaDecimal'
        if c.field.endswith('_pct'): fmt='bdaPercent'
        if c.field.endswith('_fta_fga'): fmt='bdaThreeDecimals'
        if c.field in ('plus_minus','plus_minus_per40',method+'_net_rating'): fmt='bdaSignedDecimal'
        col=dict(field=c.field,headerName=c.label,headerTooltip=c.label,sortable=True,resizable=True,cellDataType=False,filter=False,width=210 if c.kind=='text' else 125,minWidth=80,valueFormatter={'function':fmt+'(params.value)'})
        if c.field not in visible: col['hide']=True
        if c.field==spec.default_sort: col['sort']='desc'
        if numeric: col.update(filter='agNumberColumnFilter',type='numericColumn',filterParams={'maxNumConditions':1,'filterOptions':['equals','notEqual','lessThan','lessThanOrEqual','greaterThan','greaterThanOrEqual','inRange','blank','notBlank'],'inRangeInclusive':True,'buttons':['apply','reset'],'closeOnApply':True})
        columns.append(col)
    return columns


def make_grid(identity, config):
    spec=spec_from_config(config)
    def k(part): return ident(part,identity['scope'],identity['competition'],identity['organisation'],identity['game'],identity['revision'])
    columns=columns_for(spec,config['method'])
    return html.Div([html.H3(spec.label),html.P(METHOD_NOTES[config['method']]+' Stint minutes and +/- are separate from possession ratings. Both offensive and defensive sample counts are shown. Combinations overlap; never sum across them. Catalog names are metadata only.',className='muted'),
        html.P(f"Minimum: {config['minutes']} minutes, {config['possessions']} offensive AND defensive possessions. Click NetRtg to rank efficiency, MIN for common playing time, or +/- for score differential. Lower DRtg is better.",className='muted'),
        dcc.Store(id=k('config'),data=config),dcc.Store(id=k('receipt')),
        html.Details([html.Summary('Visible columns'),dcc.Checklist(id=k('columns'),options=[{'label':c['headerName'],'value':c['field']} for c in columns],value=[c['field'] for c in columns if not c.get('hide')],className='profile-grid-columns')]),
        html.P('Loading rows…',id=k('status'),role='status',className='grid-status'),
        dag.AgGrid(id=k('grid'),columnDefs=columns,rowModelType='infinite',enableEnterpriseModules=False,className='ag-theme-alpine bda-grid',defaultColDef={'sortable':True,'resizable':True},dashGridOptions={'pagination':True,'paginationPageSize':BLOCK_SIZE,'paginationPageSizeSelector':False,'cacheBlockSize':BLOCK_SIZE,'maxBlocksInCache':2,'maxConcurrentDatasourceRequests':1,'infiniteInitialRowCount':1,'animateRows':False,'tooltipShowDelay':350},style={'height':'540px','width':'100%'})])


def register_lineup_callbacks(app,queries,entities):
    if dag is None: return
    def k(part): return ident(part,MATCH,MATCH,MATCH,MATCH)
    @app.callback(Output(k('host'),'children'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('size'),'value'),State(k('method'),'value'),State(k('minutes'),'value'),State(k('possessions'),'value'),State(k('players'),'value'),State(k('period'),'value'),prevent_initial_call=True)
    def load(clicks,identity,size,method,minutes,possessions,players,period):
        if not clicks: return no_update
        config=dict(scope=identity['scope'],org=identity['organisation'],game=identity['game'],size=size,method=method,minutes=minutes,possessions=possessions,players=players,period=period)
        try:
            return make_grid(dict(identity,revision=clicks),config)
        except (ValueError,TypeError) as exc: return notice('Invalid lineup selection',str(exc))
    def r(part): return ident(part,MATCH,MATCH,MATCH,MATCH,MATCH)
    @app.callback(Output(r('grid'),'getRowsResponse'),Output(r('status'),'children'),Output(r('receipt'),'data'),Input(r('grid'),'getRowsRequest'),State(r('grid'),'id'),State(r('config'),'data'),State(r('receipt'),'data'))
    def rows(request,identity,config,previous):
        if request is None: return no_update,no_update,no_update
        empty={'rowData':[],'rowCount':0}
        try:
            if not isinstance(config,dict) or any(config.get(k)!=identity[v] for k,v in [('scope','scope'),('org','organisation'),('game','game')]): raise QueryInputError('Lineup scope changed; reload.')
            q=lineup_query(identity['competition'],config,request)
            page=queries.page(q); token=validate_page(page,q)
            if previous is not None and token!=previous: return empty,'Publication changed or is no longer available. Reload the view; previously loaded blocks may be stale.',previous
            response=block_response(page);message=block_status(page)
            if token and page.rows:
                status,response['rowData']=entities.lineup_labels(identity['competition'],page.rows)
                message+=f' Names: catalog {status.created_utc or status.state}; not live verified.'
            return response,message,token
        except (ValueError,QueryBusy) as exc: return empty,str(exc)+' Reload to retry.',previous
        except Exception:
            LOG.exception('Lineup explorer failed');return empty,'Lineup query unavailable. See server log and reload.',previous
    app.clientside_callback('''function(visible, defs) {
        if (!defs || !Array.isArray(visible)) return window.dash_clientside.no_update;
        return defs.map(c => Object.assign({},c,{hide: !visible.includes(c.field)}));
    }''',Output(r('grid'),'columnDefs'),Input(r('columns'),'value'),State(r('grid'),'columnDefs'),prevent_initial_call=True)
