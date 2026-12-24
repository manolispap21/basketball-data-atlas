"""Opponent box profiles, tactical samples and team shot distributions."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from ..services.team_opponents import VIEWS, opponent_page, tactical_display
from ..services.queries import QueryBusy, QueryInputError
from ..services.team_profile import value
from .competition_overview import table, team_link, positive_id
from .team_profile import player_link
from .common import notice
from .interactive_table import interactive_table, num
from ..services.interactive_tables import CompleteRead

LOG=logging.getLogger(__name__)


def panel(row):
    comp,org=row.ids
    def key(n): return {'type':'team-opponents-'+n,'competition':comp,'organisation':org}
    return html.Section([html.H2('Opponent & tactical analysis'),
        html.P('Published opponent box, tactical and shot profiles. Select a view and load. Shared court time is not a defensive matchup assignment.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id=key('view'),value='position_group',clearable=False,options=[{'label':v,'value':k} for k,v in VIEWS.items()],className='catalog-select')]),html.Button('Load / reload opponent analysis',id=key('reload'),n_clicks=0,className='button')],className='competition-controls'),
        dcc.Loading(html.Div(id=key('content')),delay_show=180)],className='page-section team-opponents')


def v(r,k,d=0): return value(r.get(k),decimals=d,percent=k.endswith('_pct'),signed=k in ('plus_minus','net_rating'))

def fields(r,cols): return [num(r.get(k),v(r,k,d)) for _,k,d in cols]

def render(comp,view,page,token,message):
    head=[html.P(message,className='muted',role='status')]
    if not token or not page.rows: return html.Div(head+[notice('No verified rows for this view','Check coverage. Missing data are not zero statistics.')])
    rows=page.rows
    if view.startswith('position_'):
        cols=(('Represented GP','games',0),('Covered GP','opponent_box_games',0),('Represented %','represented_game_pct',1),('Player-games','player_games',0),('Player seconds','seconds_played',0),('PTS total','points',0),('PTS / covered GP','points_per_covered_game',1),('PTS / represented GP','points_per_represented_game',1),('REB / covered GP','reb_total_per_covered_game',1),('AST / covered GP','assists_per_covered_game',1),('TOV / covered GP','turnovers_per_covered_game',1))
        note='Declared positions, not inferred roles or matchups. Covered GP = games with opponent played box rows; represented GP = games with a player in this bucket. Keep UNKNOWN separate. Do not combine declared and grouped levels.'
        data=[[v(r,'position_bucket'),*fields(r,cols),*shooting(r)] for r in rows]
        headers=('Position',*[h for h,_,_ in cols],*SHOT_HEADERS)
    elif view=='players':
        cols=(('GP','games',0),('Player seconds','seconds_played',0),('PTS total','points',0),('PTS / GP','points_per_represented_game',1),('REB / GP','reb_total_per_represented_game',1),('AST / GP','assists_per_represented_game',1),('TOV / GP','turnovers_per_represented_game',1))
        data=[]
        for r in rows:
            org=positive_id(r.get('opponent_organisation_id')); name=' '.join(str(r[k]) for k in ('first_name','last_name') if r.get(k)) or f"Player {v(r,'player_id')}"
            data.append([player_link(comp,org,r.get('player_id'),name) if org else name,team_link(comp,org,r.get('opponent_team_code') or 'Unknown team'),*fields(r,cols),*shooting(r)])
        headers=('Opponent player','Team',*[h for h,_,_ in cols],*SHOT_HEADERS)
        note='Opponent player box production against this team; ordered by total points. GP is represented games for that player, not all games of the selected team. Not individual defensive attribution.'
    elif view.startswith('tactical_'):
        event=view=='tactical_event'
        cols=(('GP','games',0),)+((('Stint MIN','minutes',1),('PTS for','points_for',0),('PTS against','points_against',0),('+/-','plus_minus',0)) if event else (('Possession sample MIN','sample_minutes',1),('Off poss.','off_possessions',0),('Def poss.','def_possessions',0),('ORtg','ortg',1),('DRtg','drtg',1),('NetRtg','net_rating',1)))
        cols+=tuple((label,p+k,d) for p,prefix in (('off_','Off'),('def_','Opp')) for k,label,d in [('points',prefix+' event/poss. PTS',0),('fg2_made',prefix+' 2PM',0),('fg2_attempted',prefix+' 2PA',0),('fg2_pct',prefix+' 2P%',1),('fg3_made',prefix+' 3PM',0),('fg3_attempted',prefix+' 3PA',0),('fg3_pct',prefix+' 3P%',1),('ft_made',prefix+' FTM',0),('ft_attempted',prefix+' FTA',0),('ft_pct',prefix+' FT%',1)])
        labels={'declared_center':'Declared C','two_bigs':'Two bigs','three_guards':'Three guards'}
        data=[[labels.get(r['tactic'],r['tactic']),v(r,'state'),*fields(tactical_display(r),cols)] for r in rows]
        headers=('Tactic','State',*[h for h,_,_ in cols])
        note=('Event sample: stint time and score differential; shot events attributed to active lineups. No possession ratings.' if event else 'Supported full event-checked possessions only: ratings use the published offensive/defensive sample separately; possession sample minutes are not stint minutes. MIXED denotes a changing tactical state within a possession.')+' Declared C means C only; two bigs means at least two PF/C; three guards means at least three PG/SG/G. UNKNOWN is not NO. Each tactic overlaps the others; never sum across tactics. No causal inference.'
    else:
        cols=(('Represented GP','represented_games',0),('FGM','fgm',0),('FGA','fga',0),('PTS','points',0),('Attempt share %','attempt_share_pct',1),('FG%','fg_pct',1),('eFG%','efg_pct',1),('PTS / shot','points_per_shot',3),('Location %','location_pct',1),('Spatial coverage %','spatial_coverage_pct',1),('Mean est. distance (m)','mean_shot_distance_m_est',2))
        headers=('Source system','Bucket',*[h for h,_,_ in cols]);data=[[v(r,'statistic_system'),v(r,'bucket'),*fields(r,cols)] for r in rows]
        note='Field-goal attempts only (no free throws), from eligible play-by-play. Share denominator is within the source system and selected dimension, not the entire competition across systems. Represented GP is per bucket. Source zones are not geometric zones; distances are estimates. UNKNOWN buckets remain visible.'
    return html.Div(head+[html.P(note,className='muted'),interactive_table(headers,data,'team-opponents-'+view)])


SHOT_HEADERS=('2PM','2PA','2P%','3PM','3PA','3P%','FTM','FTA','FT%','eFG%','TS%')
def shooting(r):
    return [num(r.get(k),v(r,k,1 if k.endswith('_pct') else 0)) for k in ('fg2_made','fg2_attempted','fg2_pct','fg3_made','fg3_attempted','fg3_pct','ft_made','ft_attempted','ft_pct','efg_pct','ts_pct')]


def register_team_opponents_callbacks(app,queries):
    def key(n): return {'type':'team-opponents-'+n,'competition':MATCH,'organisation':MATCH}
    @app.callback(Output(key('content'),'children'),Input(key('view'),'value'),Input(key('reload'),'n_clicks'),State(key('view'),'id'),prevent_initial_call=True)
    def load(view,reload,identity):
        if not reload: return None
        comp,org=identity['competition'],identity['organisation']
        try:
            page,token,msg=opponent_page(CompleteRead(queries),comp,org,view)
            return render(comp,view,page,token,msg)
        except (ValueError,QueryBusy) as exc: return notice('View unavailable',str(exc))
        except Exception:
            LOG.exception('Opponent view failed');return notice('View unavailable','Inspect the local server log and reload.')
