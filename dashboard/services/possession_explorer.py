"""Bounded, verified reads of existing possession profiles; no reconstruction."""
from collections import defaultdict
from math import isclose, isfinite
from .queries import PageQuery, QueryInputError
from .interactive_tables import collect_pages
from .competition_overview import publication_token
from .game_flow import nonneg
from ..metric_display import coverage_message

SAMPLES={'supported':'Supported (non-empty)','candidate':'All candidate possessions','conservative':'Conservative subset'}
DIMENSIONS={'TOTAL':'Overview','POINTS':'Points scored','END':'End reason','START':'Start reason','DURATION':'Duration','ORIGIN':'Previous control change','OREB':'Offensive rebound'}
COUNTS=('possessions','points','scoring_possessions','seconds','fga','fta','turnovers','oreb')
RATES=('share_pct','ppp','floor_pct','empty_pct','points_per_scoring_possession','seconds_per_possession','turnovers_per100')
BASE=('competition_id','organisation_id','team_code','direction','sample','dimension','bucket')
FACT=('competition_id','game_id','period_number','possession_id','organisation_id','opponent_organisation_id','team_code','opponent_team_code','points','duration_seconds','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds','start_reason','end_reason','origin','confidence','empty_tail','supported','conservative')
QUALITY=('competition_id','game_id','eligible','reason','candidate_count','supported_count','conservative_count','technical_points_a','technical_points_b')


def requests(comp,org=0,game=0,sample='supported',dimension='TOTAL'):
    if any(type(x) is not int or not 0<=x<10**18 for x in (comp,org,game)) or not comp or (org and game) or sample not in SAMPLES or dimension not in DIMENSIONS:
        raise QueryInputError('Invalid possession explorer scope.')
    filt=tuple((k,'=',v) for k,v in (('organisation_id',org),('game_id',game)) if v)
    cols=BASE+ (('game_id','opponent_organisation_id') if game else ())+COUNTS+('represented_games',)+RATES
    q=PageQuery('possession_profiles','possession_profile_'+('game' if game else 'competition')+'_stats',(comp,),cols,tuple((k,'asc') for k in ('organisation_id','direction','bucket')),filt+(('sample','=',sample),('dimension','=',dimension)),page_size=200)
    out=[('profile',q)]
    if game:
        out.extend([('events',PageQuery('possession_profiles','possession_profile_events',(comp,),FACT,(('possession_id','asc'),),filt,page_size=200)),('quality',PageQuery('possession_profiles','possession_profile_quality',(comp,),QUALITY,(('game_id','asc'),),filt,page_size=2,diagnostics=True))])
    return out


def flag(v):
    if type(v) not in (bool,int,float) or v not in (0,1):raise QueryInputError('Invalid possession flag.')
    return bool(v)


def positive(v):return nonneg(v) and v>0


def check_rate(row,k,n,d,scale=1):
    v=row.get(k)
    if not d:
        if v is not None:raise QueryInputError('Rate has no denominator.')
    elif type(v) not in (int,float) or not isfinite(v) or not isclose(v,scale*n/d,rel_tol=1e-8,abs_tol=1e-8):raise QueryInputError('Possession rate disagrees with counts: '+k)


def validate_profile(rows):
    groups=defaultdict(list)
    for r in rows:
        if not positive(r.get('organisation_id')) or r.get('direction') not in ('OFF','DEF') or not isinstance(r.get('bucket'),str) or not r['bucket'] or not all(nonneg(r.get(k)) for k in COUNTS) or not positive(r['possessions']) or not positive(r.get('represented_games')) or r['represented_games']>r['possessions'] or r['scoring_possessions']>min(r['possessions'],r['points']):raise QueryInputError('Invalid possession profile counts.')
        if r['dimension']=='TOTAL' and r['bucket']!='ALL':raise QueryInputError('Invalid total bucket.')
        if r['dimension']=='POINTS' and (not r['bucket'].isascii() or not r['bucket'].isdigit() or len(r['bucket'])>9):raise QueryInputError('Invalid points bucket.')
        if 'game_id' in r and (r['represented_games']!=1 or not positive(r.get('opponent_organisation_id')) or r['organisation_id']==r['opponent_organisation_id']):raise QueryInputError('Invalid game profile identity.')
        p=r['possessions'];s=r['scoring_possessions']
        for k,n,d,scale in [('ppp',r['points'],p,1),('floor_pct',s,p,100),('empty_pct',p-s,p,100),('points_per_scoring_possession',r['points'],s,1),('seconds_per_possession',r['seconds'],p,1),('turnovers_per100',r['turnovers'],p,100)]:check_rate(r,k,n,d,scale)
        groups[(r['organisation_id'],r['direction'])].append(r)
    for rs in groups.values():
        total=sum(r['possessions'] for r in rs)
        for r in rs:check_rate(r,'share_pct',r['possessions'],total,100)


def selected(r,sample):return sample=='candidate' or flag(r[sample])


