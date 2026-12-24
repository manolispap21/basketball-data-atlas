"""Read published clutch facts. Event scoring/time and possession ratings differ."""
import json
from dataclasses import replace
from math import isclose, isfinite
from .queries import PageQuery, QueryInputError
from .interactive_tables import collect_pages
from .possession_explorer import section
from .game_flow import nonneg

BASE=('competition_id','organisation_id','team_code')
GAME=('game_id','opponent_organisation_id','win')
COUNTS=('seconds','points_for','points_against','off_possessions','def_possessions','off_possession_points','def_possession_points')
RATES=('minutes','plus_minus','ortg','drtg','net_rating')
SHOT=('fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted','points','fg_made','fg_attempted','fg_pct','fg2_pct','fg3_pct','ft_pct','efg_pct','ts_pct')
COVERAGE_COUNTS=('event_sample_games','possession_eligible_games','possession_sample_games')
QUALITY=('competition_id','game_id','organisation_id','team_side','clutch_eligible','clutch_reason','stint_eligible','possession_eligible')
VIEWS={'team':'Team clutch performance','players':'Player on-court performance','lineups':'Five-player lineups','shooting':'Player clutch shooting','team_log':'Team game log','player_log':'Player on-court game log','shooting_log':'Player shooting game log','periods':'Team clutch by period','coverage':'Game quality / eligibility'}


def views(org=0,player=0,game=0):
    if game:return ('team','players','lineups','shooting','periods','coverage')
    if player:return ('players','shooting','player_log','shooting_log')
    if org:return ('team','players','lineups','shooting','team_log','player_log','shooting_log')
    return ('team','players','shooting')


def requests(comp,org=0,player=0,game=0,view='team'):
    if any(type(x) is not int or not 0<=x<10**18 for x in (comp,org,player,game)) or not comp or (player and not org) or (game and (org or player)) or view not in views(org,player,game):
        raise QueryInputError('Invalid clutch scope/view.')
    filt=tuple((k,'=',v) for k,v in (('organisation_id',org),('game_id',game)) if v)
    per_game=bool(game or view.endswith('_log'));period=view=='periods'
    if view=='coverage':
        return [('quality',PageQuery('rotation','rotation_analytics_quality',(comp,),QUALITY,(('game_id','asc'),('team_side','asc')),filt,page_size=200,diagnostics=True))]
    if view.startswith('shooting'):
        table='clutch_player_shooting_'+('game' if per_game else 'competition')+'_stats'
        cols=BASE+(GAME if per_game else ())+('player_id','games')+SHOT
        order=(('game_id',) if per_game else ())+('organisation_id','player_id')
        if player:filt+=(('player_id','=',player),)
    else:
        table='clutch_'+('period' if period else 'game' if per_game else 'competition')+'_stats'
        cols=BASE+(GAME if per_game else ())+('kind','group')+(('period_number',) if period else ('games',))+COUNTS+RATES
        order=(('game_id',) if per_game else ())+('organisation_id','kind','group')+(('period_number',) if period else ())
        kind='lineup' if view=='lineups' else 'player' if view in ('players','player_log') else 'team'
        filt+=(('kind','=',kind),)
        if player:filt+=(('group','=',str(player)),)
    out=[('stats',PageQuery('rotation',table,(comp,),cols,tuple((k,'asc') for k in order),filt,page_size=200))]
    if not per_game and not view.startswith('shooting'):
        # Newer publications expose matched game counts; older ones remain usable.
        out.append(('coverage_counts',PageQuery('rotation',table,(comp,),BASE+('kind','group')+COVERAGE_COUNTS,tuple((k,'asc') for k in order),filt,page_size=200)))
    if game:out+=requests(comp,game=game,view='coverage')
    return out


def positive(v):return nonneg(v) and v>0


def ids(r):
    """Strict identities; group is a player ID string or canonical JSON five."""
    k,g=r.get('kind'),r.get('group')
    if k=='team' and g=='':return ()
    if k=='player' and isinstance(g,str) and g.isascii() and g.isdigit() and len(g)<=18 and int(g)>0 and str(int(g))==g:return (int(g),)
    if k=='lineup' and isinstance(g,str):
        try:p=json.loads(g)
        except (ValueError,TypeError,RecursionError):p=None
        if isinstance(p,list) and len(p)==5 and all(type(x) is int and x>0 for x in p) and p==sorted(set(p)):return tuple(p)
    raise QueryInputError('Invalid clutch group identity.')


def check(r,key,expected):
    v=r.get(key)
    if expected is None:
        if v is None:return
    elif type(v) in (int,float) and isfinite(v) and isclose(v,expected,rel_tol=1e-8,abs_tol=1e-8):return
    raise QueryInputError('Clutch metric disagrees with counts: '+key)


def ratio(n,d,scale=100):return scale*n/d if d else None


