"""Multi-competition impact explorer, independent of single-edition rankings."""
import logging
from dash import Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from .single_rapm import cell
from ..services.multi_rapm import choices, window_choices, load, METRICS, TOP
from ..services.queries import QueryBusy
from .rapm_reliability import multi_panel,multi_columns,multi_cells
LOG=logging.getLogger(__name__)


def panel():
    def drop(part,options,value=None):return dcc.Dropdown(id='multi-rapm-'+part,options=options,value=value,clearable=False,className='catalog-select')
    def inp(part,value,minimum):return dcc.Input(id='multi-rapm-'+part,type='number',value=value,min=minimum,step=1,className='grid-input')
    return html.Section([html.H2('Multi-competition RAPM'),html.P('Retrospective ridge estimates across editions in a registered cohort. The primary window was selected by validation, not the final holdout. Positive defense is beneficial. Never compare coefficients across cohorts, windows or disconnected components as a common ranking.',className='muted'),html.Div([
        html.Label(['Cohort',drop('cohort',[])]),
        html.Label(['Training window',drop('window',[dict(label='Validation-selected (primary)',value='PRIMARY')],'PRIMARY')]),
        html.Label(['Rank by',drop('metric',[dict(label=v,value=k) for k,v in METRICS.items()],'rapm_net')]),
        html.Label(['Minimum model games',inp('games',5,0)]),html.Label(['Minimum possessions per role',inp('poss',100,0)]),
        html.Label(['Component ID (-1 = largest)',inp('component',-1,-1)]),
        html.Label(['Top N',drop('top',[dict(label=str(n),value=n) for n in TOP],50)]),
        html.Label(['Optional exact player ID (selects own component)',dcc.Input(id='multi-rapm-player',type='text',className='grid-input',debounce=True)]),
        html.Button('Load cohort ratings',id='multi-rapm-load',n_clicks=0,className='button',type='button')],className='catalog-controls lineup-controls'),html.P(id='multi-rapm-index-status',className='muted'),dcc.Loading(html.Div(id='multi-rapm-results'),delay_show=180)],className='page-section')


def render(entry,by,w,c,count,rows,names,diagnostics=None,metric='rapm_net'):
    m=by[w]
    out=[html.P('Verified registered manifests and CSV hashes · Source freshness NOT_CHECKED',className='muted'),html.P(' · '.join(str(entry['cohort'][k]) for k in ('gender','age','type','discipline','official'))),html.P(f"Cohort sample: {entry['competitions']} editions · {entry['games']:,} games · {entry['possessions']:,} possessions. Cutoff (exclusive): {entry['as_of_exclusive']}"),html.H4('Published training windows')]
    headers=['Window','Primary','First date','Last date','Games','Possessions','Players','Components','Largest component','Alpha','Weighted possessions','Effective weighted possessions']
    out.append(interactive_table(headers,[[k,'Yes' if v['selected_by_validation'] else 'No',v['train_first_date'],v['train_last_date'],cell(v['train_games'],0),cell(v['train_possessions'],0),cell(v['players'],0),cell(v['components'],0),cell(v['largest_component_players'],0),cell(v['alpha']),cell(v['weighted_train_possessions'],1),cell(v['effective_weighted_possessions'],1)] for k,v in by.items()],'multi-rapm-windows',visible_headers=headers[:10]))
    out.extend([html.H4(f'{w} · Component {c}'),html.P(f"{count:,} qualifying estimates in selected component · {len(rows):,} displayed · alpha {m['alpha']:g} · bootstrap repeats {m['bootstrap_repeats']}. Exposure thresholds are heuristics, not confidence guarantees.",className='muted')])
    if diagnostics is not None:out.append(multi_panel(entry,w,diagnostics))
    if not rows:return html.Div(out+[notice('No matching estimates','Choose a published component or lower thresholds; missing estimates are not zero.')])
    headers=['Rank','Player (catalog label)','Player ID','Games','Off possessions','Def possessions','Component players','Exposure flag',*METRICS.values()]
    visible=list(headers)
    if diagnostics is not None:
        headers+=multi_columns()
        if m['bootstrap_repeats']:
            role=metric.split('_')[1].upper()
            visible += [f'{role} {s}' for s in ('bootstrap support %','2.5%','97.5%')]
    data=[[cell(rank,0),names.get(r['player_id']) or 'Unknown player',str(r['player_id']),cell(r['games'],0),cell(r['off_possessions'],0),cell(r['def_possessions'],0),cell(r['component_players'],0),r['sample_flag'],*[cell(r[k]) for k in METRICS],*(multi_cells(r) if diagnostics is not None else [])] for rank,r in rows]
    out.append(html.P('Ranks use the full eligible component before Top N or exact player ID selection. Catalog names are labels only, not current team membership.',className='muted'))
    out.append(interactive_table(headers,data,'multi-rapm-ratings',visible_headers=visible))
    return html.Div(out)


def register_multi_rapm_callbacks(app,service,entities):
    @app.callback(Output('multi-rapm-cohort','options'),Output('multi-rapm-index-status','children'),Input('multi-rapm-cohort','id'))
    def index(_):
        try:
            opts=choices(service);return opts,f'{len(opts)} registered cohorts · Select one to verify its publication.'
        except (ValueError,OSError,QueryBusy) as exc:return [],str(exc)
        except Exception:
            LOG.exception('Multi-RAPM index failed');return [],'Index unavailable; inspect server log.'
    @app.callback(Output('multi-rapm-window','options'),Output('multi-rapm-window','value'),Input('multi-rapm-cohort','value'))
    def windows(cohort):
        default=[dict(label='Validation-selected (primary)',value='PRIMARY')]
        if not cohort:return default,'PRIMARY'
        try:return window_choices(service,cohort),'PRIMARY'
        except Exception:
            LOG.warning('Multi-RAPM window options unavailable',exc_info=True);return default,'PRIMARY'
    @app.callback(Output('multi-rapm-results','children'),Input('multi-rapm-load','n_clicks'),*[State('multi-rapm-'+k,'value') for k in ('cohort','window','metric','games','poss','component','top','player')],prevent_initial_call=True)
    def run(clicks,*args):
        if not clicks:raise PreventUpdate
        try:
            entry,by,w,c,count,rows,diagnostics=load(service,*args,reliability=True)
            names=entities.player_names([r['player_id'] for _,r in rows])
            return render(entry,by,w,c,count,rows,names,diagnostics,args[2])
        except (ValueError,OSError,QueryBusy) as exc:return notice('Multi-competition RAPM unavailable',str(exc))
        except Exception:
            LOG.exception('Multi-RAPM read failed');return notice('Multi-competition RAPM unavailable','Inspect local server log and retry.')
