"""Read-only cross-source reconciliation; agreement is not a freshness proof."""
from datetime import datetime, timezone
from . import game_profile, game_flow, game_pbp
from .queries import QueryBusy, QueryInputError


def count(v):
    return game_flow.nonneg(v)


def pair(a,b):
    return (int(a),int(b)) if count(a) and count(b) else None


def describe(v):
    if v is None:return 'Unavailable'
    if isinstance(v,tuple):return ' / '.join(map(str,v))
    return str(v)


def check(label,left,right,*,reason='',comparable=True):
    status='NOT_CHECKED' if not comparable or left is None or right is None else 'MATCH' if left==right else 'MISMATCH'
    return dict(check=label,reference=describe(left),observed=describe(right),status=status,note=reason)


def side_map(rows):
    values={s:set() for s in ('A','B')}
    for r in rows:
        side,org=r.get('team_side'),r.get('organisation_id')
        if side in values and count(org) and org>0:values[side].add(int(org))
    return values


def map_pair(values):
    return tuple(next(iter(values[s])) for s in ('A','B')) if all(len(values[s])==1 for s in ('A','B')) else None


def rows(data,name):
    return data['sections'][name]['rows'] if data else []


def compare(box,flow,pbp):
    teams=rows(box,'teams'); periods=rows(box,'periods'); players=rows(box,'players')
    events=rows(flow,'events'); summary=rows(flow,'summary'); shots=rows(flow,'shots')
    raw=pbp.get('rows',[]) if pbp else []
    result=[]
    def add(*a,**kw):result.append(check(*a,**kw))
    ref=map_pair(side_map(teams)); f_map=map_pair(side_map(summary)); p_values=side_map(raw); p_map=map_pair(p_values)
    add('Team IDs A / B — flow',ref,f_map)
    conflict=bool(ref and any(p_values[s]-{ref[i]} for i,s in enumerate(('A','B'))))
    if conflict:
        result.append(dict(check='Team IDs A / B — processed PBP',reference=describe(ref),observed=' / '.join(', '.join(map(str,sorted(p_values[s]))) or 'Unavailable' for s in ('A','B')),status='MISMATCH',note='Conflicting organisation IDs; score comparison withheld.'))
    else:add('Team IDs A / B — processed PBP',ref,p_map,reason='Both side IDs must be observed.')
    same_flow=ref is not None and ref==f_map
    same_pbp=ref is not None and ref==p_map and not conflict
    boxscore=tuple(int(r['points']) for r in sorted(teams,key=lambda x:x['team_side'])) if ref else None
    end=events[-1] if events else {}
    add('Final score A / B — flow',boxscore,pair(end.get('score_a_after'),end.get('score_b_after')),comparable=same_flow,reason='Requires matching team IDs.')
    last=raw[-1] if raw else {}
    for name,prefix in [('source','score'),('running','running_score')]:
        add('Last PBP row A / B — '+name,boxscore,pair(last.get(prefix+'_a'),last.get(prefix+'_b')),comparable=same_pbp,reason='Last recorded row only; no forward fill or final-score guarantee.')
    duration=flow.get('total_seconds') if flow else None
    period_count=len({r['period_number'] for r in periods}) if periods else None
    expected_duration=2400+(period_count-4)*300 if period_count and period_count>=4 else None
    add('Game duration (seconds)',expected_duration,duration,comparable=same_flow,reason='From complete box period sequence versus flow duration.')
    for p in sorted({r['period_number'] for r in periods}):
        expected=tuple(int(r['points']) for r in sorted((r for r in periods if r['period_number']==p),key=lambda r:r['team_side']))
        actual=tuple(sum(r[k] for r in events if r['period_number']==p) for k in ('points_a','points_b')) if events else None
        add(f'Period {p} points A / B',expected,actual,comparable=same_flow and duration==expected_duration,reason='Sum of published scoring events; full duration required.')
    orgs=set(ref or ())
    shot_conflict=bool(ref and shots and any(r['organisation_id'] not in orgs or r['opponent_organisation_id'] not in orgs for r in shots))
    add('Shot team identity', 'Consistent' if ref else None, ('Conflicting IDs' if shot_conflict else 'Consistent') if shots else None,reason='All shot organisations and opponents must belong to this game.')
    for t in sorted(teams,key=lambda r:r['team_side']):
        side,org=t['team_side'],t['organisation_id']
        sr=[r for r in shots if r['organisation_id']==org]
        for field,label,observed in [('fg_attempted','FGA',len(sr)),('fg_made','FGM',sum(r['made'] for r in sr))]:
            add(f'{side} {label} — shot facts',t.get(field) if count(t.get(field)) else None,observed if sr else None,comparable=not shot_conflict,reason='All published field-goal attempts, including unlocated shots; no free throws.')
        pr=[r for r in players if r['organisation_id']==org and r.get('participation')=='PLAYED']
        unknown=any(r['organisation_id']==org and r.get('participation') not in ('PLAYED','DNP') for r in players)
        pts=sum(r['points'] for r in pr) if pr and all(count(r.get('points')) for r in pr) and not unknown else None
        add(f'{side} points — played player sum',t['points'],pts,reason='Diagnostic only; team scoring or incomplete player coverage may differ.')
    return result


def audit(service,comp,game):
    bq=game_profile.game_queries(comp,game); fq=game_flow.queries(comp,game)
    errors={}
    def read(session):
        box=flow=None
        try:box=game_profile.assemble_game(bq,tuple(service._read(session,q) for q in bq),comp,game,0)
        except ValueError as exc:errors['Box scores']=str(exc)
        try:flow=game_flow.assemble_flow(fq,game_flow.read_pages(service,session,fq),comp,game,0)
        except ValueError as exc:errors['Game flow / shots']=str(exc)
        return box,flow
    try:(box,flow),_,_,ms=service._run(read)
    except (ValueError,QueryBusy) as exc:
        box=flow=None; ms=None;errors['Published analytics']=str(exc)
    try:pbp=game_pbp.load_pbp(service.data,comp,game,wait_seconds=service.wait_seconds)
    except (ValueError,QueryBusy) as exc:pbp=None;errors['Processed PBP']=str(exc)
    sources=[]
    for data in (box,flow):
        if data:
            for k,v in data['sections'].items():sources.append(dict(source=k,rows=len(v['rows']),receipt=v['receipt'],message=v['message']))
    if pbp is not None:sources.append(dict(source='Processed PBP',rows=len(pbp['rows']),receipt=pbp['sha256'],message=pbp['status']+' · '+str(pbp['sequence'])+' · '+ ' '.join(pbp['warnings'])))
    return dict(identity=[comp,game],checked_utc=datetime.now(timezone.utc).isoformat(),published_ms=ms,sources=sources,errors=errors,checks=compare(box,flow,pbp))
