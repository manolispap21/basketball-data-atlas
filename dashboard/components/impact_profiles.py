"""One combined, lazy impact view for profiles and the existing Compare page."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table
from ..services.interactive_tables import num
from ..services.impact_profiles import load, common_model, model_duplicates, METHOD
from ..services.single_rapm import METRICS, number
from ..services.player_impact import PRODUCTION
from ..services.queries import QueryBusy, QueryInputError
LOG=logging.getLogger(__name__)


def key(part,comp,org,player):return dict(type='combined-impact-'+part,competition=comp,organisation=org,player=player)


def panel(row):
    def k(p):return key(p,*row.ids)
    return html.Details([html.Summary('Combined player impact profile'),
        html.P('RAPM/APM, team ON/OFF and observed individual production in one view. Distinct samples, no combined score.',className='muted'),
        html.Button('Load impact profile',id=k('load'),n_clicks=0,type='button',className='button'),
        dcc.Loading(html.Div(id=k('results')),delay_show=180)],className='page-section grid-glossary')


def compare_panel():
    return html.Details([html.Summary('Compare player impact'),
        html.P('Use the selected 2–4 player entries above. Supported-full ON/OFF and observed production; RAPM/APM for each edition. No cross-model ranking.',className='muted'),
        html.Button('Compare selected player impact',id='combined-impact-compare-load',n_clicks=0,type='button',className='button'),
        dcc.Loading(html.Div(id='combined-impact-compare-results'),delay_show=180)],className='grid-glossary')


def cell(v,dec=2,signed=False):
    return num(v,format(v,('+' if signed else '')+f'.{dec}f') if number(v) else '—')


def table(rows,names,fields,k):
    data=[]
    for label,source,field,dec,signed in fields:
        data.append([label,*[cell(r[source].get(field),dec,signed) for r in rows]])
    return interactive_table(['Metric',*names],data,k)


def render(rows,k):
    names=[f'{i+1}. {r["name"]}' for i,r in enumerate(rows)]
    context=[]
    for i,r in enumerate(rows):
        rapm=r['rapm'];m=r['model'];scope='No player model estimate'
        if rapm:scope=f"Edition {r['ids'][0]} · component {rapm['component_id']} · alpha {m['alpha']:g} · {m['games']} model games · {m['possessions']:,} model possessions · {rapm['sample_flag']}"
        context.append(html.Li([dcc.Link(f'{i+1}. {r["name"]} · {r["edition"]} · {r["team"]}',href=r['path']),html.P(scope,className='muted'),html.P(' · '.join(source+': '+st['state'] for source,st in r['sources'].items()),className='muted')]))
    rapm_fields=[(label,'rapm',field,2,True) for field,label in METRICS.items()]
    rapm_fields.extend((label,'rapm',field,0,False) for label,field in [('Model player GP','games'),('Model off possessions','off_possessions'),('Model def possessions','def_possessions')])
    uncertain=[]
    for role in ('net','off','def'):
        for suffix,label in [('bootstrap_p025','2.5%'),('bootstrap_p975','97.5%'),('loo_max_abs_shift','LOGO max shift')]:
            uncertain.append((f'{role.upper()} {label}','rapm',f'rapm_{role}_{suffix}',2,suffix!='loo_max_abs_shift'))
    uncertain.extend([('Valid bootstrap draws','rapm','bootstrap_valid_draws',0,False),('Model bootstrap repetitions','model','bootstrap_reps',0,False),('Valid LOGO fits','rapm','loo_valid_fits',0,False),('Model GP','model','games',0,False)])
    onoff=[('ON−OFF NetRtg','onoff',METHOD+'_net_rating_diff',2,True)]
    for state in ('on','off'):
        p=state+'_'+METHOD+'_'
        onoff.extend((state.upper()+' '+label,'onoff',p+field,2,field=='net_rating') for label,field in [('ORtg','ortg'),('DRtg','drtg'),('NetRtg','net_rating')])
        onoff.extend((state.upper()+' '+label,'onoff',field,dec,signed) for label,field,dec,signed in [('minutes',state+'_minutes',1,False),('+/-',state+'_plus_minus',0,True),('off possessions',p+'off_possessions',0,False),('def possessions',p+'def_possessions',0,False)])
    onoff.extend((label,'onoff',field,dec,False) for label,field,dec in [('Both rating GP',METHOD+'_both_rating_games',0),('Known time %','known_time_pct',1),('Off classified %',METHOD+'_off_classified_pct',1),('Def classified %',METHOD+'_def_classified_pct',1)])
    production=[(label,'production',field,2,False) for field,label in PRODUCTION.items()]
    samples=[]
    for field,label in PRODUCTION.items():
        samples.extend((label+' '+s,'production',field+'_'+key,dec,False) for s,key,dec in [('numerator','numerator',1),('denominator','denominator',1),('sample GP','games',0),('positive exposure GP','positive_exposure_games',0)])
    warning=[]
    if len(rows)>1 and not common_model(rows):warning.append(notice('Different or unavailable RAPM models','Estimates shown for context only; different editions or disconnected components are not a common ranking.'))
    if model_duplicates(rows):warning.append(notice('Repeated model estimate','The same player-edition RAPM is repeated for different team entries. ON/OFF and observed rates remain team-specific.'))
    coverage=[html.Li([html.Strong(f'{i+1}. {r["name"]} — {source}: {s["state"]}'),html.P(s['coverage'],className='muted'),html.P('Receipt: '+(s['receipt'] or '—'),className='muted')]) for i,r in enumerate(rows) for source,s in r['sources'].items()]
    return html.Div([html.Ol(context),*warning,
        html.H4('Model impact · player / edition'),html.P('Points per 100 model possessions. Positive defensive RAPM/APM is favorable; Net = offensive + defensive. No ranking or causal interpretation. Low exposure is not a reliable estimate.',className='muted'),table(rows,names,rapm_fields,k+'-rapm'),
        html.Details([html.Summary('Bootstrap uncertainty & leave-one-game-out stability'),html.P('RAPM percentile intervals only. Blank means not published or insufficient valid fits; LOGO is maximum absolute shift.',className='muted'),table(rows,names,uncertain,k+'-uncertainty')]),
        html.H4('Team ON/OFF · player / team / edition'),html.P('Supported-full possession sample; mixed and unknown possessions excluded. DRtg is points allowed (lower is better). Minutes and +/- refer to stints, not the rating sample. ON/OFF is descriptive, not individual causation.',className='muted'),table(rows,names,onoff,k+'-onoff'),
        html.H4('Observed individual production · player / team / edition'),html.P('Actual supported-full event-checked possessions, not box-score minutes prorating. Production per 100 uses the mean of offensive and defensive exposure, except steals per 100 defensive possessions. No assumption of the same sample as RAPM or ON/OFF.',className='muted'),table(rows,names,production,k+'-production'),
        html.Details([html.Summary('Observed sample denominators & publication coverage'),table(rows,names,samples,k+'-samples'),html.Ul(coverage)]),
        html.P(['For multi-competition estimates and full model diagnostics, open ',dcc.Link('RAPM',href='/rapm'),'.'],className='muted')])


def register_combined_impact_callbacks(app,service,entities):
    def k(p):return key(p,MATCH,MATCH,MATCH)
    def run(paths,table_key,profile=False):
        try:return render(load(service,entities,paths,profile=profile),table_key)
        except (ValueError,QueryBusy) as exc:return notice('Impact unavailable',str(exc))
        except Exception:
            LOG.exception('Combined impact failed');return notice('Impact unavailable','Inspect local server log and retry.')
    @app.callback(Output(k('results'),'children'),Input(k('load'),'n_clicks'),State(k('load'),'id'),prevent_initial_call=True)
    def player(clicks,identity):
        if not clicks:raise PreventUpdate
        suffix='/'.join(str(identity[x]) for x in ('competition','organisation','player'))
        return run(['/players/'+suffix],'combined-impact-'+suffix.replace('/','-'),True)
    @app.callback(Output('combined-impact-compare-results','children'),Input('combined-impact-compare-load','n_clicks'),State('compare-kind','value'),State('compare-selected','value'),prevent_initial_call=True)
    def compare(clicks,kind,paths):
        if not clicks:raise PreventUpdate
        if kind!='players':return notice('Select players','Impact comparison requires player entries.')
        return run(paths,'combined-impact-compare')
