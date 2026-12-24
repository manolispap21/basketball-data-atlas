"""Read published ON/OFF and observed player opportunity samples, never impute OFF."""
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .lineup_explorer import METHODS, positive, threshold
from .grid_queries import competition_id, block_status
from .competition_overview import publication_token
from .team_opponents import TACTICAL, tactical_display, quotient

VIEWS = {'onoff':'Team ratings · ON / OFF', 'event':'Observed on-court role rates',
         'production':'Observed production / 100', 'shooting':'Observed shooting / 100 & usage',
         'shot_event':'Team & opponent shooting · ON / OFF (events)',
         'shot_possession':'Team & opponent shooting · ON / OFF (supported possessions)',
         'position_group':'Opponent positions · ON / OFF (G/F/C)',
         'position_declared':'Opponent positions · ON / OFF (declared)'}
ROLE = {'on_event_usage_proxy_pct':'Usage proxy %', 'on_event_fg_ast_pct':'FG assist %',
        'on_event_oreb_pct':'ORB%', 'on_event_dreb_pct':'DRB%', 'on_event_treb_pct':'TRB%',
        'on_event_blk_per100_opp_fga':'BLK / 100 opp FGA', 'on_event_blk_2pa_pct':'Linked BLK / opp 2PA %'}
PRODUCTION = {'supported_full_'+k+'_per100':label+' / 100' for k,label in (
    ('points','PTS'),('reb_total','REB'),('oreb','ORB'),('dreb','DRB'),('assists','AST'),('steals','STL'),('blocks','BLK'),('turnovers','TOV'))}
PRODUCTION.update(supported_full_stl_pct='STL / 100 def poss.')
SHOOTING = {'supported_full_'+k+'_per100':label+' / 100' for k,label in (
    ('fg_made','FGM'),('fg_attempted','FGA'),('fg2_made','2PM'),('fg2_attempted','2PA'),('fg3_made','3PM'),('fg3_attempted','3PA'),('ft_made','FTM'),('ft_attempted','FTA'))}
SHOOTING.update(supported_full_usage_proxy_pct='Supported usage proxy %')
RATE_GROUPS={'event':ROLE,'production':PRODUCTION,'shooting':SHOOTING}
BASE=('competition_id','organisation_id','player_id')
EXPOSURE=('on_seconds','reported_seconds','team_known_time_pct','supported_off_possessions','supported_def_possessions','eligible_off_possessions','eligible_def_possessions')
STINT=('on_minutes','off_minutes','on_plus_minus','off_plus_minus','on_plus_minus_per40','off_plus_minus_per40','plus_minus_per40_diff','unknown_seconds','known_time_pct')


