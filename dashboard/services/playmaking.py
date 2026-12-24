"""Read published playmaking facts; directed links are not all passes."""
from math import isfinite, isclose
from .queries import PageQuery, QueryInputError
from .interactive_tables import collect_pages
from .possession_explorer import section
from analytics.playmaking_stats import TO_TYPES, FOUL_TYPES

BASE=('competition_id','organisation_id','team_code')
RATES=('fg_assisted_pct','fg2_assisted_pct','fg3_assisted_pct','assist_turnover_ratio','fouls_drawn_per40')
COUNTS=('assists','linked_assists','unlinked_assists','fg_assists','ft_assists','assist_points_created','assisted_fg2_received','assisted_fg3_received','assisted_ft_points_received','turnovers','steal_linked_turnovers','fouls','fouls_drawn')
EDGE=('assists','points_created','fg2_made','fg3_made','ft_made')
TYPES=tuple('to_'+k for k in TO_TYPES)+tuple('foul_'+k for k in FOUL_TYPES)
EVENT=('game_id','event_index','period_number','clock_seconds','elapsed_seconds','player_id','action_code','description','reference_ok','own_lineup_known','points','assist_receiver_id','assist_context','assist_points_created','assist_target_events','assist_source_zone','assist_geometry_zone','linked_passer_id','fg_assist_status','turnover_type','foul_type','linked_stealer_id','score_a_before','score_b_before','clutch')
VIEWS={'stats':'Creation & assisted shooting','types':'Turnover & foul types','network':'Assist network','events':'Event log'}
CONTEXTS={'FG':'Field-goal links (including any linked FT)','FT':'Free-throw-only links'}


def requests(comp,org=0,player=0,game=0,view='stats',context='FG'):
    if any(type(x) is not int or not 0<=x<10**18 for x in (comp,org,player,game)) or not comp or (player and not org) or (game and (org or player)) or view not in VIEWS or context not in CONTEXTS:
        raise QueryInputError('Invalid playmaking scope.')
    if (view=='events' and not game) or (view=='network' and not (org or game)):
        raise QueryInputError('Select a team or game for this view.')
    filters=tuple((k,'=',v) for k,v in (('organisation_id',org),('game_id',game)) if v)
    suffix='game' if game else 'competition'; extra=('game_id',) if game else ()
    if view in ('stats','types'):
        counts=COUNTS if view=='stats' else ('turnovers','fouls')+TYPES
        rates=RATES if view=='stats' else ()
        cols=BASE+extra+('kind','player_id','first_name','last_name','sample')+counts+rates+tuple(k+s for k in rates for s in ('_numerator','_denominator'))
        if not game:cols+=('games',)+tuple(k+'_covered_games' for k in (counts if view=='stats' else ('turnovers','fouls')))+tuple(k+'_denominator_covered_games' for k in rates)
        filters+=(('sample','=','all'),)
        if player:filters+=(('player_id','=',player),('kind','=','player'))
        elif not (org or game):filters+=(('kind','=','team'),)
        order=('organisation_id','kind','player_id'); table='playmaking_'+suffix+'_stats'
    elif view=='network':
        cols=BASE+extra+('passer_id','receiver_id','context','passer_first_name','passer_last_name','receiver_first_name','receiver_last_name')+EDGE
        if not game:cols+=('games','reference_eligible_team_games')
        filters+=(('context','=',context),);order=('organisation_id','passer_id','receiver_id','context');table='assist_network_'+suffix+'_stats'
    else:
        cols=BASE+EVENT;order=('event_index',);table='playmaking_events'
    def query(f):return PageQuery('playmaking',table,(comp,),cols,tuple((k,'asc') for k in order),f,page_size=200)
    if player and view=='network':
        return [('outgoing',query(filters+(('passer_id','=',player),))),('incoming',query(filters+(('receiver_id','=',player),('passer_id','!=',player))))]
    return [(view,query(filters))]


def count(v):return type(v) in (int,float) and isfinite(v) and v>=0 and int(v)==v


