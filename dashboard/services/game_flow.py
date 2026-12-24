"""Bounded one-game reads of published flow and spatial shot facts."""
from .queries import PageQuery, QueryInputError, MAX_ROWS
from .interactive_tables import collect_pages
from .competition_overview import publication_token
from ..metric_display import coverage_message
from math import isfinite

IDENTITY=('competition_id','game_id')
SIDE=('organisation_id','opponent_organisation_id','team_code','team_side')
SPECS=(
 ('events','game_flow','game_flow_events',IDENTITY+('event_index','period_number','elapsed_seconds','clock_seconds','score_a_before','score_b_before','points_a','points_b','score_a_after','score_b_after'),('event_index',)),
 ('summary','game_flow','game_flow_summary',IDENTITY+SIDE+('largest_lead','largest_deficit','final_margin','lead_changes','ties_after_opening','leading_seconds','trailing_seconds','tied_seconds','largest_unanswered_run','largest_unanswered_run_allowed'),('team_side',)),
 ('runs','game_flow','game_flow_runs',IDENTITY+SIDE+('first_event_index','last_event_index','start_elapsed','end_elapsed','start_period','end_period','score_a_before','score_b_before','score_a_after','score_b_after','points','scoring_events'),('first_event_index',)),
 ('shots','shots','shot_events',IDENTITY+('event_index','period_number','elapsed_seconds','clock_seconds','organisation_id','opponent_organisation_id','team_code','player_id','player_identity_verified','shot_value','made','points','source_zone','shot_style','statistic_system','shot_x','shot_y','location_available','spatial_frame','geometry_status','court_x_m_est','court_y_m_est','shot_distance_m_est','geometry_zone'),('event_index',)),
 ('calibration','shots','shot_spatial_calibration',IDENTITY+('frame_eligible','frame_reason'),('game_id',)),
)
FRAME='FIBA_GAMEPAGE_280_EMPIRICAL_V1'

def queries(comp,game):
    if any(type(x) is not int or not 0<x<10**18 for x in (comp,game)):
        raise QueryInputError('Invalid game identity.')
    return tuple(PageQuery(job,table,(comp,),cols,tuple((k,'asc') for k in order), (('game_id','=',game),),page_size=MAX_ROWS,diagnostics=name=='calibration') for name,job,table,cols,order in SPECS)

def checked(p,q):
    if len(p.coverage)!=1 or p.coverage[0].get('competition_id')!=q.competitions[0]:raise QueryInputError('Unexpected game coverage.')
    c=p.coverage[0]
    token=publication_token(p)
    if q.diagnostics and c.get('availability')=='DIAGNOSTIC' and not c.get('missing_columns'):
        t=c.get('receipt_sha256');token=t if isinstance(t,str) and t else None
    if p.has_more:raise QueryInputError('Incomplete game table; no partial display.')
    rows=p.rows if token else []
    seen=set()
    for r in rows:
        if r.get('competition_id')!=q.competitions[0] or r.get('game_id')!=q.filters[0][2]:raise QueryInputError('Unexpected game identity.')
        key=tuple(r.get(k) for k,_ in q.order_by)
        if key in seen or None in key:raise QueryInputError('Duplicate or missing event identity.')
        seen.add(key)
    return dict(rows=rows,receipt=token,message=coverage_message(p.summary,p.source_freshness,p.coverage))

def integer(v):return type(v) in (int,float) and isfinite(v) and v==int(v)
def nonneg(v):return integer(v) and v>=0

