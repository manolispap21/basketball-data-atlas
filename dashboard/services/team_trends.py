"""Bounded team-game analytics and on-demand splits using existing metric formulas."""
import math
from analytics.metrics import box_metrics, possession_metrics, finite, ratio
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .grid_queries import TEAM_RATING_SOURCES, competition_id
from .competition_overview import publication_token
from .team_profile import game_outcome
from ..metric_display import coverage_message

METHODS = tuple(TEAM_RATING_SOURCES)
RAW = ('points','fg_made','fg_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted',
       'reb_offensive','reb_defensive','reb_total','assists','turnovers')
BASE = ('organisation_id','game_id','game_date_time','opp_organisation_id','opp_team_name','game_minutes','win','loss','point_diff')
BOX_RATES = ('efg_pct','ts_pct','fg3_pct','oreb_pct','ft_made_rate_pct')
RATING = ('possessions','opp_possessions','ortg','drtg','net_rating','pace')
SPLIT_METRICS = ('points_per_game','opp_points_per_game','point_diff_per_game','reb_total_per_game','assists_per_game','turnovers_per_game','fg3_made_per_game','fg3_attempted_per_game','opp_fg3_made_per_game','opp_fg3_attempted_per_game', 'fg3_pct','opp_fg3_pct','ts_pct','opp_ts_pct','efg_pct','opp_efg_pct','oreb_pct','opp_oreb_pct','ft_made_rate_pct','opp_ft_made_rate_pct','estimated_tov_pct','estimated_opponent_tov_pct','ortg','drtg','net_rating','pace')


def trend_query(comp, org, method):
    comp=competition_id(comp)
    if type(org) is not int or not 0<org<10**18: raise QueryInputError('Invalid organisation ID.')
    if method not in METHODS: raise QueryInputError('Unknown possession method.')
    source,job,_=TEAM_RATING_SOURCES[method]
    cols=BASE+RAW+tuple('opp_'+k for k in RAW)+BOX_RATES+tuple('opp_'+k for k in BOX_RATES)
    cols+=('estimated_possessions','estimated_opp_possessions','estimated_tov_pct','estimated_opponent_tov_pct')
    cols+=tuple(source+'_'+k for k in RATING)
    return PageQuery(job,'team_game_stats',(comp,),tuple(dict.fromkeys(cols)),(('game_date_time','asc'),('game_id','asc')),(('organisation_id','=',org),),page_size=MAX_ROWS)


def load_trends(service, comp, org, method):
    page=service.page(trend_query(comp,org,method)); token=publication_token(page)
    msg=coverage_message(page.summary,page.source_freshness,page.coverage)
    if page.has_more:
        msg+=' More than 200 games; analysis omitted rather than truncated.'
    rows=page.rows if token and not page.has_more else []
    ids=set()
    for r in rows:
        gid=r.get('game_id')
        if r.get('organisation_id')!=org or type(gid) is not int or gid<=0 or gid in ids:
            raise QueryInputError('Unexpected or duplicate team-game identity.')
        ids.add(gid)
    return {'competition':competition_id(comp),'organisation':org,'method':method,'rows':rows,'receipt':token,'message':msg}


def number(v):
    return type(v) in (int,float) and math.isfinite(v)


def clean(v):
    return float(v) if number(v) else None


def total(rows,key):
    # Match aggregate_teams: incomplete inputs are not treated as zeros.
    if not rows or any(not number(r.get(key)) for r in rows): return math.nan
    return sum(r[key] for r in rows)


def eligible(rows,source):
    a,b=source+'_possessions',source+'_opp_possessions'
    return [r for r in rows if number(r.get(a)) and r[a]>0 and number(r.get(b)) and r[b]>0]


def aggregate(rows, method):
    """Same complete-input totals and matched possession pairs as aggregate_teams.

    This is a presentation-time split, not a new materialized publication.
    """
    source,_,_=TEAM_RATING_SOURCES[method]; n=len(rows)
    t={k:total(rows,k) for k in RAW}; o={k:total(rows,'opp_'+k) for k in RAW}
    result={'box_games':n,'wins':sum(game_outcome(r)=='W' for r in rows),'losses':sum(game_outcome(r)=='L' for r in rows)}
    result.update({k+'_per_game':ratio(t[k],n) for k in ('points','reb_total','assists','turnovers','fg3_made','fg3_attempted')})
    result.update({ 'opp_'+k+'_per_game':ratio(o[k],n) for k in ('points','fg3_made','fg3_attempted')})
    result['point_diff_per_game']=ratio(total(rows,'point_diff'),n)
    result.update(box_metrics(t,o)); result.update({'opp_'+k:v for k,v in box_metrics(o,t).items()})
    for src in dict.fromkeys(('estimated',source)):
        sub=eligible(rows,src); a,b=src+'_possessions',src+'_opp_possessions'
        m=possession_metrics(total(sub,'points'),total(sub,'opp_points'),total(sub,'turnovers'),total(sub,'opp_turnovers'),total(sub,a),total(sub,b),math.nan)
        if src=='estimated':
            result.update(estimated_tov_pct=m['tov_pct'],estimated_opponent_tov_pct=m['opponent_tov_pct'],estimated_games=len(sub))
        if src==source:
            timed=[r for r in sub if number(r.get('game_minutes')) and r['game_minutes']>0]
            m['pace']=ratio((total(timed,a)+total(timed,b))/2,total(timed,'game_minutes'),40)
            result.update(m);result.update(rating_games=len(sub),rating_coverage_pct=ratio(len(sub),n,100),pace_games=len(timed),off_possessions=total(sub,a),def_possessions=total(sub,b))
    counts={k:sum(number(r.get(k)) for r in rows) for k in ('fg3_attempted','opp_fg3_attempted')}
    result.update({k+'_known_games':v for k,v in counts.items()})
    result.update(fg3_attempts=total(rows,'fg3_attempted'),opp_fg3_attempts=total(rows,'opp_fg3_attempted'))
    return {k:(clean(v) if isinstance(v,float) else v) for k,v in result.items()}


def splits(rows,method):
    groups={'All':rows,'Wins':[r for r in rows if game_outcome(r)=='W'],'Losses':[r for r in rows if game_outcome(r)=='L']}
    return {k:aggregate(v,method) for k,v in groups.items()}


def rolling(rows,method,window=3):
    if type(window) is not int or not 2<=window<=10: raise QueryInputError('Invalid rolling window.')
    return [aggregate(rows[i-window+1:i+1],method) if i+1>=window else None for i in range(len(rows))]
