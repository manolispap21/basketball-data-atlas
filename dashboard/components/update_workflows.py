"""Explicit workflow selection, durable local history and safe-boundary stop."""
import logging
from datetime import date, timedelta
from dash import html,dcc,Input,Output,State,ctx,no_update
from dash.exceptions import PreventUpdate
from .common import notice
from ..services.update_workflows import WORKFLOWS,ACTIVE,MAX_UPDATE_DAYS,DATE_SCOPES,request_from_ui,date_request
from ..services.queries import QueryBusy
LOG=logging.getLogger(__name__)


def panel():
    return html.Section([html.H2('Update workflows & execution history'),
        html.Div(id='workflow-mode'),
        html.H3('Update data by date'),
        html.P('Refresh relevant previously known competition editions by default; new competitions are only added if explicitly selected. For a first date-based import, choose Include newly discovered competitions. Collect missing completed games through today, rebuild affected analytics and publish the catalog.',className='muted'),
        html.Div([
            html.Label(['From (inclusive)',dcc.DatePickerSingle(id='date-update-from',date=None,
                min_date_allowed=date.today()-timedelta(days=MAX_UPDATE_DAYS-1),
                max_date_allowed=date.today(),display_format='DD/MM/YYYY',placeholder='Select date')]),
            html.Label(['Competition scope',dcc.Dropdown(id='date-update-scope',options=[dict(label=v,value=k) for k,v in DATE_SCOPES.items()],value='existing',clearable=False,className='catalog-select')]),
            html.Button('Update data',id='date-update-start',n_clicks=0,type='button',disabled=True,className='button button-primary'),
        ],className='catalog-controls'),
        html.P('Already collected games are reused. The date limits collection, not the analytics history. RAPM refits remain separate. Do not run other data-writing commands during an update.',className='muted'),
        html.Div(id='workflow-feedback',role='status'),
        html.H3('Advanced workflows'),
        html.P('Starting with no data? Select Import competition by ID below, enter a completed FIBA competition edition ID, confirm and run. The local dataset and analytics state are initialized automatically.',className='muted'),
        html.Div([html.Label(['Workflow',dcc.Dropdown(id='workflow-kind',optionHeight=62,options=[dict(label=v[0],value=k) for k,v in WORKFLOWS.items() if k != 'date_update'],value='update',clearable=False,className='catalog-select')]),
            html.Label(['Competition edition',dcc.Dropdown(id='workflow-edition',options=[],placeholder='Select competition',className='catalog-select')]),
            html.Label(['FIBA competition edition ID',dcc.Input(id='workflow-import-id',type='text',placeholder='e.g. 208927')],id='workflow-import-field',hidden=True),
            html.Label(['Completed game ID',dcc.Input(id='workflow-game',type='text',placeholder='Game ID')],id='workflow-game-field',hidden=True),
            dcc.Checklist(id='workflow-retry',options=[dict(label='Retry failed analytics with unchanged inputs',value='retry')],value=[]),
            html.Div(id='workflow-plan',className='muted'),
            dcc.Checklist(id='workflow-confirm',options=[dict(label='I confirm the selected scope and authorize local writes and any listed FIBA requests.',value='confirm')],value=[]),
            html.Button('Run selected workflow',id='workflow-start',n_clicks=0,type='button',disabled=True,className='button')],className='catalog-controls lineup-controls'),
        html.H3('Execution history'),html.P('Progress is stage-based; collection also reports games examined. Stop is cooperative, not immediate. A running worker can continue after closing this page or the dashboard server.',className='muted'),
        html.Div([dcc.Dropdown(id='workflow-selected',options=[],placeholder='Select a run to inspect or stop',className='catalog-select'),
            html.Button('Request safe stop',id='workflow-stop',n_clicks=0,type='button',disabled=True,className='button button-secondary')],className='catalog-controls'),
        dcc.Interval(id='workflow-poll',interval=3000,n_intervals=0),html.Div(id='workflow-detail',role='status')],className='page-section')


def render_detail(r,log):
    total=len(r['stages']);done=r['completed'];stage=r.get('stage')
    scope=(f"{r['start_date']} → {r['end_date']} · {DATE_SCOPES.get(r.get('date_scope'),'Scope not recorded')}" if r.get('workflow')=='date_update' else f"Competition {r['competition'] or 'ALL'}")
    return html.Div([html.H4(f"{r['status']} · {r['workflow']} · {scope}"),
        html.P(f"Run {r['id']} · Created {r['created']} · Updated {r['updated']}",className='muted'),
        html.Progress(value=done,max=total,style={'width':'100%'}),html.P(f'{done}/{total} stages complete'+(f' · Current/last stage: {stage}' if stage else '')),
        html.P(f"Known competitions: {r['competition_known']} · New competition IDs ignored: {r.get('competition_new_ignored',0)}") if 'competition_known' in r else None,
        html.Progress(value=r.get('competition_done',0),max=r['competition_total'],style={'width':'100%'}) if r.get('competition_total') else None,
        html.P(f"Competitions examined: {r.get('competition_done',0)}/{r['competition_total']} · Updated: {r.get('competition_updated',0)} · Failed: {r.get('competition_failed',0)}") if r.get('competition_total') else None,
        html.P(f"Competition {r['current_competition']} · {r.get('date_phase','')}") if r.get('current_competition') else None,
        html.P(f"Games examined: {r['game_done']}/{r['game_total']}") if r.get('game_total') else None,
        html.P(r['message']),
        dcc.Link('Browse updated games',href='/games',className='button button-secondary') if r.get('workflow') in ('date_update','import_competition') and r['status'] in ('SUCCEEDED','COMPLETED_WITH_WARNINGS') else None,
        html.Ul([html.Li(x) for x in r.get('warnings',[])]) if r.get('warnings') else None,
        html.P('Full local log: dashboard_updates/'+r['id']+'/execution.log (relative to dataset root)',className='muted'),
        html.Pre(log or 'No output yet.',style={'whiteSpace':'pre-wrap','overflowWrap':'anywhere','maxHeight':'420px','overflowY':'auto','fontSize':'12px'})])


