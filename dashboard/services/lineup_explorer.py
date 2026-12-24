"""Bounded, server-paged reads of published lineup combinations (no reconstruction)."""
import json
import math
from .grid_queries import C, GridSpec, competition_id, query_for_spec
from .queries import QueryInputError
from .competition_overview import publication_token

METHODS = {'supported_full': 'Supported full', 'full': 'Full (candidate)', 'terminal': 'Terminal'}
METHOD_NOTES = {
    'supported_full': 'All selected players present throughout a supported possession; excludes empty tails.',
    'full': 'All selected players present throughout a candidate possession; may include empty tails.',
    'terminal': 'Selected players present in the terminal linked segment; not necessarily throughout the possession.',
}


def positive(value):
    if type(value) is not int or not 0 < value < 10**18:
        raise QueryInputError('Invalid positive ID.')
    return value


def exact_players(value, size):
    if value is None or value == '' or value == []:
        return None
    if isinstance(value, str):
        if len(value)>120:
            raise QueryInputError('Enter comma-separated player IDs.')
        pieces=value.split(',')
        if any(not p.strip().isascii() or not p.strip().isdecimal() or len(p.strip())>18 for p in pieces):
            raise QueryInputError('Enter comma-separated positive player IDs.')
        value=[int(p.strip()) for p in pieces]
    if not isinstance(value,list) or len(value)!=size or len(set(positive(p) for p in value))!=size:
        raise QueryInputError(f'Select exactly {size} distinct players, or leave empty.')
    return json.dumps(sorted(value),separators=(',',':'))


def threshold(value, maximum, integer=False):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=maximum or (integer and value!=int(value)):
        raise QueryInputError('Invalid minimum sample threshold.')
    return int(value) if integer else value


def scope_spec(scope, org, game, size, method, minutes, possessions, players=None, period=None):
    matchup = isinstance(scope,str) and scope.startswith('matchup_')
    if matchup: scope=scope.removeprefix('matchup_')
    if scope not in ('competitions','teams','games') or type(size) is not int or size not in (2,3,4,5) or not isinstance(method,str) or method not in METHODS:
        raise QueryInputError('Invalid lineup scope, size or possession method.')
    if matchup and (size!=5 or period is not None):
        raise QueryInputError('Matchups require two five-player lineups and have no period view.')
    if scope=='teams': positive(org)
    elif org!=0: raise QueryInputError('Unexpected team scope.')
    if scope=='games': positive(game)
    elif game!=0: raise QueryInputError('Unexpected game scope.')
    if period is not None and (scope!='games' or type(period) is not int or not 1<=period<=100):
        raise QueryInputError('Invalid period.')
    minutes=threshold(minutes,100000); possessions=threshold(possessions,1000000,True)
    ids=exact_players(players,size)
    p=method+'_'
    filters=[('size','=',size),('minutes','>=',minutes),(p+'off_possessions','>=',possessions),(p+'def_possessions','>=',possessions)]
    if org: filters.append(('organisation_id','=',org))
    if game: filters.append(('game_id','=',game))
    if ids: filters.append(('players','=',ids))
    if period is not None: filters.append(('period_number','=',period))
    cols=[C('team_name','Team','text'),C('players','Player IDs','text'),C('minutes','MIN'),C('plus_minus','+/-'),C('plus_minus_per40','+/- /40'),C('points_for','Stint PTS','integer'),C('points_against','Stint opp PTS','integer'),
          C(p+'off_possessions','Off poss.','integer'),C(p+'def_possessions','Def poss.','integer'),C(p+'ortg','ORtg'),C(p+'drtg','DRtg'),C(p+'net_rating','NetRtg'),C(p+'off_points','Sample PTS','integer'),C(p+'def_points','Sample opp PTS','integer'),C(p+'off_tov_pct','Off TOV%'),C(p+'def_tov_pct','Opp TOV%'),C(p+'off_fta_fga','Off FTA/FGA'),C(p+'def_fta_fga','Opp FTA/FGA'),C(p+'off_oreb','Off ORB','integer'),C(p+'def_oreb','Opp ORB','integer'),C('organisation_id','Organisation ID','key'),C('size','Size','key'),C('competition_id','Competition ID','key')]
    keys=['organisation_id','size','players']
    if game:
        cols += [C('game_id','Game ID','key'),C('opponent_organisation_id','Opponent ID','key'),C('win','Win (1/0)','integer'),C('lineup_status','Lineup status','text'),C('known_time_pct','Team known time %'),C('possession_reason','Possession quality','text')]
        keys+=['game_id','opponent_organisation_id','win']
        table='lineup_period_stats' if period is not None else 'lineup_game_stats'
        if period is not None:
            cols.append(C('period_number','Period','integer'));keys.append('period_number')
    else:
        table='lineup_competition_stats'
        cols += [C('games','GP','integer'),C(p+'games','Possession sample GP','integer'),C('partial_lineup_games','Partial GP','integer'),C('possession_eligible_games','Possession eligible GP','integer'),C('clock_review_games','Clock review GP','integer'),C('ot_inferred_games','OT inferred GP','integer')]
    if matchup:
        table='lineup_matchup_game_stats' if game else 'lineup_matchup_competition_stats'
        cols.insert(2,C('opponent_players','Opponent player IDs','text'))
        if not game: cols.append(C('opponent_organisation_id','Opponent ID','key')); keys.append('opponent_organisation_id')
        keys.append('opponent_players')
    return GridSpec(('Five vs five matchups' if matchup else f'{size}-player combinations')+f' · {METHODS[method]}','lineups',table,tuple(cols),'minutes',tuple(keys),tuple(filters))


def spec_from_config(config):
    if not isinstance(config,dict) or set(config)!={'scope','org','game','size','method','minutes','possessions','players','period'}:
        raise QueryInputError('Invalid lineup controls.')
    return scope_spec(**config)


def lineup_query(comp, config, request):
    return query_for_spec(spec_from_config(config),competition_id(comp),request)


def validate_page(page, query):
    token=publication_token(page)
    if not token:
        if page.rows: raise QueryInputError('Unverified lineup publication.')
        return None
    seen=set()
    for r in page.rows:
        if r.get('competition_id') != query.competitions[0]:
            raise QueryInputError('Unexpected competition identity.')
        for field, op, expected in query.filters:
            if op=='=' and r.get(field)!=expected:
                raise QueryInputError('Unexpected lineup scope in returned rows.')
        raw=r.get('players')
        try:
            ids=json.loads(raw)
            if exact_players(ids,r.get('size'))!=raw: raise ValueError()
        except (ValueError,TypeError,RecursionError):
            raise QueryInputError('Invalid canonical player combination.') from None
        if query.table.startswith('lineup_matchup_'):
            try:
                other=r.get('opponent_players'); opponent=positive(r.get('opponent_organisation_id'))
                if opponent==positive(r.get('organisation_id')) or exact_players(json.loads(other),5)!=other or set(ids)&set(json.loads(other)):
                    raise ValueError()
            except (ValueError,TypeError,RecursionError):
                raise QueryInputError('Invalid opponent lineup identity.') from None
        key=tuple(r.get(k) for k,_ in query.order_by if k in ('organisation_id','size','players','game_id','opponent_organisation_id','win','period_number','opponent_players'))
        if key in seen: raise QueryInputError('Duplicate combination identity.')
        seen.add(key)
    return token
