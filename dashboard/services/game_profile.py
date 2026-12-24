"""Bounded game box-score views from verified materialized publications."""
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .competition_overview import publication_token
from ..metric_display import coverage_message

TEAM_COLUMNS = ('competition_id','game_id','team_side','organisation_id','opp_organisation_id',
                'team_code','team_name','game_date_time','round_name','game_minutes','points','opp_points',
                'fg_made','fg_attempted','fg_pct','fg2_made','fg2_attempted','fg2_pct',
                'fg3_made','fg3_attempted','fg3_pct','ft_made','ft_attempted','ft_pct',
                'reb_offensive','reb_defensive','reb_total','assists','steals','blocks','turnovers',
                'fouls','fouls_drawn','efg_pct','ts_pct','bench_points','fast_break_points',
                'points_in_paint','second_chance_points','points_off_turnovers')
PLAYER_COLUMNS = ('competition_id','game_id','team_side','organisation_id','team_code','team_name',
                  'player_id','first_name','last_name','jersey','position','participation','is_starter',
                  'seconds_played','points','fg_made','fg_attempted','fg_pct','fg2_made','fg2_attempted',
                  'fg3_made','fg3_attempted','ft_made','ft_attempted','reb_offensive','reb_defensive',
                  'reb_total','assists','steals','blocks','turnovers','fouls','fouls_drawn','efficiency',
                  'plus_minus','ts_pct','minutes_reference_ok','plus_minus_reference_ok','starter_reference_ok')
PERIOD_COLUMNS = ('competition_id','game_id','team_side','organisation_id','opp_organisation_id',
                  'period_number','points','opp_points','period_minutes','overtime')
SPECS = (('teams','teams_box','team_game_stats',TEAM_COLUMNS,('team_side',)),
         ('periods','teams_box','team_period_stats',PERIOD_COLUMNS,('period_number','team_side')),
         ('players','players_box','player_game_stats',PLAYER_COLUMNS,('team_side','player_id')))


def game_queries(comp, game):
    if any(type(x) is not int or not 1 <= x < 10**18 for x in (comp, game)):
        raise QueryInputError('Invalid game identity.')
    return tuple(PageQuery(job,table,(comp,),columns,tuple((k,'asc') for k in order),
                           (('game_id','=',game),),page_size=MAX_ROWS)
                 for _,job,table,columns,order in SPECS)


def _id(x):
    return (type(x) is int and 0 < x < 10**18) or (type(x) is float and 0 < x < 2**53 and x.is_integer())


def _score(x):
    return type(x) in (int,float) and x >= 0 and x < 100000 and int(x)==x


def _validate_rows(rows, q, comp, game):
    seen=set()
    for r in rows:
        if r.get('competition_id') != comp or r.get('game_id') != game:
            raise QueryInputError('Unexpected game identity in publication.')
        if r.get('team_side') not in ('A','B') or not _id(r.get('organisation_id')):
            raise QueryInputError('Invalid game team identity in publication.')
        key=tuple(r.get(k) for k,_ in q.order_by)
        if key in seen:
            raise QueryInputError('Duplicate game table identity.')
        seen.add(key)


def _side_map(rows):
    result={}
    for r in rows:
        side, org=r['team_side'],r['organisation_id']
        if side in result and result[side]!=org:
            raise QueryInputError('Conflicting organisation IDs for game side.')
        result[side]=org
    if len(set(result.values()))!=len(result):
        raise QueryInputError('Organisation appears on both game sides.')
    return result


def _validate_teams(rows):
    if not rows:return
    sides={r['team_side']:r for r in rows}
    if len(rows)!=2 or set(sides)!= {'A','B'}:
        raise QueryInputError('Incomplete published team box pair.')
    for side,other in (('A','B'),('B','A')):
        a,b=sides[side],sides[other]
        if (a.get('opp_organisation_id')!=b['organisation_id'] or
                not _score(a.get('points')) or a.get('opp_points')!=b.get('points')):
            raise QueryInputError('Inconsistent published team score or opponent identity.')


def _validate_periods(rows, teams):
    if not rows:return
    if not teams:raise QueryInputError('Period scores cannot be reconciled with a team box pair.')
    grouped={s:{} for s in ('A','B')}
    for r in rows:
        p=r.get('period_number')
        if not _id(p) or p > MAX_ROWS or not _score(r.get('points')):
            raise QueryInputError('Invalid published period score.')
        grouped[r['team_side']][p]=r
    a,b=grouped['A'],grouped['B']
    if len(a)<4 or set(a)!=set(b) or sorted(a)!=list(range(1,len(a)+1)):
        raise QueryInputError('Incomplete published period sequence.')
    for p,r in a.items():
        if (r.get('opp_points')!=b[p]['points'] or b[p].get('opp_points')!=r['points'] or
            r.get('opp_organisation_id')!=b[p]['organisation_id'] or b[p].get('opp_organisation_id')!=r['organisation_id']):
            raise QueryInputError('Inconsistent published period opponents or scores.')
    for t in teams:
        if sum(r['points'] for r in grouped[t['team_side']].values())!=t['points']:
            raise QueryInputError('Period totals do not match published team score.')


def load_game(service, comp, game):
    qs=game_queries(comp,game)
    batch=service.batch(qs)
    return assemble_game(qs,batch.pages,comp,game,batch.total_ms)


def assemble_game(qs,pages,comp,game,ms):
    if len(pages)!=len(qs):raise QueryInputError('Incomplete game response.')
    sections={};receipts={};orgs={}
    for (name,*_),q,page in zip(SPECS,qs,pages):
        if len(page.coverage)!=1 or page.coverage[0].get('competition_id')!=comp:
            raise QueryInputError('Unexpected competition coverage in game response.')
        token=publication_token(page)
        msg=coverage_message(page.summary,page.source_freshness,page.coverage)
        if token:
            if q.job in receipts and receipts[q.job]!=token:
                raise QueryInputError('Inconsistent game publication receipts; reload.')
            receipts[q.job]=token
        if page.has_more:msg+=' More than 200 rows; table omitted rather than truncated.'
        rows=[dict(r) for r in page.rows] if token and not page.has_more else []
        _validate_rows(rows,q,comp,game)
        for r in rows:
            for k in ('organisation_id','opp_organisation_id','player_id','period_number'):
                if k in r and _id(r[k]): r[k]=int(r[k])
        mapping=_side_map(rows)
        for side,org in mapping.items():
            if (side in orgs and orgs[side]!=org) or any(s!=side and o==org for s,o in orgs.items()):
                raise QueryInputError('Game team identity differs across published tables.')
            orgs[side]=org
        sections[name]={'rows':rows,'message':msg,'receipt':token}
    teams=sections['teams']['rows']; periods=sections['periods']['rows']
    _validate_teams(teams)
    # Period rows require the matching verified team publication; no synthetic score.
    if periods and not teams:
        sections['periods']['rows']=[]
        sections['periods']['message']+=' Matching game team box not available; period display omitted.'
    else:
        _validate_periods(periods,teams)
    players=sections['players']['rows']
    if any(not _id(r.get('player_id')) for r in players) or len({r['player_id'] for r in players})!=len(players):
        raise QueryInputError('Invalid or duplicate player identity in game box.')
    return {'competition':comp,'game':game,'sections':sections,'wall_ms':round(ms,1)}
