"""Read-only opponent and tactical team views; never infer defensive assignments."""
from .queries import PageQuery, QueryInputError
from .competition_overview import PAGE_SIZE, publication_token
from .grid_queries import competition_id
from ..metric_display import coverage_message
from .team_trends import number

BASE=('competition_id','organisation_id')
POSITION=BASE+('position_level','position_bucket','games','opponent_box_games','represented_game_pct','player_games','seconds_played','points','points_per_covered_game','points_per_represented_game','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted','fg2_pct','fg3_pct','ft_pct','efg_pct','ts_pct','reb_total_per_covered_game','assists_per_covered_game','turnovers_per_covered_game')
PLAYER=BASE+('opponent_organisation_id','opponent_team_code','player_id','first_name','last_name','games','seconds_played','points','points_per_represented_game','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted','fg2_pct','fg3_pct','ft_pct','efg_pct','ts_pct','reb_total_per_represented_game','assists_per_represented_game','turnovers_per_represented_game')
# Only shared raw columns: empty tactical publications omit derived rates.
TACTICAL=BASE+('sample','tactic','state','games','seconds','points_for','points_against')+tuple(p+k for p in ('off_','def_') for k in ('points','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted','possessions','possession_seconds'))
SHOTS=BASE+('direction','kind','group','state','statistic_system','dimension','bucket','represented_games','fga','fgm','points','attempt_share_pct','fg_pct','efg_pct','points_per_shot','location_pct','spatial_coverage_pct','mean_shot_distance_m_est')
DIMENSIONS={'ZONE':'Source zone','STYLE':'Shot style','VALUE':'Shot value','GEOMETRIC_ZONE':'Estimated geometric zone','DISTANCE_BAND':'Estimated distance band'}
VIEWS={'position_group':'Opponent positions · G / F / C','position_declared':'Opponent positions · declared','players':'Opponent players', 'tactical_event':'Tactical profiles · events','tactical_possession':'Tactical profiles · supported possessions'}
VIEWS.update({f'shots_{d}_{k}':f'{"Team" if d=="OFF" else "Opponent"} shots · {label}' for d in ('OFF','DEF') for k,label in DIMENSIONS.items()})


def opponent_query(comp,org,view,offset=0):
    comp=competition_id(comp)
    if type(org) is not int or not 0<org<10**18: raise QueryInputError('Invalid organisation ID.')
    if type(offset) is not int or offset<0 or offset%PAGE_SIZE: raise QueryInputError('Invalid opponent page.')
    if not isinstance(view,str) or view not in VIEWS: raise QueryInputError('Unknown opponent view.')
    filters=(('organisation_id','=',org),)
    if view.startswith('position_'):
        job,table,cols='opponents_box','opponent_position_competition_stats',POSITION
        filters+=(('position_level','=',view.removeprefix('position_')),)
        order=(('position_bucket','asc'),)
    elif view=='players':
        job,table,cols='opponents_box','opponent_player_competition_stats',PLAYER
        order=(('points','desc'),('opponent_organisation_id','asc'),('player_id','asc'))
    elif view.startswith('tactical_'):
        job,table,cols='opponents','tactical_shooting_competition_stats',TACTICAL
        filters+=(('sample','=','event' if view=='tactical_event' else 'supported_full_event_checked'),)
        order=(('tactic','asc'),('state','asc'))
    else:
        _,direction,dimension=view.split('_',2)
        job,table,cols='shots','shot_profile_competition_stats',SHOTS
        filters+=(('direction','=',direction),('kind','=','TEAM'),('dimension','=',dimension))
        order=(('statistic_system','asc'),('bucket','asc'),('group','asc'),('state','asc'))
    return PageQuery(job,table,(comp,),cols,order,filters,page_size=PAGE_SIZE,offset=offset)


def opponent_page(service,comp,org,view,offset=0,previous=None):
    q=opponent_query(comp,org,view,offset); page=service.page(q); token=publication_token(page)
    if previous is not None and token!=previous: raise QueryInputError('Publication changed or is no longer available. Reload the view.')
    if token:
        seen=set()
        for r in page.rows:
            if r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters):
                raise QueryInputError('Unexpected identity or filter in opponent publication.')
            keys=tuple(r.get(k) for k,_ in q.order_by if k!='points')
            if keys in seen: raise QueryInputError('Duplicate opponent profile identity.')
            seen.add(keys)
    return page,token,coverage_message(page.summary,page.source_freshness,page.coverage)


def quotient(n,d,scale=1):
    return scale*n/d if number(n) and number(d) and d>0 else None


def tactical_display(row):
    """Display-only derivations of raw published totals, matching add_event_rates."""
    r=dict(row)
    r['minutes']=quotient(r.get('seconds'),60)
    a,b=r.get('points_for'),r.get('points_against')
    r['plus_minus']=a-b if number(a) and number(b) else None
    a,b=r.get('off_possession_seconds'),r.get('def_possession_seconds')
    r['sample_minutes']=quotient(a+b,60) if number(a) and number(b) else None
    for p,rating in (('off_','ortg'),('def_','drtg')):
        for k in ('fg2','fg3','ft'):
            r[p+k+'_pct']=quotient(r.get(p+k+'_made'),r.get(p+k+'_attempted'),100)
        r[rating]=quotient(r.get(p+'points'),r.get(p+'possessions'),100)
    a,b=r['ortg'],r['drtg'];r['net_rating']=a-b if number(a) and number(b) else None
    return r
