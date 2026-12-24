"""Read-only retrospective strength views. Preserve model eligibility and component IDs."""
from math import isfinite, isclose
from .queries import PageQuery, QueryInputError
from .interactive_tables import collect_pages
from .competition_overview import publication_token
from ..metric_display import coverage_message

RATINGS = ('adjusted_ortg','adjusted_drtg','adjusted_net_rating')
TEAM = ('competition_id','organisation_id','component_id','component_teams','component_baseline','rating_status','scheduled_games','reference_games','reference_coverage_pct',*RATINGS,'sos_status','sos_games','sos_coverage_pct',*('sos_opp_'+k for k in RATINGS))
GAME = ('competition_id','game_id','organisation_id','opp_organisation_id','full_component_id','reference_component_id','reference_component_teams','opp_reference_games','sos_status',*('opp_'+k for k in RATINGS),*(m+'_'+k for m in ('ts','efg') for k in ('status','expected_pct','prior_pct','reference_games','reference_scheduled_games','reference_denominator')))
PLAYER = ('competition_id','player_id','games_played','base_status','sos_status','sos_matched_games','sos_matched_minutes','sos_verified_minutes','sos_minutes_coverage_pct',*('sos_opp_'+k for k in RATINGS),*(m+'_'+k for m in ('ts','efg') for k in ('status','matched_games','matched_denominator','total_observed_denominator','exposure_coverage_pct','matched_observed_pct','expected_pct','above_opponent_expected_pp','opponent_adjusted_pct')),'ts_opponent_adjusted_added_points')
NAMES = ('competition_id','player_id','first_name','last_name','organisation_id','organisation_ids','team_count','team_codes','position_exact')
VIEWS = {'teams':'Adjusted team ratings & schedule strength','games':'Opponent context by game','players':'Opponent-adjusted player shooting'}
SPECS = {'teams':('strength_team_ratings',TEAM,('organisation_id',)), 'games':('strength_game_context',GAME,('game_id','organisation_id')), 'players':('strength_player_adjustments',PLAYER,('player_id',))}


def requests(comp,view,org=0,player=0,game=0):
    if any(type(x) is not int or not 0<=x<10**18 for x in (comp,org,player,game)) or not comp or view not in SPECS or (player and not org) or (game and (org or player)):
        raise QueryInputError('Invalid strength scope.')
    if (view=='teams' and (player or game)) or (view=='games' and player) or (view=='players' and (game or (org and not player))):
        raise QueryInputError('Unsupported strength view for this scope.')
    table,cols,keys=SPECS[view]
    # Player adjustments are competition-wide, pooled across teams. Do not filter by organisation.
    filters=tuple((k,'=',v) for k,v in (('organisation_id',org if view!='players' else 0),('player_id',player),('game_id',game)) if v)
    q=PageQuery('schedule_strength',table,(comp,),cols,tuple((k,'asc') for k in keys),filters,page_size=200)
    result={'strength':q}
    if view=='players':
        result['names']=PageQuery('scouting','scouting_player_profiles',(comp,),NAMES,(('player_id','asc'),),filters,page_size=200)
    return result


def numeric(v):return type(v) in (int,float) and isfinite(v)
def positive(v):return numeric(v) and v>0

def validate(page,q):
    if page.job!=q.job or page.table!=q.table or len(page.coverage)!=1 or page.coverage[0].get('competition_id')!=q.competitions[0] or page.has_more or page.offset!=0:
        raise QueryInputError('Unexpected strength result scope.')
    if page.coverage[0].get('missing_columns'):
        raise QueryInputError('Publication lacks required strength columns.')
    if not publication_token(page):
        if page.rows:raise QueryInputError('Unverified strength rows.')
        return []
    keys=tuple(k for k,_ in q.order_by);seen=set()
    for r in page.rows:
        if r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters):raise QueryInputError('Strength row identity mismatch.')
        key=tuple(r.get(k) for k in keys)
        if any(not positive(x) or int(x)!=x for x in key) or key in seen:raise QueryInputError('Duplicate or invalid strength identity.')
        seen.add(key)
        if q.table=='strength_team_ratings' and r.get('rating_status')=='ELIGIBLE':
            o,d,n=(r.get(k) for k in RATINGS)
            if not all(numeric(v) for v in (o,d,n)) or not isclose(o-d,n,abs_tol=1e-7):raise QueryInputError('Inconsistent adjusted team ratings.')
        if q.table=='strength_player_adjustments':
            for m in ('ts','efg'):
                if r.get(m+'_status')=='ELIGIBLE':
                    a,b,d,den=(r.get(m+'_'+k) for k in ('matched_observed_pct','expected_pct','above_opponent_expected_pp','matched_denominator'))
                    if not all(numeric(v) for v in (a,b,d)) or not positive(den) or not isclose(a-b,d,abs_tol=1e-7):raise QueryInputError('Inconsistent matched shooting adjustment.')
    return page.rows


def display_row(r,view):
    """Never display ineligible model estimates (full team fit can publish them)."""
    r=dict(r)
    groups=[]
    if view=='teams':groups=[('rating_status',(*RATINGS,'component_baseline')),('sos_status',tuple('sos_opp_'+k for k in RATINGS))]
    elif view=='games':groups=[('sos_status',tuple('opp_'+k for k in RATINGS)),*((m+'_status',(m+'_expected_pct',m+'_prior_pct')) for m in ('ts','efg'))]
    else:groups=[('sos_status',tuple('sos_opp_'+k for k in RATINGS)),*((m+'_status',tuple(m+'_'+k for k in ('matched_observed_pct','expected_pct','above_opponent_expected_pp','opponent_adjusted_pct'))+(('ts_opponent_adjusted_added_points',) if m=='ts' else ())) for m in ('ts','efg'))]
    for status,keys in groups:
        for k in keys:
            if r.get(status)!='ELIGIBLE' or not numeric(r.get(k)):r[k]=None
    return r


def load(service,comp,view,org=0,player=0,game=0):
    qs=requests(comp,view,org,player,game)
    def work(session):return {k:collect_pages(q,lambda p:service._read(session,p)) for k,q in qs.items()}
    pages,*_=service._run(work)
    data={k:validate(p,qs[k]) for k,p in pages.items()}
    names={r['player_id']:r for r in data.get('names',[])}
    rows=[display_row(r,view) for r in data['strength']]
    if view=='players':
        # Team-specific links are only valid when the pooled player has one verified organisation.
        from .scouting_discovery import organisations
        for r in rows:
            n=names.get(r['player_id'],{});r['name']=' '.join(str(n.get(k) or '') for k in ('first_name','last_name')).strip() or f'Player {r["player_id"]}'
            r['team_codes']=n.get('team_codes');r['position']=n.get('position_exact');r['organisations']=organisations(n) if n else []
    return rows, {k:coverage_message(p.summary,p.source_freshness,p.coverage) for k,p in pages.items()}