def validate_stats(rows,shooting=False):
    for r in rows:
        if not positive(r.get('organisation_id')):raise QueryInputError('Invalid clutch team.')
        if 'game_id' in r and (not positive(r.get('game_id')) or not positive(r.get('opponent_organisation_id')) or r['opponent_organisation_id']==r['organisation_id'] or r.get('win') not in (0,1)):raise QueryInputError('Invalid clutch game identity.')
        if 'games' in r and (not positive(r['games']) or ('game_id' in r and r['games']!=1)):raise QueryInputError('Invalid clutch game count.')
        if shooting:
            if not positive(r.get('player_id')) or any(not nonneg(r.get(k)) for k in SHOT[:9]):raise QueryInputError('Invalid shooting counts.')
            for k in ('fg2','fg3','ft','fg'):
                m,a=r[k+'_made'],r[k+'_attempted']
                if m>a:raise QueryInputError('Made exceeds attempts.')
                check(r,k+'_pct',ratio(m,a))
            if r['fg_made']!=r['fg2_made']+r['fg3_made'] or r['fg_attempted']!=r['fg2_attempted']+r['fg3_attempted'] or r['points']!=2*r['fg2_made']+3*r['fg3_made']+r['ft_made']:raise QueryInputError('Clutch shooting totals disagree.')
            check(r,'efg_pct',ratio(r['fg_made']+.5*r['fg3_made'],r['fg_attempted']))
            check(r,'ts_pct',ratio(r['points'],2*(r['fg_attempted']+.44*r['ft_attempted'])))
        else:
            ids(r)
            if any(not nonneg(r.get(k)) for k in COUNTS):raise QueryInputError('Invalid clutch counts.')
            if 'period_number' in r and (not positive(r['period_number']) or r['period_number']<4 or r['seconds']>300):raise QueryInputError('Invalid clutch period/time.')
            check(r,'minutes',r['seconds']/60);check(r,'plus_minus',r['points_for']-r['points_against'])
            o=ratio(r['off_possession_points'],r['off_possessions']);d=ratio(r['def_possession_points'],r['def_possessions'])
            check(r,'ortg',o);check(r,'drtg',d);check(r,'net_rating',o-d if o is not None and d is not None else None)
            if (not r['off_possessions'] and r['off_possession_points']) or (not r['def_possessions'] and r['def_possession_points']):raise QueryInputError('Possession points without possessions.')


def validate_quality(rows):
    for r in rows:
        if not positive(r.get('game_id')) or r.get('team_side') not in ('A','B') or any(r.get(k) not in (0,1) for k in ('clutch_eligible','stint_eligible','possession_eligible')):raise QueryInputError('Invalid clutch quality row.')
        if r.get('clutch_eligible') and not positive(r.get('organisation_id')):raise QueryInputError('Eligible clutch row has no team.')


def assemble(qs,pages,view):
    if len(qs)!=len(pages):raise QueryInputError('Incomplete clutch response.')
    if any((p.job,p.table)!=(q.job,q.table) for (_,q),p in zip(qs,pages)):raise QueryInputError('Unexpected clutch table.')
    sections={name:section(p,q) for (name,q),p in zip(qs,pages)}
    if len({s['receipt'] for s in sections.values() if s['receipt']})>1:raise QueryInputError('Inconsistent clutch publication.')
    quality=sections.get('quality',{}).get('rows',[]);validate_quality(quality)
    stats=sections.get('stats',{}).get('rows',[]);validate_stats(stats,view.startswith('shooting'))
    optional=sections.get('coverage_counts')
    if optional and optional['receipt']:
        key=lambda r:(r['organisation_id'],r['kind'],r['group'])
        counts={key(r):r for r in optional['rows']}
        if set(counts)!={key(r) for r in stats}:raise QueryInputError('Clutch coverage identities disagree.')
        for r in stats:
            c=counts[key(r)]
            if any(not nonneg(c.get(k)) or c[k]>r['games'] for k in COVERAGE_COUNTS) or c['possession_sample_games']>c['possession_eligible_games']:raise QueryInputError('Invalid clutch coverage counts.')
            r.update({k:c[k] for k in COVERAGE_COUNTS})
    if quality:
        eligible={r['organisation_id']:r for r in quality if r['clutch_eligible']}
        for r in stats:
            q=eligible.get(r['organisation_id'])
            if q is None:raise QueryInputError('Clutch row for ineligible game/team.')
            if not view.startswith('shooting'):
                if r['kind'] in ('player','lineup') and not q['stint_eligible']:raise QueryInputError('Clutch lineup row without eligible stints.')
                if (r['off_possessions'] or r['def_possessions']) and not q['possession_eligible']:raise QueryInputError('Clutch possession row without eligible possessions.')
    return sections


def load(service,comp,org=0,player=0,game=0,view='team'):
    qs=requests(comp,org,player,game,view)
    def read_all(session):
        from analytics.materialization.access import AccessError
        pages=[]
        for name,q in qs:
            try:
                p=service._read(session,q) if q.diagnostics else collect_pages(q,lambda p:service._read(session,p))
            except AccessError as exc:
                # AccessSession rejects unknown columns on a single-edition
                # read (rather than returning a missing_columns row). Only
                # tolerate specifically missing *optional* fields. Never
                # suppress integrity, I/O, or required-schema errors.
                if name!='coverage_counts' or str(exc) not in {'Unknown column: '+k for k in COVERAGE_COUNTS}:raise
                base=pages[0]
                p=replace(base,rows=[],has_more=False,coverage=[dict(c,missing_columns=[str(exc).split(': ',1)[1]]) for c in base.coverage])
            pages.append(p)
        return tuple(pages)
    pages,_,_,_=service._run(read_all)
    return assemble(qs,pages,view)
