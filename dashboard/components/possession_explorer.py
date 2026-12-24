"""Lazy possession profiles and published possession log."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.possession_explorer import load, SAMPLES, DIMENSIONS, selected
from ..services.queries import QueryBusy
from ..services.team_profile import value
from ..charts.possession_explorer import distribution, METRICS

LOG=logging.getLogger(__name__)


def key(part,comp,org,game):return dict(type='possession-explorer-'+part,competition=comp,organisation=org,game=game)


def panel(row):
    comp=row.ids[0];org=row.ids[1] if row.kind=='teams' else 0;game=row.ids[1] if row.kind=='games' else 0
    def k(part):return key(part,comp,org,game)
    def dropdown(part,opts,default):return dcc.Dropdown(id=k(part),value=default,options=[dict(label=l,value=v) for v,l in opts.items()],clearable=False,className='catalog-select')
    if dag is None:return notice('Possession analytics unavailable','Install requirements-dashboard.txt.')
    return html.Details([html.Summary('Possession analytics'),html.P('Offense (OFF) and defense (DEF) are separate views of the same possessions. Supported excludes empty tails; conservative is a narrower sample, not the strict ratings sample. PPP is points per possession; scoring percentage means possessions with at least one allocated point. Technical points outside possessions are not included.',className='muted'),html.Div([html.Label(['Sample',dropdown('sample',SAMPLES,'supported')]),html.Label(['Breakdown',dropdown('dimension',DIMENSIONS,'TOTAL')]),html.Button('Load / refresh possessions',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),dcc.Loading(html.Div(id=k('content')),delay_show=180),dcc.Store(id=k('chart-data')),html.Div([html.Label(['Chart metric',dropdown('metric',METRICS,'ppp')]),html.Div(id=k('chart'))],style={'display':'none'} if not org and not game else {})],className='page-section grid-glossary lineup-explorer')


def cell(r,k,d=0,pct=False):
    v=r.get(k);return num(v,value(v,decimals=d,percent=pct))


FIELDS=[('GP','represented_games',0),('Possessions','possessions',0),('Points','points',0),('PPP','ppp',3),('Share %','share_pct',1),('Scoring %','floor_pct',1),('Empty %','empty_pct',1),('Sec/poss','seconds_per_possession',1),('TOV/100','turnovers_per100',1),('Scoring possessions','scoring_possessions',0),('Points/scoring poss','points_per_scoring_possession',2),('Seconds','seconds',0),('FGA','fga',0),('FTA','fta',0),('TOV','turnovers',0),('OREB','oreb',0)]


def profile_table(rows,comp,prefix):
    h=['Team','Direction','Bucket'];out=[]
    for r in rows:out.append([dcc.Link(str(r.get('team_code') or r['organisation_id']),href=f"/teams/{comp}/{r['organisation_id']}"),r['direction'],r['bucket']]+[cell(r,k,d,k.endswith('_pct')) for _,k,d in FIELDS])
    return interactive_table(h+[h0 for h0,_,_ in FIELDS],out,prefix,visible_headers=h+[x[0] for x in FIELDS[:9]])


def event_table(rows,comp,prefix):
    h=['Possession #','Period','Offense','Defense','Points','Duration (s)','FGA','FTA','TOV','OREB','End reason','Origin','Start reason','Confidence','Empty tail','Supported','Conservative']
    out=[]
    for r in rows:
        links=[dcc.Link(str(r.get(code) or r[idkey]),href=f'/teams/{comp}/{r[idkey]}') for code,idkey in [('team_code','organisation_id'),('opponent_team_code','opponent_organisation_id')]]
        out.append([cell(r,'possession_id'),cell(r,'period_number'),*links,*[cell(r,k) for k in ('points','duration_seconds','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds')],r['end_reason'],r['origin'],r['start_reason'],r['confidence'],*['Yes' if r[k] else 'No' for k in ('empty_tail','supported','conservative')]])
    return interactive_table(h,out,prefix,visible_headers=h[:12]+['Confidence'])


def render_quality(rows):
    if not rows:return notice('Quality unavailable','No verified diagnostic row.')
    r=rows[0];parts=[html.P(f"Eligible: {'Yes' if r['eligible'] else 'No'} · {r.get('reason') or 'Unknown reason'}")]
    if r['eligible']:
        parts.append(html.P(f"Candidate: {r['candidate_count']} · Supported: {r['supported_count']} · Conservative: {r['conservative_count']} · Technical points A / B outside possessions: {r['technical_points_a']} / {r['technical_points_b']}",className='muted'))
    return html.Div(parts,className='notice')


def register_possession_callbacks(app,queries):
    if dag is None:return
    def k(part):return key(part,MATCH,MATCH,MATCH)
    @app.callback(Output(k('content'),'children'),Output(k('chart-data'),'data'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('sample'),'value'),State(k('dimension'),'value'),prevent_initial_call=True)
    def display(clicks,identity,sample,dimension):
        if not clicks:raise PreventUpdate
        comp,org,game=(identity[n] for n in ('competition','organisation','game'))
        try:
            sections=load(queries,comp,org,game,sample,dimension);p=sections['profile'];prefix=f'poss-explorer-{comp}-{org}-{game}'
            out=[html.H4(f'{SAMPLES[sample]} · {DIMENSIONS[dimension]}'),html.P(p['message'],className='muted'),profile_table(p['rows'],comp,prefix+'-profile') if p['rows'] else notice('No verified profile rows','Missing, empty or no eligible possessions in the chosen sample.')]
            if game:
                q=sections['quality'];e=sections['events'];rs=[r for r in e['rows'] if selected(r,sample)]
                out += [html.H4('Possession quality'),html.P(q['message'],className='muted'),render_quality(q['rows']),html.H4('Possession log'),html.P(f"{len(rs)} / {len(e['rows'])} verified candidate rows in selected sample. Period filter and numeric possession # preserve published identity. No start/end clock or lineup attribution is published in this table. {e['message']}",className='muted'),event_table(rs,comp,prefix+'-events') if rs else notice('No verified possession events','No rows in the selected sample.')]
            return html.Div(out),dict(identity=identity,rows=p['rows'],dimension=dimension) if (org or game) and p['rows'] else None
        except (ValueError,QueryBusy) as exc:return notice('Possession analytics unavailable',str(exc)),None
        except Exception:
            LOG.exception('Possession explorer failed');return notice('Possession analytics unavailable','Inspect the local server log and reload.'),None
    @app.callback(Output(k('chart'),'children'),Input(k('chart-data'),'data'),Input(k('metric'),'value'),Input('theme-choice','value'),State(k('load'),'id'))
    def chart(data,metric,theme,identity):
        if not data or data.get('identity')!=identity or metric not in METRICS:return None
        return dcc.Graph(figure=distribution(data['rows'],data['dimension'],metric,theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-possession-profile','scale':2}})
