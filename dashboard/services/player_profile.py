"""Bounded player-edition reads. Career metadata is not a career aggregate."""
from .queries import PageQuery, QueryInputError
from .competition_overview import PAGE_SIZE, publication_token
from ..metric_display import coverage_message

SUMMARY = ('competition_id','organisation_id','player_id','first_name','last_name','jersey','position','team_name',
           'listed_games','games_played','dnp_games','unknown_games','games_started','starter_known_games',
           'minutes_per_game','points_per_game','reb_total_per_game','assists_per_game','steals_per_game','blocks_per_game',
           'turnovers_per_game','fouls_per_game','plus_minus_per_game','efficiency_per_game','game_score_per_game',
           'fg_made','fg_attempted','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted',
           'fg_pct','fg2_pct','fg3_pct','ft_pct','efg_pct','ts_pct','team_player_box_coverage_pct',
           'points_games','seconds_played_games','plus_minus_games')
GAMES = ('competition_id','organisation_id','player_id','game_id','game_date_time','round_name','opp_organisation_id','opp_team_code',
         'win','loss','participation','is_starter','seconds_played','points','reb_total','reb_offensive','reb_defensive',
         'assists','steals','blocks','turnovers','fouls','fg_made','fg_attempted','fg2_made','fg2_attempted',
         'fg3_made','fg3_attempted','ft_made','ft_attempted','fg3_pct','ts_pct','plus_minus','efficiency','game_score',
         'minutes_reference_ok','plus_minus_reference_ok','starter_reference_ok')
VIEWS=('summary','games','career')


def player_query(comp,org,pid,view,offset=0):
    if any(type(x) is not int or not 1<=x<10**18 for x in (comp,org,pid)):
        raise QueryInputError('Invalid player edition identity.')
    if type(offset) is not int or offset<0 or offset%PAGE_SIZE:
        raise QueryInputError('Invalid player page.')
    if view=='summary' and not offset:
        table,columns,order='player_competition_stats',SUMMARY,(('player_id','asc'),)
    elif view=='games':
        table,columns,order='player_game_stats',GAMES,(('game_date_time','desc'),('game_id','desc'))
    else:
        raise QueryInputError('Invalid player analytics view or page.')
    return PageQuery('players_box',table,(comp,),columns,order,
                     (('organisation_id','=',org),('player_id','=',pid)),page_size=PAGE_SIZE,offset=offset)


def player_page(service,comp,org,pid,view,offset=0,previous=None):
    page=service.page(player_query(comp,org,pid,view,offset))
    token=publication_token(page)
    if previous is not None and token!=previous:
        raise QueryInputError('Publication changed or is no longer available. Reload the view.')
    if any((r.get('competition_id'),r.get('organisation_id'),r.get('player_id'))!=(comp,org,pid) for r in page.rows):
        raise QueryInputError('Unexpected player edition in publication response.')
    if view=='summary' and (len(page.rows)>1 or page.has_more):
        raise QueryInputError('Duplicate player summary; inspect the publication.')
    return page,token,coverage_message(page.summary,page.source_freshness,page.coverage)


def minutes_seconds(seconds):
    if type(seconds) not in (int,float) or not 0<=seconds<100000 or int(seconds)!=seconds:
        return '—'
    m,s=divmod(int(seconds),60)
    return f'{m}:{s:02d}'
