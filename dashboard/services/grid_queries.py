"""Translate a bounded AG Grid block into the verified dashboard query API.

Only explicitly supported columns/operators are exposed. No SQL or browser-side
analytics. All filters use AND; numeric blanks are SQL NULL, never zero.
"""
from dataclasses import dataclass
import math
from .queries import PageQuery, QueryInputError
from ..metric_display import coverage_message
from ..player_display import PLAYER_VIEWS

BLOCK_SIZE = 50

@dataclass(frozen=True)
class Column:
    field: str
    label: str
    kind: str = 'number'  # number, integer, text, key

@dataclass(frozen=True)
class GridSpec:
    label: str
    job: str
    table: str
    columns: tuple[Column, ...]
    default_sort: str
    keys: tuple[str, ...]
    filters: tuple = ()

C = Column
SPECS = {
    'players': GridSpec('Player statistics', 'players_box', 'player_competition_stats', (
        C('first_name','First name','text'), C('last_name','Last name','text'), C('team_name','Team','text'),
        C('games_played','GP','integer'), C('minutes_per_game','MIN'), C('points_per_game','PTS'),
        C('reb_total_per_game','REB'), C('assists_per_game','AST'), C('steals_per_game','STL'),
        C('blocks_per_game','BLK'), C('fg3_pct','3P%'), C('ts_pct','TS%'),
        C('organisation_id','Organisation ID','key'), C('player_id','Player ID','key'),
    ), 'points_per_game', ('organisation_id','player_id')),
    'teams': GridSpec('Team statistics', 'teams_box','team_competition_stats', (
        C('team_name','Team','text'), C('games_played','GP','integer'), C('wins','W','integer'),
        C('losses','L','integer'), C('points_per_game','PTS'), C('opp_points_per_game','Opp PTS'),
        C('reb_total_per_game','REB'), C('assists_per_game','AST'), C('fg3_pct','3P%'),
        C('ts_pct','TS%'), C('box_coverage_pct','Box coverage %'), C('organisation_id','Organisation ID','key'),
    ), 'points_per_game', ('organisation_id',)),
    'lineups': GridSpec('Five-player lineups', 'lineups','lineup_competition_stats', (
        C('team_name','Team','text'), C('players','Player IDs','text'), C('games','GP','integer'),
        C('minutes','MIN'), C('seconds','Seconds','integer'), C('plus_minus','+/-'),
        C('full_off_possessions','Full off poss.'), C('full_def_possessions','Full def poss.'),
        C('full_ortg','Full ORtg'), C('full_drtg','Full DRtg'), C('full_net_rating','Full NetRtg'),
        C('partial_lineup_games','Partial games','integer'), C('organisation_id','Organisation ID','key'), C('size','Size','key'),
    ), 'seconds', ('organisation_id','size','players'), (('size','=',5),)),
}
# Source-specific ratings are deliberately separate grids; never substitute
# estimated values when a reconstructed sample is unavailable.
TEAM_RATING_SOURCES = {
    'team_estimated': ('estimated', 'teams_box', 'Estimated (box)'),
    'team_candidate': ('reconstructed_candidate', 'teams', 'Reconstructed candidate'),
    'team_reference': ('reconstructed_reference_checked', 'teams', 'Reconstructed reference-checked'),
    'team_strict': ('reconstructed_strict', 'teams', 'Reconstructed strict'),
}
for dataset, (source, job, label) in TEAM_RATING_SOURCES.items():
    SPECS[dataset] = GridSpec('Team ratings · ' + label, job, 'team_competition_stats', (
        C('team_name', 'Team', 'text'), C('games_played', 'Box GP', 'integer'),
        C(source+'_games', 'Rating GP', 'integer'),
        C(source+'_coverage_pct', 'Rating coverage %'),
        C(source+'_ortg', 'ORtg'), C(source+'_drtg', 'DRtg'),
        C(source+'_net_rating', 'NetRtg'), C(source+'_pace', 'Pace'),
        C(source+'_pace_games', 'Pace GP', 'integer'),
        C(source+'_possessions', 'Off poss.'), C(source+'_opp_possessions', 'Def poss.'),
        C(source+'_ppp', 'PPP'), C(source+'_opponent_ppp', 'Opp PPP'),
        C(source+'_tov_pct', 'TOV%'), C(source+'_opponent_tov_pct', 'Opp TOV%'),
        C('box_coverage_pct', 'Box coverage %'), C('organisation_id', 'Organisation ID', 'key'),
    ), source+'_net_rating', ('organisation_id',))

SPECS['team_factors'] = GridSpec('Team Four Factors & shooting (box)', 'teams_box', 'team_competition_stats', (
    C('team_name', 'Team', 'text'), C('games_played', 'Box GP', 'integer'),
    C('efg_pct', 'eFG%'), C('estimated_tov_pct', 'Est. TOV%'), C('oreb_pct', 'ORB%'),
    C('ft_made_rate_pct', 'FTM/FGA %'),
    C('opp_efg_pct', 'Opp eFG%'), C('estimated_opponent_tov_pct', 'Opp est. TOV%'),
    C('opp_oreb_pct', 'Opp ORB%'), C('opp_ft_made_rate_pct', 'Opp FTM/FGA %'),
    C('ts_pct', 'TS%'), C('opp_ts_pct', 'Opp TS%'), C('fg2_pct', '2P%'), C('opp_fg2_pct', 'Opp 2P%'),
    C('fg3_pct', '3P%'), C('opp_fg3_pct', 'Opp 3P%'), C('ft_pct', 'FT%'), C('opp_ft_pct', 'Opp FT%'),
    C('three_point_attempt_rate_pct', '3PA/FGA %'), C('opp_three_point_attempt_rate_pct', 'Opp 3PA/FGA %'),
    C('ft_attempt_rate_pct', 'FTA/FGA %'), C('opp_ft_attempt_rate_pct', 'Opp FTA/FGA %'),
    C('dreb_pct', 'DRB%'), C('estimated_games', 'TOV sample GP', 'integer'),
    C('estimated_coverage_pct', 'TOV sample %'), C('box_coverage_pct', 'Box coverage %'),
    C('organisation_id', 'Organisation ID', 'key'),
), 'efg_pct', ('organisation_id',))

