"""Read-only team edition views, using exact organisation identities."""
from .queries import PageQuery, QueryInputError
from .grid_queries import competition_id
from .competition_overview import PAGE_SIZE, publication_token
from ..metric_display import coverage_message

SUMMARY = ('organisation_id','team_name','games_played','wins','losses','win_pct',
           'points_per_game','opp_points_per_game','point_diff_per_game','reb_total_per_game',
           'assists_per_game','steals_per_game','blocks_per_game','turnovers_per_game',
           'fg_pct','fg3_pct','ft_pct','efg_pct','ts_pct','box_coverage_pct')
ROSTER = ('organisation_id','player_id','first_name','last_name','jersey','position',
          'listed_games','games_played','dnp_games','unknown_games','games_started','starter_known_games',
          'minutes_per_game','points_per_game','reb_total_per_game','assists_per_game',
          'steals_per_game','blocks_per_game','turnovers_per_game','fg3_pct','ts_pct')
GAME_LOG = ('organisation_id','game_id','game_date_time','round_name','team_side','opp_organisation_id',
            'opp_team_name','opp_team_code','points','opp_points','win','loss','point_diff',
            'game_minutes','reb_total','assists','turnovers','fg3_made','fg3_attempted','fg3_pct')
VIEWS = ('summary','players','games','roster','schedule')


def team_query(comp, org, view, offset=0):
    comp = competition_id(comp)
    if type(org) is not int or org <= 0 or org > 10**18-1:
        raise QueryInputError('Invalid organisation ID.')
    if type(offset) is not int or offset < 0 or offset % PAGE_SIZE:
        raise QueryInputError('Invalid team page.')
    if view == 'summary':
        if offset: raise QueryInputError('Team summary has one page.')
        job, table, columns, order = 'teams_box','team_competition_stats',SUMMARY,(('organisation_id','asc'),)
    elif view == 'players':
        job, table, columns, order = 'players_box','player_competition_stats',ROSTER,(('points_per_game','desc'),('player_id','asc'))
    elif view == 'games':
        job, table, columns, order = 'teams_box','team_game_stats',GAME_LOG,(('game_date_time','desc'),('game_id','desc'))
    else:
        raise QueryInputError('Unknown team analytics view.')
    return PageQuery(job,table,(comp,),columns,order,(('organisation_id','=',org),),page_size=PAGE_SIZE,offset=offset)


def team_page(service, comp, org, view, offset=0, previous=None):
    page = service.page(team_query(comp,org,view,offset))
    token = publication_token(page)
    if previous is not None and token != previous:
        raise QueryInputError('Publication changed or is no longer available. Reload the view.')
    if any(r.get('organisation_id') != org for r in page.rows):
        raise QueryInputError('Unexpected organisation in team publication response.')
    if view == 'summary' and (len(page.rows)>1 or page.has_more):
        raise QueryInputError('Duplicate team summary; inspect the publication.')
    return page,token,coverage_message(page.summary,page.source_freshness,page.coverage)


def value(v, *, decimals=0, percent=False, signed=False):
    if v is None or v == '': return '—'
    if type(v) in (int,float):
        result = format(v, ('+' if signed else '') + f'.{decimals}f')
        return result + ('%' if percent else '')
    return str(v)


def game_outcome(row):
    if row.get('win') in (True,1) and row.get('loss') in (False,0): return 'W'
    if row.get('loss') in (True,1) and row.get('win') in (False,0): return 'L'
    return '—'
