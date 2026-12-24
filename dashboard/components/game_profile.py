"""Game center: published box scores and verified quarter/OT results."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from ..services.game_profile import load_game
from ..services.queries import QueryBusy, QueryInputError
from ..services.team_profile import value
from ..services.player_profile import minutes_seconds
from .interactive_table import interactive_table, num
from .competition_overview import table, team_link
from .common import notice

LOG=logging.getLogger(__name__)
TEAM_STATS=(('FG','fg'),('2P','fg2'),('3P','fg3'),('FT','ft'))
COUNTS=(('ORB','reb_offensive'),('DRB','reb_defensive'),('REB','reb_total'),('AST','assists'),('STL','steals'),('BLK','blocks'),('TOV','turnovers'),('PF','fouls'),('FD','fouls_drawn'))
EXTRA=(('Bench points','bench_points'),('Fast break points','fast_break_points'),('Points in paint','points_in_paint'),('Second chance points','second_chance_points'),('Points off turnovers','points_off_turnovers'))


def panel(row):
    comp,game=row.ids
    def key(n):return {'type':'game-profile-'+n,'competition':comp,'game':game}
    return html.Section([html.H2('Game center — box scores'),
        html.P('Verified materialized box-score rows for this exact game. Catalog schedule metadata above is not a verified score. Play-by-play and reconstruction analytics are separate views.',className='muted'),
        html.Button('Reload game box scores',id=key('reload'),n_clicks=0,type='button',className='button'),
        dcc.Loading(html.Div(id=key('content')),delay_show=180)],className='page-section game-profile')


def team_name(r):return r.get('team_name') or r.get('team_code') or ('Team '+r['team_side'])


def shots(r,k):return f"{value(r.get(k+'_made'))} / {value(r.get(k+'_attempted'))}"


def scoreline(comp, teams):
    if not teams:return notice('No verified final score','A scheduled game or missing box score is not a 0–0 result.')
    a,b=sorted(teams,key=lambda r:r['team_side'])
    return html.Div([html.Div([team_link(comp,a['organisation_id'],team_name(a)),html.Strong(value(a['points']),className='game-score-number')],className='game-score-side'),
        html.Span('–',className='game-score-separator'),html.Div([team_link(comp,b['organisation_id'],team_name(b)),html.Strong(value(b['points']),className='game-score-number')],className='game-score-side'),
        html.P('Published final score · '+value(a.get('game_date_time'))+' · '+value(a.get('round_name'))+' · '+value(a.get('game_minutes'))+' game minutes',className='muted game-score-note')],className='game-scoreline')


def period_table(teams, periods):
    if not periods:return notice('Period scores unavailable','No verified complete period sequence for this game.')
    ps=sorted({r['period_number'] for r in periods}); idx={(r['team_side'],r['period_number']):r['points'] for r in periods}
    labels=[f'Q{p}' if p<=4 else f'OT{p-4}' for p in ps]
    return table(('Team',*labels,'Total'),[[team_name(t),*[value(idx[t['team_side'],p]) for p in ps],value(t['points'])] for t in sorted(teams,key=lambda r:r['team_side'])])


def team_table(teams):
    if not teams:return notice('Team box unavailable','No verified team box pair for this game.')
    a,b=sorted(teams,key=lambda r:r['team_side']); rows=[['PTS',value(a['points']),value(b['points'])]]
    for label,k in TEAM_STATS:
        rows.extend([[label+' M/A',shots(a,k),shots(b,k)],[label+'%',value(a.get(k+'_pct'),decimals=1,percent=True),value(b.get(k+'_pct'),decimals=1,percent=True)]])
    for label,k in (*COUNTS,*EXTRA):rows.append([label,value(a.get(k)),value(b.get(k))])
    for label,k in (('eFG%','efg_pct'),('TS%','ts_pct')):rows.append([label,value(a.get(k),decimals=1,percent=True),value(b.get(k),decimals=1,percent=True)])
    return table(('Metric',team_name(a),team_name(b)),rows)


def player_table(comp, rows, side, teams):
    rs=[r for r in rows if r['team_side']==side]
    label=next((team_name(t) for t in teams if t['team_side']==side),team_name(rs[0]) if rs else 'Team '+side)
    if not rs:return html.Div([html.H4(label),notice('Player box unavailable','No verified player rows for this side.')])
    headers=('#','Player','Position','Participation','Starter','MIN','PTS','FG M/A','2P M/A','3P M/A','FT M/A','ORB','DRB','REB','AST','STL','BLK','TOV','PF','FD','+/−','EFF','TS%','Minutes reference','+/− reference','Starter reference')
    data=[]
    for r in rs:
        played=r.get('participation')=='PLAYED'
        def n(k,**kw):return num(r.get(k) if played else None,value(r.get(k),**kw) if played else '—')
        def sh(k):return num(r.get(k+'_made') if played else None,shots(r,k) if played else '—')
        def flag(k):return 'Yes' if r.get(k) in (True,1) else 'No' if r.get(k) in (False,0) else '—'
        name=' '.join(str(r[k]) for k in ('first_name','last_name') if r.get(k)) or f"Player {r['player_id']}"
        time=minutes_seconds(r.get('seconds_played')) if played else '—'
        data.append([value(r.get('jersey')),dcc.Link(name,href=f"/players/{comp}/{r['organisation_id']}/{r['player_id']}"),value(r.get('position')),value(r.get('participation')),flag('is_starter') if played else '—',num(r['seconds_played']/60 if time!='—' else None,time),n('points'),*[sh(k) for _,k in TEAM_STATS],*[n(k) for _,k in COUNTS],n('plus_minus',signed=True),n('efficiency'),n('ts_pct',decimals=1,percent=True),*[flag(k) for k in ('minutes_reference_ok','plus_minus_reference_ok','starter_reference_ok')]])
    return html.Div([html.H4(team_link(comp,rs[0]['organisation_id'],label)),interactive_table(headers,data,'game-player-box-'+side)])


def render_game(data):
    s=data['sections'];comp=data['competition'];teams=s['teams']['rows'];periods=s['periods']['rows'];players=s['players']['rows']
    def message(key):return html.P(s[key]['message'],className='muted',role='status')
    return html.Div([scoreline(comp,teams),message('teams'),html.H3('Score by period'),message('periods'),period_table(teams,periods),html.H3('Team box score'),team_table(teams),html.H3('Player box scores'),message('players'),html.P('Separate verified player publication. DNP and unknown participation are not played zeroes; reference flags indicate eligibility. Team and player rows need not have identical coverage.',className='muted'),player_table(comp,players,'A',teams),player_table(comp,players,'B',teams),html.P(f"Query batch: {data['wall_ms']:.1f} ms · Published rows, not a live feed.",className='muted')])


def register_game_callbacks(app,queries):
    def key(n):return {'type':'game-profile-'+n,'competition':MATCH,'game':MATCH}
    @app.callback(Output(key('content'),'children'),Input(key('reload'),'n_clicks'),State(key('reload'),'id'))
    def load(_reload,identity):
        try:return render_game(load_game(queries,identity['competition'],identity['game']))
        except (ValueError,QueryBusy) as exc:return notice('Game view unavailable',str(exc))
        except Exception:
            LOG.exception('Game profile failed');return notice('Game view unavailable','Inspect the local server log; reload to retry.')
