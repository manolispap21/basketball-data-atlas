"""Read published rotation facts without reconstructing or inferring OFF time."""
import json
from collections import defaultdict
from .queries import PageQuery, QueryInputError
from .interactive_tables import collect_pages
from .competition_overview import publication_token
from ..metric_display import coverage_message
from .game_flow import nonneg, integer

BASE=('competition_id','organisation_id','team_code')
GAME=BASE+('game_id','opponent_organisation_id','win')
COUNTS=('seconds','minutes','points_for','points_against','plus_minus','period_spells','observed_entries','observed_exits','unknown_boundaries','known_team_seconds','game_seconds','starter','closer')
PLAYER=('player_id','first_name','last_name')
SPECS={
 'totals':('rotation_competition_stats',BASE+PLAYER+COUNTS+('games','minutes_per_game','known_time_pct','starter_known_games','closer_known_games','starter_pct','closer_pct'),('organisation_id','player_id')),
 'games':('rotation_game_stats',GAME+PLAYER+COUNTS+('reported_starter',),('game_id','organisation_id','player_id')),
 'spells':('rotation_spells',GAME+('player_id','period_number','start_elapsed','end_elapsed','start_reason','end_reason','seconds','minutes','points_for','points_against','plus_minus'),('organisation_id','player_id','period_number','start_elapsed','end_elapsed','start_reason','end_reason')),
 'opening':('rotation_open_close_competition',BASE+('phase','players','lineup_known','games'),('organisation_id','phase','lineup_known','players')),
 'opening_game':('rotation_open_close_game',GAME+('phase','players','lineup_known'),('game_id','organisation_id','phase')),
}


def requests(comp,org=0,player=0,game=0,view='totals'):
    if any(type(x) is not int or x<0 or x>=10**18 for x in (comp,org,player,game)) or not comp or (player and not org) or (not game and not org):
        raise QueryInputError('Invalid rotation scope.')
    if game:
        if view!='game':raise QueryInputError('Invalid game rotation view.')
        names=('games','spells','opening_game')
    else:
        if view not in ('totals','games','opening') or (player and view=='opening'):raise QueryInputError('Invalid rotation view.')
        names=(view,)
    out=[]
    for name in names:
        table,cols,order=SPECS[name]
        filters=tuple((k,'=',v) for k,v in (('organisation_id',org),('game_id',game),('player_id',player)) if v)
        out.append((name,PageQuery('rotation',table,(comp,),cols,tuple((k,'asc') for k in order),filters,page_size=200)))
    return out


def period_bounds(p):
    if not integer(p) or p<1:raise QueryInputError('Invalid period.')
    start=(p-1)*600 if p<=4 else 2400+(p-5)*300
    return start,start+(600 if p<=4 else 300)


def lineup_ids(row):
    known=row.get('lineup_known')
    if known is False or known==0:
        if row.get('players') not in (None,''):raise QueryInputError('Unknown lineup contains players.')
        return []
    if known is not True and known!=1:raise QueryInputError('Invalid opening/closing flag.')
    try: ids=json.loads(row['players'])
    except (ValueError,TypeError,KeyError):raise QueryInputError('Invalid lineup identity.') from None
    if not isinstance(ids,list) or len(ids)!=5 or any(type(x) is not int or x<=0 for x in ids) or len(set(ids))!=5:raise QueryInputError('Invalid opening/closing lineup.')
    return ids


def validate_rows(name,rows,q):
    seen=set()
    for r in rows:
        if r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters) or not nonneg(r.get('organisation_id')) or not r['organisation_id']:raise QueryInputError('Unexpected rotation identity.')
        if 'player_id' in r and (not nonneg(r['player_id']) or not r['player_id']):raise QueryInputError('Invalid rotation player ID.')
        key=tuple(r.get(k) for k,_ in q.order_by)
        # Multiple zero-duration spells can have identical bounds/reasons in the engine.
        if name!='spells' and key in seen:raise QueryInputError('Duplicate rotation identity.')
        seen.add(key)
        if name.startswith('opening'):
            if r.get('phase') not in ('opening','closing'):raise QueryInputError('Invalid lineup phase.')
            lineup_ids(r)
            if name=='opening' and (not nonneg(r.get('games')) or not r['games']):raise QueryInputError('Invalid lineup sample.')
        else:
            if not all(nonneg(r.get(k)) for k in ('seconds','points_for','points_against')) or r.get('plus_minus')!=r['points_for']-r['points_against']:raise QueryInputError('Invalid rotation counts.')
            if name=='spells':
                lo,hi=period_bounds(r.get('period_number'));a,b=r.get('start_elapsed'),r.get('end_elapsed')
                if not all(nonneg(v) for v in (a,b)) or not lo<=a<=b<=hi or b-a!=r['seconds']:raise QueryInputError('Invalid spell duration.')
                if r.get('start_reason') not in ('PERIOD_START','OBSERVED_ENTRY','UNKNOWN') or r.get('end_reason') not in ('PERIOD_END','OBSERVED_EXIT','UNKNOWN'):raise QueryInputError('Invalid spell boundary.')
            else:
                if not all(nonneg(r.get(k)) for k in ('known_team_seconds','game_seconds','period_spells','observed_entries','observed_exits','unknown_boundaries')) or not r['seconds']<=r['known_team_seconds']<=r['game_seconds']:raise QueryInputError('Invalid rotation coverage.')
                if name=='games':
                    if r['game_seconds']<2400 or (r['game_seconds']-2400)%300 or any(r.get(k) not in (None,0,1) for k in ('starter','closer','reported_starter')):raise QueryInputError('Invalid game rotation summary.')
                else:
                    if not nonneg(r.get('games')) or not r['games']:raise QueryInputError('Invalid rotation game sample.')
                    for phase in ('starter','closer'):
                        known=r.get(phase+'_known_games');count=r.get(phase)
                        if not nonneg(known) or known>r['games'] or (known and (not nonneg(count) or count>known)) or (not known and count not in (None,0)):raise QueryInputError('Invalid known-game denominator.')


