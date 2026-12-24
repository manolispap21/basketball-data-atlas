"""Advanced team view: one verified game dataset, local split and chart presentation."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from ..services.team_trends import METHODS, SPLIT_METRICS, load_trends, splits
from ..services.grid_queries import TEAM_RATING_SOURCES
from ..services.queries import QueryBusy, QueryInputError
from ..services.team_profile import value, game_outcome
from ..charts.team_trends import trend_chart
from .competition_overview import table, game_link, team_link
from .common import notice
from .interactive_table import interactive_table, num

LOG=logging.getLogger(__name__)
LABELS=dict(zip(SPLIT_METRICS,('PTS/G','Opp PTS/G','Point diff/G','REB/G','AST/G','TOV/G','3PM/G','3PA/G','Opp 3PM/G','Opp 3PA/G','3P%','Opp 3P%','TS%','Opp TS%','eFG%','Opp eFG%','ORB%','Opp ORB%','FTM/FGA %','Opp FTM/FGA %','Estimated TOV%','Opp estimated TOV%','ORtg','DRtg','NetRtg','Pace')))
SAMPLES=(('box_games','Box GP'),('rating_games','Rating GP'),('rating_coverage_pct','Rating coverage %'),('pace_games','Pace GP'),('estimated_games','Estimated possession GP'),('off_possessions','Off possessions'),('def_possessions','Def possessions'),('fg3_attempts','3PA total'),('opp_fg3_attempts','Opp 3PA total'),('fg3_attempted_known_games','3PA known GP'),('opp_fg3_attempted_known_games','Opp 3PA known GP'))


def panel(row):
    comp,org=row.ids
    def key(n): return {'type':'team-trends-'+n,'competition':comp,'organisation':org}
    return html.Section([html.H2('Advanced team statistics & trends'),
        html.P('Read published team-game rows, then calculate splits from totals using the existing metric formulas. Choose a method and load. Changes in method require a new verified read. No fallback between methods.',className='muted'),
        html.Div([html.Label(['Possession method',dcc.Dropdown(id=key('method'),value=METHODS[0],clearable=False,options=[{'label':TEAM_RATING_SOURCES[k][2],'value':k} for k in METHODS],className='catalog-select')]),html.Button('Load / refresh advanced stats',id=key('load'),n_clicks=0,className='button')],className='comparison-controls'),
        dcc.Loading(html.Div([dcc.Store(id=key('data')),html.Div(id=key('status'),role='status')]),delay_show=180),
        html.Div(id=key('content'))],className='page-section team-trends')


def fmt(k,v):
    return value(v,decimals=0 if k.endswith(('_games','_attempts')) else 1,percent=k.endswith('_pct'),signed=k in ('net_rating','point_diff_per_game'))


def render(comp,rows,method,theme):
    source,_,label=TEAM_RATING_SOURCES[method]
    result=splits(rows,method)
    headers=('Metric','All','Wins','Losses')
    sample_rows=[[title,*[fmt(k,result[g].get(k)) for g in ('All','Wins','Losses')]] for k,title in SAMPLES]
    metrics=[[LABELS[k],*[fmt(k,result[g].get(k)) for g in ('All','Wins','Losses')]] for k in SPLIT_METRICS]
    unknown=result['All']['box_games']-result['All']['wins']-result['All']['losses']
    fields=((source+'_ortg','ORtg'),(source+'_drtg','DRtg'),(source+'_net_rating','NetRtg'),(source+'_pace','Pace'),(source+'_possessions','Off poss.'),(source+'_opp_possessions','Def poss.'),('fg3_pct','3P%'),('opp_fg3_pct','Opp 3P%'),('efg_pct','eFG%'),('opp_efg_pct','Opp eFG%'),('estimated_tov_pct','Est. TOV%'),('estimated_opponent_tov_pct','Opp est. TOV%'),('oreb_pct','ORB%'),('opp_oreb_pct','Opp ORB%'),('ft_made_rate_pct','FTM/FGA %'),('opp_ft_made_rate_pct','Opp FTM/FGA %'))
    game_rows=[[str(r.get('game_date_time') or '—'),team_link(comp,r.get('opp_organisation_id'),r.get('opp_team_name') or 'Unknown opponent'),game_link(comp,r['game_id']),game_outcome(r),num(r.get('points'),f"{value(r.get('points'))} – {value(r.get('opp_points'))}"),*[num(r.get(k),value(r.get(k),decimals=1,percent=k.endswith('_pct'),signed=k.endswith('_net_rating'))) for k,_ in fields]] for r in rows]
    def graph(metric): return dcc.Graph(figure=trend_chart(rows,method,metric,theme),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-team-'+metric,'scale':2}},style={'minWidth':0})
    return html.Div([html.H3('Wins vs losses · '+label),html.P(f'All includes {unknown} game(s) without a classified W/L, if any. Counts are eligible published games, not the full schedule. Rating coverage is relative to the box games in each split. The selected job may have a different game sample from other jobs. Box rates use complete inputs within each split; missing inputs produce unavailable values. Ratings use matched positive possession pairs; pace requires known game duration. Four Factors TOV% uses estimated possessions regardless of the selected rating method.',className='muted'),table(headers,sample_rows+metrics),html.H3('Performance trends'),html.P('Trailing 3 published games: possession-weighted NetRtg, using eligible games in each window (sample in hover). Missing game-level values are gaps, not zeros. Games without a known date follow published query order.',className='muted'),graph('ratings'),graph('shooting'),graph('points'),html.Details([html.Summary('Advanced game log'),interactive_table(('Date','Opponent','Game','W/L','Score',*[h for _,h in fields]),game_rows,'team-advanced-games')])])


def register_team_trends_callbacks(app,queries):
    def key(n): return {'type':'team-trends-'+n,'competition':MATCH,'organisation':MATCH}
    @app.callback(Output(key('data'),'data'),Output(key('status'),'children'),Input(key('load'),'n_clicks'),Input(key('method'),'value'),State(key('load'),'id'),prevent_initial_call=True)
    def load(clicks,method,identity):
        if not clicks: raise PreventUpdate
        try:
            data=load_trends(queries,identity['competition'],identity['organisation'],method)
            status=html.P(f"{TEAM_RATING_SOURCES[method][2]} · {len(data['rows'])} games. {data['message']} Reload after dataset updates.",className='muted')
            return data,status
        except (ValueError,QueryBusy) as exc: return None,notice('Advanced statistics unavailable',str(exc))
        except Exception:
            LOG.exception('Advanced team read failed');return None,notice('Advanced statistics unavailable','Inspect the local server log and retry.')
    @app.callback(Output(key('content'),'children'),Input(key('data'),'data'),Input(key('method'),'value'),Input('theme-choice','value'),State(key('load'),'id'))
    def show(data,method,theme,identity):
        if not data or data.get('method')!=method or (data.get('competition'),data.get('organisation'))!=(identity['competition'],identity['organisation']): return None
        if not data['rows']: return notice('No verified games','Check the publication and coverage message above. No missing value is replaced with zero.')
        try: return render(data['competition'],data['rows'],method,theme)
        except Exception:
            LOG.exception('Advanced team rendering failed');return notice('Advanced statistics unavailable','Inspect the local server log and reload.')