def impact_query(comp,org,player,game,view,level,method,period=None):
    comp=competition_id(comp)
    for i in (org,player,game):
        if i!=0 or type(i) is not int: positive(i)
    if (game and (org or player)) or (not game and not org) or (player and not org):
        raise QueryInputError('Select a team/player edition or a game.')
    if not isinstance(view,str) or not isinstance(method,str) or view not in VIEWS or method not in METHODS or level not in ('competition','game','period'):
        raise QueryInputError('Invalid impact view or sample.')
    if (game and level=='competition') or (not game and level=='period') or (not game and not player and level!='competition'):
        raise QueryInputError('Unsupported impact scope.')
    if level=='period':
        if type(period) is not int or not 1<=period<=100 or view!='onoff': raise QueryInputError('Period requires ON/OFF ratings and a positive period number.')
    elif period is not None: raise QueryInputError('Unexpected period.')
    filters=[]
    for k,i in (('organisation_id',org),('player_id',player),('game_id',game)):
        if i: filters.append((k,'=',i))
    if period is not None: filters.append(('period_number','=',period))
    cols=BASE+ (('game_id','opponent_organisation_id','win') if level!='competition' else ('games',)) + (('period_number',) if level=='period' else ())
    order=tuple((k,'asc') for k in ('organisation_id','player_id')+ (('game_id',) if level!='competition' else ()) + (('period_number',) if level=='period' else ()))
    if view=='onoff':
        job,table='onoff',f'onoff_{level}_stats'
        cols+=('first_name','last_name','team_code')+STINT
        cols+=tuple(s+'_'+method+'_'+k for s in ('on','off') for k in ('off_possessions','def_possessions','off_points','def_points','ortg','drtg','net_rating'))
        cols+=tuple(method+'_'+k for k in ('ortg_diff','drtg_diff','net_rating_diff','off_classified_pct','def_classified_pct'))
        cols+=tuple(s+'_'+method+'_'+k for s in ('mixed','unknown') for k in ('off_possessions','def_possessions'))
        if level=='competition': cols+=('on_games','off_games','both_time_games','possession_eligible_games',method+'_both_rating_games','team_scheduled_completed_games')
        else: cols+=('possession_eligible','lineup_status','participation_conflict')
    elif view in RATE_GROUPS:
        if level=='period': raise QueryInputError('No published period-level individual rates.')
        job,table='oncourt',f'oncourt_player_{level}_stats'
        cols+=('first_name','last_name','team_code')+EXPOSURE
        for k in RATE_GROUPS[view]:
            cols+=(k,k+'_numerator',k+'_denominator')
            if level=='competition': cols+=(k+'_games',k+'_positive_exposure_games')
        if level=='competition': cols+=('possession_eligible_games',)
    elif view.startswith('shot_'):
        if not player or level!='competition': raise QueryInputError('Shooting ON/OFF is a player-edition view.')
        job,table='opponents','onoff_shooting_competition_stats'
        sample='event' if view=='shot_event' else 'supported_full_event_checked'
        filters.extend((('sample','=',sample),('size','=',1)))
        cols=BASE+tuple(k for k in TACTICAL if k not in BASE and k!='tactic')+('size',)
        order+=(('state','asc'),)
    else:
        if not player or level!='competition': raise QueryInputError('Opponent position ON/OFF is a player-edition view.')
        job,table='opponents','opponent_position_onoff_competition_stats'
        filters=[('organisation_id','=',org),('defender_player_id','=',player),('position_level','=',view.removeprefix('position_'))]
        cols=('competition_id','organisation_id','defender_player_id','position_level','position_bucket','state','games','opponent_player_seconds','points','fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted','oreb','dreb','turnovers')
        order=(('position_bucket','asc'),('state','asc'))
    return PageQuery(job,table,(comp,),cols,order,tuple(filters),page_size=MAX_ROWS)


def load_impact(service,comp,org,player,game,view,level,method,period=None):
    q=impact_query(comp,org,player,game,view,level,method,period)
    p=service.complete(q);receipt=publication_token(p)
    if p.has_more or (p.rows and not receipt): raise QueryInputError('Incomplete or unverified impact publication.')
    seen=set()
    for r in p.rows:
        if r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters):
            raise QueryInputError('Unexpected scope in impact publication.')
        positive(r.get('organisation_id'));positive(r.get('defender_player_id' if view.startswith('position_') else 'player_id'))
        if level!='competition': positive(r.get('game_id'))
        key=tuple(r.get(k) for k,_ in q.order_by)
        if None in key or key in seen: raise QueryInputError('Missing or duplicate impact identity.')
        seen.add(key)
    return p.rows if receipt else [],block_status(p),receipt


def eligible_rating_rows(rows,method,minutes,possessions):
    """For rankings only. No fallback for undefined ratings or missing exposure."""
    if method not in METHODS: raise QueryInputError('Invalid method.')
    minutes=threshold(minutes,100000);possessions=threshold(possessions,1000000,True)
    from .team_trends import number
    minima={s+'_minutes':minutes for s in ('on','off')}
    minima.update({s+'_'+method+'_'+d+'_possessions':possessions for s in ('on','off') for d in ('off','def')})
    return [r for r in rows if all(number(r.get(k)) and r[k]>=v for k,v in minima.items())]


def opponent_position_display(row):
    r=dict(row)
    r['opponent_player_minutes']=quotient(r.get('opponent_player_seconds'),60)
    r['points_per40']=quotient(r.get('points'),r.get('opponent_player_seconds'),2400)
    for k in ('fg2','fg3','ft'): r[k+'_pct']=quotient(r.get(k+'_made'),r.get(k+'_attempted'),100)
    return r