def register_workflow_callbacks(app,service,entities):
    app.clientside_callback("""function(kind){
        return [kind !== 'refresh_game', kind === 'catalog' || kind === 'import_competition', kind !== 'import_competition'];
    }""", Output('workflow-game-field','hidden'), Output('workflow-edition','disabled'), Output('workflow-import-field','hidden'), Input('workflow-kind','value'))

    @app.callback(Output('workflow-edition','options'),Input('workflow-edition','id'),Input('refresh-catalog','n_clicks'))
    def editions(_id,_refresh):
        _,choices=entities.edition_choices();return [dict(label=l,value=v) for v,l in choices]

    @app.callback(Output('workflow-plan','children'),Output('workflow-confirm','value'),Input('workflow-kind','value'),Input('workflow-edition','value'),Input('workflow-import-id','value'),Input('workflow-game','value'),Input('workflow-retry','value'))
    def preview(kind,edition,import_id,game,retry):
        try:
            if kind=='import_competition':
                edition=import_id
            if kind != 'catalog' and not edition:
                return 'Choose a competition to review this workflow.', []
            r=request_from_ui(kind,edition,game,retry==['retry'])
            return f"Scope: {r.competition or 'global catalog'}"+(f' / game {r.game}' if r.game else '')+' · Stages: '+' → '.join(r.stages)+(' · Retry failed jobs' if r.retry_failed else '')+'. Reconstruction rebuilds the entire selected competition; RAPM is explicit only.',[]
        except (ValueError,TypeError) as exc:return str(exc),[]

    @app.callback(Output('workflow-selected','value'),Output('workflow-feedback','children'),Output('workflow-confirm','value',allow_duplicate=True),Input('workflow-start','n_clicks'),Input('workflow-stop','n_clicks'),Input('date-update-start','n_clicks'),State('date-update-from','date'),State('date-update-scope','value'),State('workflow-kind','value'),State('workflow-edition','value'),State('workflow-import-id','value'),State('workflow-game','value'),State('workflow-retry','value'),State('workflow-confirm','value'),State('workflow-selected','value'),prevent_initial_call=True)
    def action(start,stop,date_click,from_date,date_scope,kind,edition,import_id,game,retry,confirmed,selected):
        try:
            if ctx.triggered_id=='date-update-start' and date_click:
                rid=service.start(date_request(from_date,date_scope),True)
                return rid,'Date update launched. Follow execution history below.',[]
            if ctx.triggered_id=='workflow-start' and start:
                rid=service.start(request_from_ui(kind,import_id if kind=='import_competition' else edition,game,retry==['retry']),confirmed==['confirm'])
                return rid,'Worker launched. Follow execution history below.',[]
            if ctx.triggered_id=='workflow-stop' and stop:
                return no_update,service.stop(selected),no_update
            raise PreventUpdate
        except (ValueError,QueryBusy,OSError) as exc:return no_update,notice('Workflow request rejected',str(exc)),[]
        except PreventUpdate:raise
        except Exception:
            LOG.exception('Workflow action failed');return no_update,notice('Workflow request failed','Inspect local server log.'),[]

    @app.callback(Output('workflow-selected','options'),Output('workflow-detail','children'),Output('workflow-start','disabled'),Output('workflow-stop','disabled'),Output('workflow-mode','children'),Output('date-update-start','disabled'),Input('workflow-poll','n_intervals'),Input('workflow-selected','value'),Input('workflow-confirm','value'),Input('date-update-from','date'),Input('date-update-scope','value'))
    def poll(_tick,selected,confirmed,from_date,date_scope):
        mode='Updates enabled (local writes permitted).' if service.enabled else 'Read-only mode. Restart with --enable-updates to run or stop workflows.'
        try:
            history=service.history();active=any(r['status'] in ACTIVE for r in history)
            try:
                date_request(from_date,date_scope)
                date_disabled=not service.enabled or active
            except (ValueError,TypeError):
                date_disabled=True
            options=[dict(label=f"{r['created'][:19]} UTC · {r['workflow']} · {r['competition'] or 'ALL'} · {r['status']}",value=r['id']) for r in history]
            rid=selected or (history[0]['id'] if history else None)
            if not rid:return options,notice('No executions','No local workflow history yet.'),not service.enabled or active or confirmed!=['confirm'],True,mode,date_disabled
            r,log=service.detail(rid)
            return options,render_detail(r,log),not service.enabled or active or confirmed!=['confirm'],not (service.enabled and selected and r['status'] in ACTIVE),mode,date_disabled
        except (OSError,ValueError,TypeError,KeyError) as exc:return [],notice('Execution history unavailable',str(exc)),True,True,mode,True
