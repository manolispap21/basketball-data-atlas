"""Team profile in competition context, not a cross-season team aggregation."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from ..services.team_profile import VIEWS, team_page, value, game_outcome
from ..services.queries import QueryBusy, QueryInputError
from .common import notice, term
from .interactive_table import interactive_table, num
from ..services.interactive_tables import CompleteRead
from .competition_overview import table, team_link, game_link, positive_id

LOG=logging.getLogger(__name__)
LABELS={'summary':'Team summary (box)', 'players':'Player statistics (box)', 'games':'Game log (box)',
        'roster':'Indexed players (catalog)', 'schedule':'Schedule (catalog)'}


def panel(row):
    comp,org=row.ids
    def key(n): return {'type':'team-profile-'+n,'competition':comp,'organisation':org}
    return html.Section([
        html.H2('Team profile'),
        html.P('This team edition only. Published box-score statistics are separate from catalog metadata. Indexed players are not an official or current roster.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id=key('view'),value='summary',clearable=False,
            options=[{'label':LABELS[v],'value':v} for v in VIEWS],className='catalog-select')]),
            html.Button('Reload view',id=key('reload'),n_clicks=0,type='button',className='button')],className='competition-controls'),
        dcc.Loading(html.Div(id=key('content')),delay_show=180)],className='page-section team-profile')


def player_link(comp,org,player,name):
    pid=positive_id(player)
    return dcc.Link(name,href=f'/players/{comp}/{org}/{pid}') if pid is not None else name


def render_summary(r):
    def v(k,d=0,p=False,s=False): return value(r.get(k),decimals=d,percent=p,signed=s)
    metrics=[('Box GP',v('games_played')),('Wins',v('wins')),('Losses',v('losses')),('Win %',v('win_pct',1,True)),
             ('PTS/G',v('points_per_game',1)),('Opp PTS/G',v('opp_points_per_game',1)),
             ('Point diff/G',v('point_diff_per_game',1,False,True)),('Box coverage',v('box_coverage_pct',1,True))]
    cards=html.Div([html.Div([html.Div(term(k),className='metric-label'),html.Strong(val,className='metric-value')],className='metric') for k,val in metrics],className='team-profile-metrics')
    fields=(('REB/G','reb_total_per_game',False),('AST/G','assists_per_game',False),('STL/G','steals_per_game',False),('BLK/G','blocks_per_game',False),('TOV/G','turnovers_per_game',False),('FG%','fg_pct',True),('3P%','fg3_pct',True),('FT%','ft_pct',True),('eFG%','efg_pct',True),('TS%','ts_pct',True))
    return html.Div([cards,table(('Metric','Value'),[[label,v(k,1,p)] for label,k,p in fields]),
                     html.P('Eligible box-score games only; per-statistic denominators may differ. Not official standings.',className='muted')])


def nv(r,k,**kw): return num(r.get(k),value(r.get(k),**kw))

def render_box(comp,org,view,page,token,message):
    body=[html.P(message,className='muted',role='status')]
    if not token or not page.rows:
        return html.Div(body+[notice('No verified rows for this team','Check coverage. Missing data are not zero statistics.')])
    if view=='summary': return html.Div(body+[render_summary(page.rows[0])])
    if view=='players':
        headers=('Player','#','Pos','Listed','GP','DNP','Unknown','GS','Starter known','MIN','PTS','REB','AST','STL','BLK','TOV','3P%','TS%')
        fields=('minutes_per_game','points_per_game','reb_total_per_game','assists_per_game','steals_per_game','blocks_per_game','turnovers_per_game','fg3_pct','ts_pct')
        rows=[]
        for r in page.rows:
            name=' '.join(str(r[k]) for k in ('first_name','last_name') if r.get(k)) or f"Player {value(r.get('player_id'))}"
            rows.append([player_link(comp,org,r.get('player_id'),name),nv(r,'jersey'),value(r.get('position')),
                         *[nv(r,k) for k in ('listed_games','games_played','dnp_games','unknown_games','games_started','starter_known_games')],
                         *[nv(r,k,decimals=1,percent=k.endswith('_pct')) for k in fields]])
        note='Published player box rows; listed games include DNP and unknown participation. GS is limited to games with known starter status. Not an official roster.'
    else:
        headers=('Date / time','Round','Side','Opponent','Score','Result','+/-','Game MIN','REB','AST','TOV','3PM','3PA','3P%','Game')
        rows=[[value(r.get('game_date_time')),value(r.get('round_name')),value(r.get('team_side')),
               team_link(comp,r.get('opp_organisation_id'),r.get('opp_team_name') or r.get('opp_team_code') or 'Unknown team'),
               num(r.get('points'),f"{value(r.get('points'))} – {value(r.get('opp_points'))}"),game_outcome(r),nv(r,'point_diff',signed=True),
               nv(r,'game_minutes',decimals=1),*[nv(r,k) for k in ('reb_total','assists','turnovers','fg3_made','fg3_attempted')],
               nv(r,'fg3_pct',decimals=1,percent=True),game_link(comp,r.get('game_id'))] for r in page.rows]
        note='Scores are from the selected team perspective, irrespective of schedule side A/B. Initially newest first; missing games are not assigned a score.'
    return html.Div(body+[html.P(note,className='muted'),interactive_table(headers,rows,'team-profile-'+view)])


def render_members(status,view,entries):
    if status.created_utc is None: return notice('Catalog unavailable',status.message)
    message=f'Catalog snapshot: {status.created_utc} · Source freshness: {status.freshness} · Live publication verification: NOT_PERFORMED.'
    if view=='roster':
        headers=('Player','#','Position','Indexed GP','Player ID')
        rows=[[dcc.Link(r.title,href=r.path),nv(f,'jersey'),value(f.get('position')),nv(f,'games_played'),str(r.ids[-1])] for r in entries for f in (dict(r.fields),)]
        note='Indexed players from published catalog box entities, not the official roster. No live verification.'
    else:
        headers=('Date','Game','Schedule status','Box status','PbP status')
        rows=[[value(f.get('date')),dcc.Link(r.title,href=r.path),value(f.get('status_code')),value(f.get('game_statistics_status_code')),value(f.get('game_play_by_play_status_code'))] for r in entries for f in (dict(r.fields),)]
        note='Schedule games matched by exact organisation IDs only. Games with missing or inconsistent IDs may be omitted; no team-code fallback. Status codes do not certify local publications.'
    return html.Div([html.P(message,className='muted',role='status'),html.P(note,className='muted'),interactive_table(headers,rows,'team-profile-'+view) if rows else notice('No indexed entries','No exact matches in the catalog snapshot.')])


def register_team_callbacks(app,queries,entities):
    def key(n): return {'type':'team-profile-'+n,'competition':MATCH,'organisation':MATCH}
    @app.callback(Output(key('content'),'children'),Input(key('view'),'value'),Input(key('reload'),'n_clicks'),State(key('view'),'id'))
    def load(view,_reload,identity):
        comp,org=identity['competition'],identity['organisation']
        try:
            if view in ('roster','schedule'):
                status,rows,_=entities.team_members(comp,org,'players' if view=='roster' else 'games',complete=True)
                return render_members(status,view,rows)
            page,token,message=team_page(CompleteRead(queries) if view!='summary' else queries,comp,org,view)
            return render_box(comp,org,view,page,token,message)
        except (ValueError,QueryBusy) as exc: return notice('View unavailable',str(exc))
        except Exception:
            LOG.exception('Team profile failed'); return notice('View unavailable','Inspect the local server log; reload to retry.')