def unknown_intervals(spells,org,duration):
    """Positive-duration spells cover all five known players or none."""
    changes=defaultdict(int);changes[0]=0;changes[duration]=0
    for s in spells:
        if s['organisation_id']==org and s['seconds']>0:
            changes[s['start_elapsed']]+=1;changes[s['end_elapsed']]-=1
    count=0;last=0;gaps=[]
    for t,delta in sorted(changes.items()):
        if t>last:
            if count not in (0,5):raise QueryInputError('Incomplete known lineup interval.')
            if count==0:gaps.append((last,t))
        count+=delta;last=t
    if count!=0:raise QueryInputError('Unclosed rotation intervals.')
    return gaps


def validate_game(sections):
    rows=sections['games']['rows'];spells=sections['spells']['rows'];opening=sections['opening_game']['rows']
    if not rows and not spells and not opening:return None
    if not all(sections[k]['receipt'] for k in ('games','spells','opening_game')):return None
    lookup={(r['organisation_id'],r['player_id']):r for r in rows}; groups=defaultdict(list); teams=defaultdict(list)
    for r in rows:teams[r['organisation_id']].append(r)
    if not rows or len(teams)>2:raise QueryInputError('Invalid game rotation teams.')
    durations={r['game_seconds'] for r in rows}
    if len(durations)!=1:raise QueryInputError('Inconsistent game duration.')
    duration=next(iter(durations))
    for s in spells:
        k=(s['organisation_id'],s['player_id'])
        if k not in lookup or s['end_elapsed']>duration:raise QueryInputError('Spell outside published player/game scope.')
        groups[k].append(s)
    for k,r in lookup.items():
        ss=sorted(groups[k],key=lambda s:(s['start_elapsed'],s['end_elapsed']))
        end=0
        for s in ss:
            if s['seconds'] and s['start_elapsed']<end:raise QueryInputError('Overlapping player spells.')
            end=max(end,s['end_elapsed'])
        if len(ss)!=r['period_spells'] or any(sum(s[c] for s in ss)!=r[c] for c in ('seconds','points_for','points_against')):raise QueryInputError('Spell totals disagree with rotation summary.')
    for org,rs in teams.items():
        known={r['known_team_seconds'] for r in rs}
        if len(known)!=1 or sum(r['seconds'] for r in rs)!=5*next(iter(known)):raise QueryInputError('Player seconds disagree with known lineup time.')
        gaps=unknown_intervals(spells,org,duration)
        if duration-sum(b-a for a,b in gaps)!=next(iter(known)):raise QueryInputError('Known lineup intervals disagree with coverage.')
        lineups=[r for r in opening if r['organisation_id']==org]
        if {r['phase'] for r in lineups}!={'opening','closing'} or len(lineups)!=2:raise QueryInputError('Missing opening/closing row.')
        for l in lineups:
            ids=lineup_ids(l);field='starter' if l['phase']=='opening' else 'closer'
            if not set(ids)<={r['player_id'] for r in rs} or any(r[field]!=(int(r['player_id'] in ids) if ids else None) for r in rs):raise QueryInputError('Opening/closing lineup disagrees with player flags.')
    if any(r['organisation_id'] not in teams for r in opening):raise QueryInputError('Unexpected opening/closing team.')
    return duration


def load(service,comp,org=0,player=0,game=0,view='totals'):
    qs=requests(comp,org,player,game,view)
    pages,_,_,_=service._run(lambda session:tuple(collect_pages(q,lambda p:service._read(session,p)) for _,q in qs))
    sections={}
    for (name,q),page in zip(qs,pages):
        token=publication_token(page)
        if len(page.coverage)!=1 or page.coverage[0].get('competition_id')!=comp:raise QueryInputError('Unexpected rotation coverage.')
        rows=page.rows if token else []
        validate_rows(name,rows,q)
        sections[name]=dict(rows=rows,receipt=token,message=coverage_message(page.summary,page.source_freshness,page.coverage))
    if len({s['receipt'] for s in sections.values() if s['receipt']})>1:raise QueryInputError('Inconsistent rotation publication.')
    duration=validate_game(sections) if game else None
    return dict(sections=sections,duration=duration)
