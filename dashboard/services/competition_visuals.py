"""Bounded comparative reads; no metric recomputation or fallback between methods."""
from .grid_queries import TEAM_RATING_SOURCES, competition_id
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .competition_overview import publication_token
from ..metric_display import coverage_message

METHODS = tuple(TEAM_RATING_SOURCES)
FACTORS = {
    'efg': ('eFG%', 'efg_pct', 'opp_efg_pct'),
    'tov': ('Estimated TOV%', 'estimated_tov_pct', 'estimated_opponent_tov_pct'),
    'orb': ('ORB%', 'oreb_pct', 'opp_oreb_pct'),
    'ft': ('FTM/FGA %', 'ft_made_rate_pct', 'opp_ft_made_rate_pct'),
}
BASE = ('organisation_id', 'team_name', 'games_played', 'box_coverage_pct')


def comparison_queries(comp):
    comp = competition_id(comp)
    queries = []
    for source, job, _ in TEAM_RATING_SOURCES.values():
        cols = BASE + tuple(source+'_'+k for k in ('games','coverage_pct','ortg','drtg','net_rating','possessions','opp_possessions'))
        queries.append(PageQuery(job,'team_competition_stats',(comp,),cols,(('organisation_id','asc'),),page_size=MAX_ROWS))
    cols = BASE + ('estimated_games','estimated_coverage_pct') + tuple(f for _,a,b in FACTORS.values() for f in (a,b))
    queries.append(PageQuery('teams_box','team_competition_stats',(comp,),cols,(('organisation_id','asc'),),page_size=MAX_ROWS))
    return tuple(queries)


def load_comparison(service, comp):
    comp = competition_id(comp)
    batch = service.batch(comparison_queries(comp))
    if len(batch.pages) != 5:
        raise QueryInputError('Incomplete comparison response.')
    result = {}
    for key,page in zip((*METHODS,'factors'),batch.pages):
        token = publication_token(page)
        msg = coverage_message(page.summary,page.source_freshness,page.coverage)
        if page.has_more:
            msg += ' More than 200 teams; comparison omitted rather than truncated.'
        rows = page.rows if token and not page.has_more else []
        result[key] = {'rows': rows, 'message': msg, 'receipt':token}
    return {'competition':comp,'datasets':result,'wall_ms':round(batch.total_ms,1)}


def coverage_projection(rows):
    """Store compact metadata alongside the existing entity index, not schemas/files."""
    result = {}; seen = set()
    for r in rows:
        comp,job,table = r['competition_id'],r['job'],r['table']
        key = (comp,job,table)
        if key in seen:
            raise ValueError('Duplicate catalog table identity')
        seen.add(key)
        n = r['rows']
        if type(comp) is not int or comp <= 0 or not all(isinstance(s,str) and s for s in (job,table,r['availability'])) or type(r['diagnostic']) is not bool or (n is not None and (type(n) is not int or n<0)):
            raise ValueError('Invalid catalog table metadata')
        result.setdefault(comp,[]).append((job,table,r['availability'],n,r['diagnostic']))
    return {k:tuple(sorted(v)) for k,v in result.items()}
