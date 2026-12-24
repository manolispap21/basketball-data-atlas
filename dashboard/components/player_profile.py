"""Player edition profile and indexed career navigation."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from ..services.player_profile import VIEWS, player_page, minutes_seconds
from ..services.team_profile import value, game_outcome
from ..services.queries import QueryBusy, QueryInputError
from .competition_overview import table, team_link, game_link
from .common import notice, term
from .interactive_table import interactive_table, num
from ..services.interactive_tables import CompleteRead
from .team_profile import nv

LOG=logging.getLogger(__name__)
LABELS={'summary':'Player summary (box)','games':'Game log (box)','career':'Career entries (catalog)'}


def panel(row):
    comp,org,pid=row.ids
    def key(n): return {'type':'player-profile-'+n,'competition':comp,'organisation':org,'player':pid}
    return html.Section([
        html.H2('Player profile'),html.P('Statistics refer to this player, team and competition edition. Career entries use the exact FIBA player ID, without name matching.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id=key('view'),value='summary',clearable=False,options=[{'label':LABELS[v],'value':v} for v in VIEWS],className='catalog-select')]),html.Button('Reload view',id=key('reload'),n_clicks=0,type='button',className='button')],className='competition-controls'),
        dcc.Loading(html.Div(id=key('content')),delay_show=180)],className='page-section player-profile')


def render_summary(r):
    def v(k,d=0,p=False,s=False): return value(r.get(k),decimals=d,percent=p,signed=s)
    metrics=[('Listed GP',v('listed_games')),('Played GP',v('games_played')),('MIN/G',v('minutes_per_game',1)),('PTS/G',v('points_per_game',1)),('REB/G',v('reb_total_per_game',1)),('AST/G',v('assists_per_game',1)),('3P%',v('fg3_pct',1,True)),('TS%',v('ts_pct',1,True))]
    cards=html.Div([html.Div([html.Div(term(k),className='metric-label'),html.Strong(val,className='metric-value')],className='metric') for k,val in metrics],className='team-profile-metrics')
    rows=[[label,v(k,d,p,s)] for label,k,d,p,s in (
        ('DNP','dnp_games',0,False,False),('Unknown participation','unknown_games',0,False,False),('Games started','games_started',0,False,False),('Starter known GP','starter_known_games',0,False,False),
        ('STL/G','steals_per_game',1,False,False),('BLK/G','blocks_per_game',1,False,False),('TOV/G','turnovers_per_game',1,False,False),('PF/G','fouls_per_game',1,False,False),('+/− per game','plus_minus_per_game',1,False,True),('Efficiency/G','efficiency_per_game',1,False,False),('Game score/G','game_score_per_game',1,False,False),
        ('FG%','fg_pct',1,True,False),('2P%','fg2_pct',1,True,False),('FT%','ft_pct',1,True,False),('eFG%','efg_pct',1,True,False),('Points sample GP','points_games',0,False,False),('Minutes sample GP','seconds_played_games',0,False,False),('Plus/minus sample GP','plus_minus_games',0,False,False),('Team player-box coverage','team_player_box_coverage_pct',1,True,False))]
    for label,field in [('FG','fg'),('2P','fg2'),('3P','fg3'),('FT','ft')]:
        rows.append([label+' total made/attempted',f"{v(field+'_made')} / {v(field+'_attempted')}"])
    return html.Div([cards,table(('Metric','Value'),rows),html.P('Published box aggregates. Per-game denominators can vary; team coverage is not player-specific. DNP and unknown participation are distinct.',className='muted')])


def render_box(comp,view,page,token,message):
    body=[html.P(message,className='muted',role='status')]
    if not token or not page.rows: return html.Div(body+[notice('No verified rows for this player','Inspect coverage. Missing data are not zero statistics.')])
    if view=='summary': return html.Div(body+[render_summary(page.rows[0])])
    headers=('Date / time','Round','Opponent','Team result','Participation','Starter','MIN','PTS','REB','AST','STL','BLK','TOV','PF','2PM/A','3PM/A','FTM/A','TS%','+/−','EFF','Game')
    rows=[]
    for r in page.rows:
        played=r.get('participation')=='PLAYED'
        def v(k,**kw): return value(r.get(k),**kw) if played else '—'
        def n(k,**kw): return num(r.get(k) if played else None,v(k,**kw))
        def shots(k): return num(r.get(k+'_made') if played else None,f"{v(k+'_made')} / {v(k+'_attempted')}" if played else '—')
        starter='Yes' if r.get('is_starter') in (True,1) else 'No' if r.get('is_starter') in (False,0) else '—'
        rows.append([value(r.get('game_date_time')),value(r.get('round_name')),team_link(comp,r.get('opp_organisation_id'),r.get('opp_team_code') or 'Unknown team'),game_outcome(r),value(r.get('participation')),starter if played else '—',num(r['seconds_played']/60 if played and minutes_seconds(r.get('seconds_played')) != '—' else None,minutes_seconds(r.get('seconds_played')) if played else '—'),*[n(k) for k in ('points','reb_total','assists','steals','blocks','turnovers','fouls')],shots('fg2'),shots('fg3'),shots('ft'),n('ts_pct',decimals=1,percent=True),n('plus_minus',signed=True),n('efficiency'),game_link(comp,r.get('game_id'))])
    return html.Div(body+[html.P('Initially newest first. W/L is the team outcome, not individual impact. Non-PLAYED rows show participation without treating their reported values as played statistics.',className='muted'),interactive_table(headers,rows,'player-games')])


def render_career(status,entries,current):
    if status.created_utc is None: return notice('Catalog unavailable',status.message)
    rows=[]
    for r in entries:
        f=dict(r.fields);comp,org,pid=r.ids
        rows.append([dcc.Link(r.competition,href=f'/competitions/{comp}'),team_link(comp,org,f.get('team_name') or f.get('team_code') or 'Unknown team'),value(f.get('position')),nv(f,'jersey'),nv(f,'games_played'),dcc.Link('Current entry' if r.ids==current else r.title,href=r.path)])
    return html.Div([html.P(f'Catalog snapshot: {status.created_utc} · Source freshness: {status.freshness} · Live publication verification: NOT_PERFORMED',className='muted',role='status'),html.P('Exact FIBA player ID only; coverage is limited to indexed editions. No career totals, cross-provider matching or name-based merging.',className='muted'),interactive_table(('Competition','Team','Position','#','Indexed GP','Profile'),rows,'player-career') if rows else notice('No indexed entries','No exact player ID matches.')])


def register_player_callbacks(app,queries,entities):
    def key(n): return {'type':'player-profile-'+n,'competition':MATCH,'organisation':MATCH,'player':MATCH}
    @app.callback(Output(key('content'),'children'),Input(key('view'),'value'),Input(key('reload'),'n_clicks'),State(key('view'),'id'))
    def load(view,_reload,identity):
        comp,org,pid=identity['competition'],identity['organisation'],identity['player']
        try:
            if view=='career':
                status,rows,_=entities.player_career(pid,complete=True)
                return render_career(status,rows,(comp,org,pid))
            page,token,message=player_page(CompleteRead(queries) if view!='summary' else queries,comp,org,pid,view)
            return render_box(comp,view,page,token,message)
        except (ValueError,QueryBusy) as exc: return notice('View unavailable',str(exc))
        except Exception:
            LOG.exception('Player profile failed');return notice('View unavailable','Inspect the local server log; reload to retry.')