def validate_events(rows):
    prev=0;period=0;teams={}
    for r in rows:
        if not all(positive(r.get(k)) for k in ('possession_id','period_number','organisation_id','opponent_organisation_id')) or r['organisation_id']==r['opponent_organisation_id'] or r['possession_id']!=prev+1 or r['period_number']<period:raise QueryInputError('Invalid possession sequence or identity.')
        if not all(nonneg(r.get(k)) for k in ('points','duration_seconds','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds')):raise QueryInputError('Invalid possession counts.')
        tail,sup,con=(flag(r.get(k)) for k in ('empty_tail','supported','conservative'))
        if sup!=(r.get('confidence')=='SUPPORTED' and not tail) or (con and not sup):raise QueryInputError('Inconsistent possession sample flags.')
        for a,b in ((r['organisation_id'],r['opponent_organisation_id']),(r['opponent_organisation_id'],r['organisation_id'])):
            if a in teams and teams[a]!=b:raise QueryInputError('Inconsistent possession teams.')
            teams[a]=b
        prev=r['possession_id'];period=r['period_number']
    if len(teams)>2:raise QueryInputError('More than two possession teams.')


def bucket(r,dimension):
    if dimension=='TOTAL':return 'ALL'
    if dimension=='POINTS':return str(int(r['points']))
    if dimension=='DURATION':
        t=r['duration_seconds'];return '00-04' if t<=4 else '05-08' if t<=8 else '09-14' if t<=14 else '15-24' if t<=24 else '25+'
    if dimension=='OREB':return 'WITH_OREB' if r['offensive_rebounds'] else 'NO_OREB'
    return r[{'END':'end_reason','START':'start_reason','ORIGIN':'origin'}[dimension]]


def reconcile(profile,events,sample,dimension):
    expected=defaultdict(lambda:[0]*len(COUNTS))
    for r in events:
        if not selected(r,sample):continue
        vals=(1,r['points'],int(r['points']>0),r['duration_seconds'],r['field_goal_attempts'],r['free_throw_attempts'],r['turnovers'],r['offensive_rebounds'])
        for org,side in ((r['organisation_id'],'OFF'),(r['opponent_organisation_id'],'DEF')):
            key=(org,side,bucket(r,dimension));expected[key]=[a+b for a,b in zip(expected[key],vals)]
    observed={(r['organisation_id'],r['direction'],r['bucket']):[r[k] for k in COUNTS] for r in profile}
    if dict(expected)!=observed:raise QueryInputError('Published profile disagrees with possession events.')


def validate_quality(rows,events,events_verified):
    if not rows:return
    if len(rows)!=1:raise QueryInputError('Duplicate game possession quality.')
    r=rows[0];eligible=flag(r.get('eligible'))
    if not eligible:
        if events:raise QueryInputError('Ineligible game contains possession events.')
        return
    if not all(nonneg(r.get(k)) for k in QUALITY[4:]):raise QueryInputError('Invalid quality counts.')
    if not r['conservative_count']<=r['supported_count']<=r['candidate_count']:raise QueryInputError('Invalid quality sample sizes.')
    if events_verified and [len(events),sum(selected(e,'supported') for e in events),sum(selected(e,'conservative') for e in events)]!=[r[k] for k in QUALITY[4:7]]:raise QueryInputError('Quality counts disagree with possession events.')


def section(page,q):
    if len(page.coverage)!=1 or page.coverage[0].get('competition_id')!=q.competitions[0] or page.has_more:raise QueryInputError('Unexpected possession coverage or incomplete table.')
    token=publication_token(page)
    c=page.coverage[0]
    if q.diagnostics and c.get('availability')=='DIAGNOSTIC' and not c.get('missing_columns'):
        t=c.get('receipt_sha256');token=t if isinstance(t,str) and t else None
    rows=page.rows if token else [];seen=set()
    for r in rows:
        key=tuple(r.get(k) for k,_ in q.order_by)
        if None in key or key in seen or r.get('competition_id')!=q.competitions[0] or any(r.get(k)!=v for k,_,v in q.filters):raise QueryInputError('Unexpected or duplicate possession identity.')
        seen.add(key)
    return dict(rows=rows,receipt=token,message=coverage_message(page.summary,page.source_freshness,page.coverage))


def assemble(qs,pages,sample,dimension):
    if len(qs)!=len(pages):raise QueryInputError('Incomplete possession response.')
    sections={name:section(p,q) for (name,q),p in zip(qs,pages)}
    if len({s['receipt'] for s in sections.values() if s['receipt']})>1:raise QueryInputError('Inconsistent possession publication.')
    p=sections['profile'];validate_profile(p['rows'])
    if 'events' in sections:
        e=sections['events'];validate_events(e['rows']);validate_quality(sections['quality']['rows'],e['rows'],bool(e['receipt']))
        if p['receipt'] and e['receipt']:reconcile(p['rows'],e['rows'],sample,dimension)
    return sections


def load(service,comp,org=0,game=0,sample='supported',dimension='TOTAL'):
    qs=requests(comp,org,game,sample,dimension)
    pages,_,_,_=service._run(lambda session:tuple(service._read(session,q) if q.diagnostics else collect_pages(q,lambda p:service._read(session,p)) for _,q in qs))
    return assemble(qs,pages,sample,dimension)