def validate(view,rows):
    for r in rows:
        if not count(r.get('organisation_id')) or not r['organisation_id']:raise QueryInputError('Invalid team identity.')
        if view=='network':
            if any(not count(r.get(k)) or not r[k] for k in ('passer_id','receiver_id','assists')) or r.get('context') not in CONTEXTS or any(not count(r.get(k)) for k in EDGE):raise QueryInputError('Invalid assist edge.')
            if r['points_created']!=2*r['fg2_made']+3*r['fg3_made']+r['ft_made']:raise QueryInputError('Assist points disagree with linked scoring.')
            if (r['context']=='FT' and (r['fg2_made'] or r['fg3_made'])) or (r['context']=='FG' and not (r['fg2_made'] or r['fg3_made'])):raise QueryInputError('Assist context disagrees with linked scoring.')
            if 'games' in r and (not count(r['games']) or not count(r.get('reference_eligible_team_games')) or not 0<r['games']<=r['reference_eligible_team_games']):raise QueryInputError('Invalid assist edge coverage.')
        elif view in ('stats','types'):
            if not count(r.get('player_id')) or r.get('kind') not in ('player','team') or (r['player_id']==0)!=(r['kind']=='team'):raise QueryInputError('Invalid playmaking identity.')
            for k in COUNTS if view=='stats' else ('turnovers','fouls')+TYPES:
                if r.get(k) is not None and not count(r[k]):raise QueryInputError('Invalid playmaking count.')
            if 'games' in r:
                if not count(r['games']) or not r['games']:raise QueryInputError('Invalid game count.')
                for k,v in r.items():
                    if k.endswith('_covered_games') and (not count(v) or v>r['games']):raise QueryInputError('Invalid covered games.')
            if view=='stats':
                for k in RATES:
                    n,d,v=(r.get(k+s) for s in ('_numerator','_denominator',''))
                    scale=100 if k.endswith('_pct') else 2400 if k=='fouls_drawn_per40' else 1
                    if n is not None and not count(n) or d is not None and not count(d):raise QueryInputError('Invalid rate components.')
                    if k.endswith('_pct') and n is not None and d is not None and n>d:raise QueryInputError('Assisted shots exceed matched makes.')
                    if n is None or not d:
                        if v is not None:raise QueryInputError('Rate lacks matched components.')
                    elif type(v) not in (int,float) or not isfinite(v) or not isclose(v,scale*n/d,rel_tol=1e-8,abs_tol=1e-8):raise QueryInputError('Rate disagrees with matched components.')
        else:
            if not count(r.get('event_index')) or not count(r.get('period_number')) or not r['period_number'] or not count(r.get('elapsed_seconds')) or not count(r.get('clock_seconds')) or r.get('fg_assist_status') not in (None,'LINKED','UNASSISTED','UNKNOWN'):raise QueryInputError('Invalid playmaking event.')


def assemble(qs,pages,view):
    if len(qs)!=len(pages):raise QueryInputError('Incomplete playmaking response.')
    # The shared section helper accepts equality filters; handle the disjoint incoming edge filter explicitly.
    from dataclasses import replace
    sections=[]
    for (_,q),p in zip(qs,pages):
        s=section(p,replace(q,filters=tuple(f for f in q.filters if f[1]=='=')))
        if any(r.get(k)==v for k,op,v in q.filters if op=='!=' for r in s['rows']):raise QueryInputError('Unexpected incoming link identity.')
        sections.append(s)
    if len({s['receipt'] for s in sections})>1:raise QueryInputError('Inconsistent playmaking publication.')
    rows=[r for s in sections for r in s['rows']]
    if len(rows)>2000:raise QueryInputError('More than 2,000 rows; no partial display.')
    validate(view,rows)
    return dict(rows=rows,message=' | '.join(dict.fromkeys(s['message'] for s in sections)),receipt=sections[0]['receipt'])


def load(service,comp,org=0,player=0,game=0,view='stats',context='FG'):
    qs=requests(comp,org,player,game,view,context)
    pages,_,_,_=service._run(lambda session:tuple(collect_pages(q,lambda p:service._read(session,p)) for _,q in qs))
    return assemble(qs,pages,view)


def label(r,role):
    return (' '.join(str(r[k]) for k in (role+'_first_name',role+'_last_name') if r.get(k)) or 'Player')+' · '+str(r[role+'_id'])


def unassisted(r,rate):
    """Complement within matched classification sample only; unknown stays null."""
    if rate not in ('fg_assisted_pct','fg2_assisted_pct','fg3_assisted_pct'):
        raise QueryInputError('Invalid assisted shooting rate.')
    n,d=r.get(rate+'_numerator'),r.get(rate+'_denominator')
    return d-n if count(n) and count(d) and n<=d else None