# Player views use the exact published rates and paired sample fields.
for dataset, (label, job, rates, default) in PLAYER_VIEWS.items():
    base = (C('first_name','First name','text'), C('last_name','Last name','text'),
            C('team_name','Team','text'), C('position','Position','text'),
            C('games_played','GP','integer'), C('minutes_per_game','MIN'),
            C('points_per_game','PTS'), C('team_player_box_coverage_pct','Team box coverage %'))
    if dataset == 'player_shooting':
        base += (C('fg_attempted_per_game','FGA/G'), C('fg3_attempted_per_game','3PA/G'), C('ft_attempted_per_game','FTA/G'))
    columns = base + tuple(C(r.field,r.label) for r in rates)
    columns += tuple(c for r in rates for c in (C(r.field+'_games',r.label+' GP','integer'),
                                                  C(r.field+'_denominator',r.label+' exposure')))
    SPECS[dataset] = GridSpec(label,job,'player_competition_stats',columns + (
        C('organisation_id','Organisation ID','key'), C('player_id','Player ID','key')),
        default, ('organisation_id','player_id'))

OPS = {'equals':'=', 'notEqual':'!=','lessThan':'<','lessThanOrEqual':'<=','greaterThan':'>','greaterThanOrEqual':'>='}


def competition_id(value):
    if type(value) is int and 0 < value <= 2**31-1:
        return value
    if isinstance(value,str) and 1 <= len(value) <= 10 and value.isascii() and value.isdecimal():
        return competition_id(int(value))
    raise QueryInputError('Enter a positive competition ID.')


def grid_query(dataset, competition, request):
    if not isinstance(dataset,str) or dataset not in SPECS:
        raise QueryInputError('Unsupported table.')
    return query_for_spec(SPECS[dataset], competition, request)


def query_for_spec(spec, competition, request):
    """Shared bounded numeric-filter and ordering translation for explicit specs."""
    comp = competition_id(competition)
    if not isinstance(request,dict):
        raise QueryInputError('Invalid grid request.')
    start,end = request.get('startRow'),request.get('endRow')
    if type(start) is not int or type(end) is not int or start < 0 or start % BLOCK_SIZE or end-start != BLOCK_SIZE:
        raise QueryInputError('Invalid block bounds.')
    fields = {c.field:c for c in spec.columns}
    sort = request.get('sortModel',[])
    if not isinstance(sort,list) or len(sort)>8:
        raise QueryInputError('Invalid sort model.')
    order = []
    for item in sort:
        if not isinstance(item,dict) or not isinstance(item.get('colId'),str) or item['colId'] not in fields or item.get('sort') not in ('asc','desc'):
            raise QueryInputError('Unsupported sort column or direction.')
        if item['colId'] in {x[0] for x in order}:
            raise QueryInputError('Duplicate sort column.')
        order.append((item['colId'],item['sort']))
    if not order: order.append((spec.default_sort,'desc'))
    order.extend((k,'asc') for k in spec.keys if k not in {x[0] for x in order})
    model = request.get('filterModel',{})
    if not isinstance(model,dict) or len(model)>11:
        raise QueryInputError('Invalid filter model.')
    filters = list(spec.filters)
    for field,item in model.items():
        if field not in fields or fields[field].kind not in ('integer','number') or not isinstance(item,dict) or item.get('filterType')!='number' or any(k in item for k in ('operator','conditions','condition1','condition2')):
            raise QueryInputError('Only single numeric column filters are supported.')
        op=item.get('type')
        if op in ('blank','notBlank'):
            filters.append((field,'is_null' if op=='blank' else 'not_null',None)); continue
        val=item.get('filter')
        if type(val) not in (int,float) or abs(val)>1e12 or not math.isfinite(val):
            raise QueryInputError('Enter a finite numeric filter value.')
        if op=='inRange':
            high=item.get('filterTo')
            if type(high) not in (int,float) or not val<=high<=1e12 or not math.isfinite(high):
                raise QueryInputError('Invalid filter range.')
            filters.extend(((field,'>=',val),(field,'<=',high)))
        elif isinstance(op,str) and op in OPS: filters.append((field,OPS[op],val))
        else: raise QueryInputError('Unsupported filter operator.')
    return PageQuery(spec.job,spec.table,(comp,),tuple(fields),tuple(order),tuple(filters),page_size=BLOCK_SIZE,offset=start)


def block_response(page):
    response={'rowData':page.rows}
    if not page.has_more:
        response['rowCount']=page.offset+len(page.rows)
    return response


def block_status(page):
    summary=coverage_message(page.summary,page.source_freshness,getattr(page,'coverage',()))
    if not page.rows:
        message='No matching rows.' if page.summary and set(page.summary)<= {'AVAILABLE','EMPTY'} else 'No available rows; inspect coverage.'
    else:
        message=f'Rows {page.offset+1}–{page.offset+len(page.rows)} loaded.'
    return f'{message} Coverage: {summary} Query: {page.query_ms:.0f} ms.'


def check_receipt(page, previous):
    """Detect publication changes between requested blocks (not a live watcher)."""
    current = page.coverage[0].get('receipt_sha256') if len(page.coverage) == 1 else None
    if previous is not None and current != previous:
        return False, previous
    return True, current
