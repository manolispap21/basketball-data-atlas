"""Bounded competition views, from the existing verified box publications."""
from .queries import PageQuery, QueryInputError
from .grid_queries import competition_id
from ..metric_display import coverage_message

PAGE_SIZE = 50
VIEWS = ('teams', 'results', 'schedule', 'directory')
TEAM_COLUMNS = ('organisation_id','team_name','team_code','games_played','wins','losses',
                'win_pct','points','opp_points','point_diff','box_coverage_pct')
RESULT_COLUMNS = ('game_id','game_date_time','round_name','organisation_id','opp_organisation_id',
                  'team_name','opp_team_name','team_code','opp_team_code','points','opp_points')


def overview_query(comp, view, offset=0):
    comp = competition_id(comp)
    if type(offset) is not int or offset < 0 or offset % PAGE_SIZE:
        raise QueryInputError('Invalid overview page.')
    if view == 'teams':
        return PageQuery('teams_box','team_competition_stats',(comp,),TEAM_COLUMNS,
            (('win_pct','desc'),('point_diff','desc'),('organisation_id','asc')),
            page_size=PAGE_SIZE,offset=offset)
    if view == 'results':
        # A/B are the engine's designated schedule sides, not necessarily home/away.
        return PageQuery('teams_box','team_game_stats',(comp,),RESULT_COLUMNS,
            (('game_date_time','desc'),('game_id','desc')),(('team_side','=','A'),),
            page_size=PAGE_SIZE,offset=offset)
    raise QueryInputError('Unknown analytics view.')


def publication_token(page):
    if len(page.coverage) != 1:
        return None
    row = page.coverage[0]
    if row.get('availability') not in ('AVAILABLE','EMPTY') or row.get('missing_columns'):
        return None
    token = row.get('receipt_sha256')
    return token if isinstance(token,str) and token else None


def overview_page(service, comp, view, offset=0, previous=None):
    page = service.page(overview_query(comp,view,offset))
    token = publication_token(page)
    if previous is not None and token != previous:
        raise QueryInputError('Publication changed or is no longer available. Reload the view.')
    message = coverage_message(page.summary,page.source_freshness,page.coverage)
    return page,token,message


def display(value, *, percent=False):
    if value is None or value == '':
        return '—'
    if percent and type(value) in (int,float):
        return f'{value:.1f}%'
    if type(value) is float and value.is_integer():
        return str(int(value))
    return str(value)
