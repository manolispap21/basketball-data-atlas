"""Opt-in comparison of two to four exact published entity-edition profiles."""
import logging
from dash import Input,Output,State,ctx,dcc,html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.comparisons import groups,metrics,options,merge_options,request,load
from ..services.queries import QueryBusy,QueryInputError
from ..charts.comparisons import comparison
LOG=logging.getLogger(__name__)


def dropdown(id,options,**kw):return dcc.Dropdown(id=id,options=options,className='catalog-select',**kw)
def opts(items):return [dict(label=l,value=v) for l,v in items]
def cell(v,unit=''):return num(v,'—' if v is None else f'{v:.2f}{unit}')


def panel():
    from .impact_profiles import compare_panel
    gs=groups('players'); ms=metrics('players',gs[0])
    return html.Section([html.H2('Player & team comparisons'),html.P('Compare two to four exact player-team-edition entries or team-edition entries. Search one name, select it, then search another; selected entries stay in the list. Comparisons across editions are descriptive, not adjusted for competition strength.',className='muted'),
        html.Div([html.Label(['Entity type',dropdown('compare-kind',opts([('Players','players'),('Teams','teams')]),value='players',clearable=False)]),html.Label(['Search name or ID',dcc.Input(id='compare-search',type='text',maxLength=160,className='catalog-input')]),html.Button('Search',id='compare-search-button',n_clicks=0,type='button',className='button button-secondary')],className='catalog-controls'),html.P(id='compare-search-status',className='muted'),
        html.Label(['Selected entries (2–4)',dropdown('compare-selected',[],multi=True,placeholder='Search and choose entries')]),
        html.Div([html.Label(['Metric family',dropdown('compare-group',opts([(g,g) for g in gs]),value=gs[0],clearable=False)]),html.Label(['Chart metric',dropdown('compare-chart-metric',opts([(m.label,k) for k,m in ms.items()]),value=next(iter(ms)),clearable=False)]),html.Button('Compare',id='compare-load',n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),
        dcc.Loading(html.Div(id='compare-results',children=html.P('Choose entries and compare.',className='muted')),delay_show=180),compare_panel()],className='page-section')


def render(rows,q):
    ms=metrics(q.kind,q.group)
    names=[f'{i+1}. {r["name"]}' for i,r in enumerate(rows)]
    data=[[m.label,*[cell(r['values'][k]['value'],m.unit) for r in rows]] for k,m in ms.items()]
    samples=[]
    for k,m in ms.items():
        samples.append([m.label,'Sample GP',*[cell(r['values'][k]['games']) for r in rows]])
        for i,(_,label) in enumerate(m.samples):samples.append([m.label,label,*[cell(r['values'][k]['samples'][i][1]) for r in rows]])
    context=[html.Li([dcc.Link(f'{i+1}. {r["label"]}',href=r['path']),f' · {r["status"]} · Published GP: '+str(r['games'] if r['games'] is not None else '—'),html.P(r['coverage'],className='muted')]) for i,r in enumerate(rows)]
    return html.Div([html.H3(q.group),html.Ol(context),html.P('Same published metric definition for every entry. Different competition environments and sample sizes may affect values. A blank is unavailable, not zero. No overall winner or combined score.',className='muted'),
        interactive_table(['Metric',*names],data,'compare-values'),dcc.Store(id='compare-data',data=dict(rows=rows,kind=q.kind,group=q.group,metric=q.chart_metric)),dcc.Graph(id='compare-figure',figure=comparison(rows,q.chart_metric,ms[q.chart_metric],'dark'),config={'displaylogo':False}),
        html.Details([html.Summary('Sample sizes, definitions & publication receipts'),interactive_table(['Metric','Exposure',*names],samples,'compare-samples'),html.Ul([html.Li(f'{i+1}. {r["receipt"] or "No verified receipt"}') for i,r in enumerate(rows)]),html.Ul([html.Li(x) for x in dict.fromkeys(m.note for m in ms.values() if m.note)])])])


def register_comparison_callbacks(app,service,entities):
    @app.callback(Output('compare-selected','options'),Output('compare-selected','value'),Output('compare-search-status','children'),Input('compare-kind','value'),Input('compare-search-button','n_clicks'),State('compare-search','value'),State('compare-selected','options'),State('compare-selected','value'))
    def search(kind,clicks,text,old,selected):
        if ctx.triggered_id!='compare-search-button':return [],[],'Search for the first entry.'
        if not isinstance(text,str) or not text.strip():return old or [],selected or [],'Enter a name or ID.'
        try:
            p=entities.search(text.strip(),kind=kind)
            return merge_options(old,selected,options(p.entries)),selected or [],f'{p.total} indexed matches; showing first {len(p.entries)} plus selected entries. Refine the name or edition if needed.' if p.total else p.message
        except ValueError as exc:return old or [],selected or [],str(exc)
    @app.callback(Output('compare-group','options'),Output('compare-group','value'),Input('compare-kind','value'))
    def family(kind):
        gs=groups(kind);return opts([(g,g) for g in gs]),gs[0] if gs else None
    @app.callback(Output('compare-chart-metric','options'),Output('compare-chart-metric','value'),Input('compare-kind','value'),Input('compare-group','value'))
    def metric(kind,group):
        ms=metrics(kind,group);return opts([(m.label,k) for k,m in ms.items()]),next(iter(ms),None)
    @app.callback(Output('compare-results','children'),Input('compare-load','n_clicks'),State('compare-kind','value'),State('compare-selected','value'),State('compare-group','value'),State('compare-chart-metric','value'),prevent_initial_call=True)
    def run(clicks,*args):
        if not clicks:raise PreventUpdate
        try:
            q=request(*args);return render(load(service,q,entities),q)
        except (ValueError,QueryBusy) as exc:return notice('Comparison unavailable',str(exc))
        except Exception:
            LOG.exception('Comparison failed');return notice('Comparison unavailable','Query failed; see local server log and retry.')
    @app.callback(Output('compare-figure','figure'),Input('theme-choice','value'),Input('compare-chart-metric','value'),Input('compare-data','data'))
    def chart(theme,key,data):
        if not data:raise PreventUpdate
        ms=metrics(data['kind'],data['group']);key=key if key in ms else data['metric']
        return comparison(data['rows'],key,ms[key],theme)
