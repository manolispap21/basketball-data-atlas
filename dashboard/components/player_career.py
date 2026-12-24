"""Career development comparisons using complete edition rows and explicit filters."""
import logging
from dash import MATCH, Input, Output, State, ctx, dcc, html
from dash.exceptions import PreventUpdate
from ..player_display import PLAYER_VIEWS, PLAYER_NOTES
from ..services.player_career import FACETS, BASIC, context, load, metrics
from ..services.queries import QueryBusy
from ..services.team_profile import value
from ..charts.player_career import career_chart
from .interactive_table import interactive_table, num
from .competition_overview import team_link
from .common import notice

LOG=logging.getLogger(__name__)


def panel(row,catalog):
    comp,org,pid=row.ids
    def key(n):return {'type':'player-career-'+n,'competition':comp,'organisation':org,'player':pid}
    try: status,rows=context(catalog,pid)
    except ValueError as exc:return notice('Career analytics unavailable',str(exc))
    if status.created_utc is None:return notice('Career analytics unavailable',status.message)
    view=next(iter(PLAYER_VIEWS))
    controls=[html.Label([k.title(),dcc.Dropdown(id=key(k),options=[{'label':v,'value':v} for v in sorted({r[k] for r in rows})],placeholder='All',clearable=True,className='catalog-select')]) for k in FACETS]
    choices={r['competition_id']:f"{r['season']} · {r['competition']} · {r['competition_id']}" for r in rows}
    return html.Section([html.H2('Career analytics & development'),html.P('Compare exact FIBA player-ID entries across competition editions. Different ages, competition types and opponents are not directly equivalent. No pooled career averages or inferred player age.',className='muted'),
        html.Div(controls+[html.Label(['Edition selection (optional)',dcc.Dropdown(id=key('editions'),options=[{'label':v,'value':k} for k,v in choices.items()],value=[],multi=True,className='catalog-select')]),html.Label(['Advanced rate family',dcc.Dropdown(id=key('view'),value=view,clearable=False,options=[{'label':v[0],'value':k} for k,v in PLAYER_VIEWS.items()],className='catalog-select')]),html.Button('Load / refresh career analytics',id=key('load'),n_clicks=0,type='button',className='button')],className='comparison-controls'),
        dcc.Loading(html.Div([dcc.Store(id=key('data')),html.Div(id=key('status'),role='status')]),delay_show=180),html.Div(id=key('content')),
        html.Div([html.Label(['Development metric',dcc.Dropdown(id=key('metric'),value='points_per_game',options=metric_options(view),clearable=False,className='catalog-select')]),html.Label(['Minimum matched GP (chart only)',dcc.Dropdown(id=key('min'),value=1,clearable=False,options=[{'label':str(i),'value':i} for i in (0,1,3,5,10,20)],className='catalog-select')])],className='comparison-controls'),html.Div(id=key('chart'))],className='page-section player-career-analytics')


def metric_options(view):return [{'label':label,'value':f} for f,label,_,_ in metrics(view)]


def render(data):
    rows=data['rows'];view=data['view'];rates=PLAYER_VIEWS[view][2]
    if not rows:return notice('No matching entries','Change career filters and reload. Missing data are not zeros.')
    headers=('Season','Competition','Team','Profile','Gender','Age group','Type','Position','Box status','Rate status','Listed GP','Played GP','Team box coverage',*[x for _,l,_ in BASIC for x in (l,l+' GP')],*[x for r in rates for x in (r.label,r.label+' GP',r.label+' exposure')])
    cells=[]
    for r in rows:
        def n(k,d=0,p=False,s=False):return num(r.get(k),value(r.get(k),decimals=d,percent=p,signed=s))
        c,o,p=(r[k] for k in ('competition_id','organisation_id','player_id'))
        cells.append([r['season'],dcc.Link(r['competition'],href=f'/competitions/{c}'),team_link(c,o,r['team']),dcc.Link(r['player'],href=f'/players/{c}/{o}/{p}'),r['gender'],r['age'],r['type'],r['position'],r['box_status'],r['rate_status'],n('listed_games'),n('games_played'),n('team_player_box_coverage_pct',1,True),*[x for f,_,g in BASIC for x in (n(f,1),n(g))],*[x for rate in rates for x in (n(rate.field,1,rate.formatter=='bdaPercent',rate.formatter=='bdaSignedDecimal'),n(rate.field+'_games'),n(rate.field+'_denominator',2))]])
    return html.Div([html.P(PLAYER_NOTES[view],className='muted'),html.P('One row per indexed player/team/edition. Box and advanced publication availability are separate. Team coverage is not individual coverage. Use the grid GP/exposure filters for the table; chart has separate controls.',className='muted'),interactive_table(headers,cells,'player-career-analytics'),html.H3('Development across editions'),html.P('Markers are grouped by catalog gender, age category and competition type. Season labels are not exact dates; no interpolation or competition-strength adjustment.',className='muted')])


def register_player_career_callbacks(app,service,catalog):
    def key(n):return {'type':'player-career-'+n,'competition':MATCH,'organisation':MATCH,'player':MATCH}
    @app.callback(Output(key('data'),'data'),Output(key('status'),'children'),Output(key('metric'),'options'),Output(key('metric'),'value'),Input(key('load'),'n_clicks'),Input(key('view'),'value'),*[Input(key(k),'value') for k in FACETS],Input(key('editions'),'value'),State(key('load'),'id'),prevent_initial_call=True)
    def read(clicks,view,*args):
        *values,editions,identity=args
        if view not in PLAYER_VIEWS:return None,notice('Invalid rate family','Select a valid view.'),[],None
        opts=metric_options(view);default='points_per_game'
        if not clicks or not isinstance(ctx.triggered_id,dict) or ctx.triggered_id.get('type')!='player-career-load':
            return None,html.P('Select scope and load career analytics.',className='muted'),opts,default
        try:
            d=load(service,catalog,identity['player'],view,dict(zip(FACETS,values)),editions)
            d['identity']=[identity[k] for k in ('competition','organisation','player')]
            return d,html.P(f"{d['selected']} / {d['indexed']} indexed entries · {d['message']}",className='muted'),opts,default
        except (ValueError,QueryBusy) as exc:return None,notice('Career analytics unavailable',str(exc)),opts,default
        except Exception:
            LOG.exception('Career analytics read failed');return None,notice('Career analytics unavailable','Inspect local server log and retry.'),opts,default
    def current(data,view,identity):return data and data.get('view')==view and data.get('identity')==[identity[k] for k in ('competition','organisation','player')]
    @app.callback(Output(key('content'),'children'),Input(key('data'),'data'),Input(key('view'),'value'),State(key('load'),'id'))
    def show(data,view,identity):
        return render(data) if current(data,view,identity) else None
    @app.callback(Output(key('chart'),'children'),Input(key('data'),'data'),Input(key('view'),'value'),Input(key('metric'),'value'),Input(key('min'),'value'),Input('theme-choice','value'),State(key('load'),'id'))
    def chart(data,view,metric,minimum,theme,identity):
        if not current(data,view,identity) or not data['rows'] or metric not in {m[0] for m in metrics(view)} or minimum not in (0,1,3,5,10,20):return None
        return dcc.Graph(figure=career_chart(data['rows'],view,metric,minimum,theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-player-career','scale':2}})