def validate_flow(events,summary,runs):
    if not events and not summary and not runs:return None
    if len(summary)!=2 or {r['team_side'] for r in summary}!={'A','B'} or not events:raise QueryInputError('Incomplete published score chain or summary.')
    a,b=sorted(summary,key=lambda r:r['team_side'])
    if a['organisation_id']==b['organisation_id'] or a['opponent_organisation_id']!=b['organisation_id'] or b['opponent_organisation_id']!=a['organisation_id']:raise QueryInputError('Inconsistent flow team IDs.')
    times=[]
    for r in (a,b):
        vals=[r[k] for k in ('leading_seconds','trailing_seconds','tied_seconds')]
        if not all(nonneg(x) for x in vals):raise QueryInputError('Invalid flow duration.')
        times.append(sum(vals))
    total=times[0]
    if total!=times[1] or total<2400 or (total-2400)%300 or a['leading_seconds']!=b['trailing_seconds'] or a['trailing_seconds']!=b['leading_seconds'] or a['tied_seconds']!=b['tied_seconds']:raise QueryInputError('Inconsistent game duration.')
    score=(0,0);prev_time=-1;prev_idx=0
    for r in events:
        keys=('event_index','period_number','elapsed_seconds','clock_seconds','score_a_before','score_b_before','points_a','points_b','score_a_after','score_b_after')
        if not all(nonneg(r[k]) for k in keys):raise QueryInputError('Invalid score event.')
        t,p,clock=r['elapsed_seconds'],r['period_number'],r['clock_seconds']
        start=(p-1)*600 if p<=4 else 2400+(p-5)*300
        length=600 if p<=4 else 300
        if p<1 or start+length>total or not start<=t<=start+length or t<prev_time or r['event_index']<=prev_idx:raise QueryInputError('Invalid flow chronology.')
        if (r['score_a_before'],r['score_b_before'])!=score or (r['points_a'] and r['points_b']):raise QueryInputError('Broken score chain.')
        score=tuple(x+r[k] for x,k in zip(score,('points_a','points_b')))
        if score!=(r['score_a_after'],r['score_b_after']):raise QueryInputError('Broken score arithmetic.')
        prev_time,prev_idx=t,r['event_index']
    if a['final_margin']!=score[0]-score[1] or b['final_margin']!=score[1]-score[0]:raise QueryInputError('Score chain and summary disagree.')
    # Compare published maximal unanswered runs to the same score event chain, never invent runs for display.
    from analytics.game_flow import scoring_runs
    expected=scoring_runs(events)
    if len(expected)!=len(runs):raise QueryInputError('Published runs and score chain disagree.')
    for x,y in zip(expected,runs):
        if any(y.get(k)!=v for k,v in x.items()) or y.get('organisation_id')!=(a if x['team_side']=='A' else b)['organisation_id']:raise QueryInputError('Published runs and score chain disagree.')
    return total

def validate_shots(rows):
    for r in rows:
        if not all(nonneg(r[k]) for k in ('event_index','period_number','elapsed_seconds','clock_seconds','organisation_id','opponent_organisation_id','shot_value','points')) or min(r['event_index'],r['period_number'],r['organisation_id'],r['opponent_organisation_id'])<=0 or r['organisation_id']==r['opponent_organisation_id'] or r['shot_value'] not in (2,3) or r['made'] not in (0,1) or r['points']!=r['shot_value']*r['made']:raise QueryInputError('Invalid published shot fact.')
        if r.get('player_identity_verified') is True and (not nonneg(r.get('player_id')) or r['player_id']<=0):raise QueryInputError('Invalid verified shooter identity.')

def located(r,eligible):
    if eligible is not True or r.get('spatial_frame')!=FRAME or r.get('geometry_status') not in ('EMPIRICAL_CONSISTENT','NEAR_THREE_LINE'):return False
    x,y=r.get('court_x_m_est'),r.get('court_y_m_est')
    return all(type(v) in (int,float) and isfinite(v) for v in (x,y)) and -7.5<=x<=7.5 and 0<=y<=14

def select_shots(rows,team='all',period='all',outcome='all',player='all'):
    return [r for r in rows if (team=='all' or str(int(r['organisation_id']))==team) and (period=='all' or str(int(r['period_number']))==period) and (outcome=='all' or str(int(r['made']))==outcome) and (player=='all' or (r.get('player_identity_verified') is True and r.get('player_id') is not None and str(int(r['player_id']))==player))]

def load(service,comp,game):
    qs=queries(comp,game)
    pages,_,_,ms=service._run(lambda session: read_pages(service,session,qs))
    return assemble_flow(qs,pages,comp,game,ms)


def read_pages(service,session,qs):
    reader=lambda q:service._read(session,q)
    return tuple(reader(q) if q.diagnostics else collect_pages(q,reader) for q in qs)


def assemble_flow(qs,pages,comp,game,ms):
    if len(pages)!=len(qs):raise QueryInputError('Incomplete game response.')
    sections={name:checked(p,q) for (name,*_),p,q in zip(SPECS,pages,qs)}
    for names in (('events','summary','runs'),('shots','calibration')):
        tokens={sections[n]['receipt'] for n in names if sections[n]['receipt']}
        if len(tokens)>1:raise QueryInputError('Inconsistent game publication receipts.')
    e,s,r,sh,c=(sections[n]['rows'] for n,*_ in SPECS)
    total=validate_flow(e,s,r)
    validate_shots(sh)
    if len(c)>1:raise QueryInputError('Duplicate spatial calibration.')
    return dict(identity=[comp,game],sections=sections,total_seconds=total,frame_eligible=bool(c and c[0]['frame_eligible'] is True),frame_reason=c[0]['frame_reason'] if c else 'NO_VERIFIED_CALIBRATION',wall_ms=round(ms,1))
