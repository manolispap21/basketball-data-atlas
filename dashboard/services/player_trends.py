"""Published player rates and bounded game-level trends; no new materialization."""
import math
from analytics.player_metrics import scale
from analytics.metrics import ratio
from ..player_display import PLAYER_VIEWS
from ..metric_display import coverage_message
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .competition_overview import publication_token
from .team_profile import game_outcome

IDENTITY = ('competition_id','organisation_id','player_id')
GAME = IDENTITY + ('game_id','game_date_time','opp_organisation_id','opp_team_code','participation','win','loss','seconds_played','minutes_reference_ok')
SUMMARY = IDENTITY + ('games_played','listed_games','team_player_box_coverage_pct')


def queries(comp, org, pid, view):
    if any(type(x) is not int or not 1<=x<10**18 for x in (comp,org,pid)) or view not in PLAYER_VIEWS:
        raise QueryInputError('Invalid player identity or advanced view.')
    _, job, rates, _ = PLAYER_VIEWS[view]
    filters=(('organisation_id','=',org),('player_id','=',pid))
    summary=SUMMARY+tuple(r.field+s for r in rates for s in ('','_games','_denominator'))
    games=GAME+tuple(r.field+s for r in rates for s in ('','_numerator','_denominator'))
    return (PageQuery(job,'player_competition_stats',(comp,),summary,(('player_id','asc'),),filters,page_size=2),
            PageQuery(job,'player_game_stats',(comp,),games,(('game_date_time','asc'),('game_id','asc')),filters,page_size=MAX_ROWS))


def load(service, comp, org, pid, view):
    s,g=service.batch(queries(comp,org,pid,view)).pages
    a,b=publication_token(s),publication_token(g)
    message='Summary: '+coverage_message(s.summary,s.source_freshness,s.coverage)+' · Games: '+coverage_message(g.summary,g.source_freshness,g.coverage)
    result=dict(identity=[comp,org,pid],view=view,summary=None,rows=[],message=message,receipt=None)
    if not a or not b: return result
    if a!=b: raise QueryInputError('Inconsistent player publications. Reload the view.')
    if len(s.rows)>1 or s.has_more: raise QueryInputError('Duplicate player summary.')
    if g.has_more: raise QueryInputError(f'More than {MAX_ROWS} listed games. No partial trends displayed.')
    for r in s.rows+g.rows:
        if tuple(r.get(k) for k in IDENTITY)!=(comp,org,pid): raise QueryInputError('Unexpected player edition.')
    ids=[r.get('game_id') for r in g.rows]
    if any(type(i) is not int or i<=0 for i in ids) or len(set(ids))!=len(ids): raise QueryInputError('Invalid or duplicate player game identity.')
    result.update(summary=s.rows[0] if s.rows else None,rows=g.rows,receipt=a)
    return result


def number(v): return type(v) in (int,float) and math.isfinite(v)


def played(rows): return [r for r in rows if r.get('participation')=='PLAYED']


def pool(rows, field):
    """Engine-compatible pooling of published matched components; zero exposure retained."""
    pairs=[]
    for r in played(rows):
        n,d=r.get(field+'_numerator'),r.get(field+'_denominator')
        if number(n) and number(d) and (d>0 or (d==0 and n==0)): pairs.append((n,d))
    den=sum(d for _,d in pairs) if pairs else None
    val=ratio(sum(n for n,_ in pairs),den,scale(field)) if pairs else None
    return {'value':val if number(val) else None,'games':len(pairs),'exposure':den}


def splits(rows,field):
    a=played(rows)
    return {k:pool(v,field) for k,v in [('All',a),('Wins',[r for r in a if game_outcome(r)=='W']),('Losses',[r for r in a if game_outcome(r)=='L'])]}


def rolling(rows,field,window=3):
    if type(window) is not int or not 2<=window<=10: raise QueryInputError('Invalid rolling window.')
    a=played(rows)
    return [pool(a[i-window+1:i+1],field) if i+1>=window else None for i in range(len(a))]
