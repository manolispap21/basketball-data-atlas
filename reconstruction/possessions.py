"""Period-local candidate possessions; evidence and uncertainty are explicit.

No fitting to box scores. Technical points have their own ledger. Unknown
penalties and missing control transitions are not treated as verified.
"""
import json
import pandas as pd
from reconstruction.free_throws import normalize_free_throws, clean, numbering
from reconstruction.stints import integer

SIDES = ('A','B')
SHOTS = {'P2':2,'P3':3,'FT':1}
CONTROL = {'P2','P3','TO','TTO','REB','TREB','JS','JB','FT'}

def other(side): return 'B' if side=='A' else 'A'

def reconstruct_possessions(pbp):
    """Return (possessions, event ledger, issues). Candidate count, not truth.

    Source order is authoritative; clock is monotone within each period.
    A rebound ends a missed-shot possession only when it awards the other
    side control. Unknown FT disposition is explicitly provisional.
    Every event is preserved in the ledger, and every scoring event is
    allocated to a possession or a separate technical-point bucket.
    """
    trips = normalize_free_throws(pbp)
    if pbp.empty: return pd.DataFrame(),pd.DataFrame(),pd.DataFrame()
    rows=list(pbp.itertuples(index=False)); periods=[integer(r.period_number,'period') for r in rows]
    if periods[0]!=1 or any(b not in (a,a+1) for a,b in zip(periods,periods[1:])): raise ValueError('Invalid period order')
    trip_by_event={i:t for t in trips.itertuples(index=False) for i in json.loads(t.source_event_indices)}
    andones={int(t.and_one_shot_event_index):t for t in trips.itertuples(index=False) if pd.notna(t.and_one_shot_event_index)}
    # A narrowly bounded clock-drift and-one candidate: confirmed ordinary
    # one-shot penalty, same shooter, matching foul drawn, no intervening live
    # action. The 3s tolerance is a provisional development assumption.
    positions={int(r.event_index):i for i,r in enumerate(rows)}; drift_andones=set()
    for tr in trips.itertuples(index=False):
        if tr.penalty_type!='ORDINARY' or tr.attempts!=1 or pd.notna(tr.and_one_shot_event_index):continue
        i=positions[int(tr.first_event_index)]; ft=rows[i]; drawn=False
        for x in reversed(rows[:i]):
            if x.period_number!=ft.period_number:break
            dt=x.clock_seconds-ft.clock_seconds
            if dt>3:break
            if x.action_code=='RFOUL' and x.team_side==ft.team_side and x.player_id==ft.player_id:drawn=True
            if x.action_code in CONTROL:
                if drawn and 0<dt<=3 and x.action_code in ('P2','P3') and x.made_effective==True and x.team_side==ft.team_side and x.player_id==ft.player_id:
                    drift_andones.add(int(x.event_index))
                break
    out=[]; ledger=[]; issues=[]; score=[0,0]; offset=0
    for period, group in pbp.groupby('period_number',sort=False):
        period=int(period); length=600 if period<=4 else 300
        events=list(group.itertuples(index=False)); cur=None; expected=None; boundary=0; t=0; pending=False
        comp=int(events[0].competition_id); game=int(events[0].game_id)

        # Exact adjacent JS -> opponent TO -> same-side ST at one clock.
        # Contextual inference: JS is auxiliary evidence for the recorded TO.
        paired_js = set(); paired_to = set()
        for x, y, z in zip(events, events[1:], events[2:]):
            if (x.action_code == 'JS' and x.team_side in SIDES
                    and clean(x.description) in ('alternating possession gained', 'jump ball situation; throw-in')
                    and y.action_code in ('TO', 'TTO') and y.team_side == other(x.team_side)
                    and z.action_code == 'ST' and z.team_side == x.team_side
                    and x.clock_seconds == y.clock_seconds == z.clock_seconds):
                paired_js.add(int(x.event_index)); paired_to.add(int(y.event_index))

        # For unknown FT trips only, look at the first next substantive event.
        def next_control(i):
            for x in events[i+1:]:
                if x.action_code in CONTROL or x.action_code in ('ENDP','ENDG'):
                    if x.action_code=='JB' and 'lost' in clean(x.description): continue
                    if x.action_code=='JS' and (x.team_side not in SIDES or int(x.event_index) in paired_js): continue
                    if x.action_code=='FT' and trip_by_event[int(x.event_index)].penalty_type=='TECHNICAL': continue
                    return x
            return None
        def flag(kind,idx=None,attach=True):
            issues.append(dict(competition_id=comp,game_id=game,period_number=period,event_index=idx,issue=kind,possession_id=cur['possession_id'] if cur else None))
            if attach and cur is not None: cur['flags'].add(kind)
        def begin(side,start,idx,reason):
            nonlocal cur,pending
            cur=dict(competition_id=comp,game_id=game,period_number=period,possession_id=len(out)+1,offense_team_side=side,start_clock=length-start,start_elapsed=offset+start,first_event_index=idx,last_event_index=idx,points=0,field_goal_attempts=0,free_throw_attempts=0,turnovers=0,offensive_rebounds=0,start_reason=reason,flags=set(),actions=0)
            pending=False
        def finish(end,reason,idx=None):
            nonlocal cur,boundary,expected,pending
            if cur is None:return
            if end<cur['start_elapsed']-offset: raise ValueError('Negative possession duration')
            side=cur['offense_team_side']
            cur.update(end_clock=length-end,end_elapsed=offset+end,duration_seconds=offset+end-cur['start_elapsed'],end_reason=reason,end_boundary_event_index=idx)
            cur['confidence']='REVIEW' if cur['flags'] else 'SUPPORTED'
            cur['flags']=';'.join(sorted(cur['flags']));out.append(cur)
            cur=None;boundary=end;expected=other(side);pending=False
        def ensure(side,idx,reason):
            nonlocal expected
            if cur is not None and cur['offense_team_side']!=side:
                flag('IMPLICIT_CONTROL_CHANGE',idx);finish(t,'IMPLICIT_CONTROL_CHANGE',idx)
                begin(side,t,idx,reason);flag('IMPLICIT_CONTROL_CHANGE',idx)
            elif cur is None:
                mismatch=expected is not None and expected!=side
                begin(side,t if mismatch else boundary,idx,reason)
                if mismatch: flag('EXPECTED_SIDE_MISMATCH',idx)
                elif expected is None: flag('START_SIDE_INFERRED',idx)
            return cur['possession_id']
        def award(side,idx,reason):
            nonlocal expected,boundary,pending
            if cur is not None:
                if cur['offense_team_side']==side:
                    pending=False;return
                finish(t,reason,idx)
            elif expected is not None and expected!=side:
                flag('CONTROL_AWARD_MISMATCH',idx,False)
            if expected!=side:boundary=t
            expected=side;pending=False
        for i,r in enumerate(events):
            idx=int(r.event_index); code=r.action_code;side=r.team_side if r.team_side in SIDES else None
            raw=length-integer(r.clock_seconds,'clock')
            if not 0<=raw<=length:raise ValueError(f'Clock outside period at {idx}')
            adjusted=raw<t;t=max(raw,t)
            nextscore=[integer(r.running_score_a,'score'),integer(r.running_score_b,'score')];delta=[a-b for a,b in zip(nextscore,score)];score=nextscore
            value=0
            if code in SHOTS:
                if side is None or pd.isna(r.made_effective) or r.made_effective not in (True,False): raise ValueError('Invalid shot result or side')
                value=SHOTS[code] if r.made_effective else 0
            if delta != [value if side==s else 0 for s in SIDES]: raise ValueError(f'Score delta disagrees with event {idx}')
            event_pos=None; allocation='NONE'; role='ADMIN'; kind=None
            if code in ('P2','P3','TO','TTO','FT','REB','TREB') and side is None: raise ValueError(f'Missing side at {idx}')
            if code in ('P2','P3'):
                event_pos=ensure(side,idx,'SHOT');cur['actions']+=1;cur['field_goal_attempts']+=1;cur['points']+=value;cur['last_event_index']=idx
                allocation='POSSESSION';role='OFFENSE'
                if adjusted:flag('CLOCK_ADJUSTED',idx)
                if pending:flag('MISSING_REBOUND',idx)
                pending=not bool(r.made_effective)
                if value:
                    if idx in andones: pending=False
                    elif idx in drift_andones:flag('AND_ONE_CLOCK_DRIFT',idx)
                    else:
                        # Unknown penalty after a same-clock basket by the same
                        # shooter can be an and-one; leave the assumption visible.
                        nxt=next_control(i); unknown_and_one=False
                        if nxt is not None and nxt.action_code=='FT':
                            tr=trip_by_event[int(nxt.event_index)]
                            unknown_and_one=(tr.penalty_type=='UNKNOWN' and tr.attempts==1 and nxt.team_side==side and nxt.player_id==r.player_id and nxt.clock_seconds==r.clock_seconds)
                        if unknown_and_one:flag('UNKNOWN_AND_ONE_CANDIDATE',idx)
                        else:finish(t,'MADE_FIELD_GOAL',idx)
            elif code=='FT':
                tr=trip_by_event[idx];kind=tr.penalty_type;role='FREE_THROW'
                if kind=='TECHNICAL':
                    allocation='TECHNICAL';event_pos=None
                    # Technical points do not change possession; current side
                    # may differ from shooter. No invented possession.
                else:
                    event_pos=ensure(side,idx,'FREE_THROW');cur['actions']+=1;cur['free_throw_attempts']+=1;cur['points']+=value;cur['last_event_index']=idx;allocation='POSSESSION'
                    if adjusted:flag('CLOCK_ADJUSTED',idx)
                    if kind=='UNKNOWN':flag('UNKNOWN_FT_PENALTY',idx)
                    if tr.numbering_status=='INCOMPLETE_OR_CONFLICT':flag('FT_NUMBERING_CONFLICT',idx)
                    elif tr.numbering_status=='CONTEXT_ONLY':flag('FT_CONTEXT_ONLY',idx)
                    pending=False
                    if idx==tr.last_event_index:
                        nxt=next_control(i)
                        # An explicitly numbered continuation at a different
                        # clock is evidence of a recording defect, not a new trip.
                        continuation=False
                        if nxt is not None and nxt.action_code=='FT' and nxt.team_side==side and nxt.player_id==r.player_id:
                            n,total=numbering(r.description);nn,nt=numbering(nxt.description)
                            continuation=n is not None and total is not None and n<total and nn==n+1 and nt==total
                        if continuation:flag('FT_CLOCK_SPLIT_CONTINUATION',idx)
                        elif kind=='RETAINED':pass
                        elif kind=='ORDINARY':
                            if value:finish(t,'MADE_FINAL_FT',idx)
                            else:pending=True
                        else:
                            # Unknown penalty: only infer a candidate ending
                            # from the next observed control evidence; never
                            # silently claim ordinary or technical classification.
                            if nxt is not None and nxt.action_code in ('REB','TREB') and not value:pending=True
                            elif nxt is not None and nxt.action_code in ('P2','P3','TO','TTO','JS','JB','FT') and nxt.team_side in SIDES and nxt.team_side!=side:
                                finish(t,'UNKNOWN_FT_CONTROL_CHANGE',idx)
                            elif nxt is None or nxt.action_code in ('ENDP','ENDG'):
                                if value:finish(t,'UNKNOWN_FT_PERIOD_END',idx)
                                else:pending=True
                            else:flag('UNKNOWN_FT_CONTINUATION',idx)
            elif code in ('REB','TREB'):
                role='REBOUND';d=clean(r.description)
                if cur is not None and pending:
                    event_pos=cur['possession_id'];cur['last_event_index']=idx;cur['actions']+=1
                    if adjusted:flag('CLOCK_ADJUSTED',idx)
                    same=side==cur['offense_team_side']
                    if ('offensive' in d and not same) or ('defensive' in d and same):flag('REBOUND_LABEL_CONFLICT',idx)
                    if same:cur['offensive_rebounds']+=1;pending=False
                    else:finish(t,'DEFENSIVE_REBOUND',idx);expected=side
                else:
                    # No missed attempt to attach this rebound to. Preserve it,
                    # but don't create a fictitious turnover or possession.
                    flag('UNMATCHED_REBOUND',idx)
                    if cur is None and expected is None:expected=side;boundary=t
            elif code in ('TO','TTO'):
                event_pos=ensure(side,idx,'TURNOVER');cur['last_event_index']=idx;cur['actions']+=1;cur['turnovers']+=1;role='OFFENSE'
                if adjusted:flag('CLOCK_ADJUSTED',idx)
                if idx in paired_to:flag('MATCHED_JS_TURNOVER',idx)
                finish(t,'TURNOVER',idx)
            elif code=='JS' and idx in paired_js:
                role='JS_TURNOVER_AUXILIARY'
            elif code=='JS' and side in SIDES:
                role='CONTROL_AWARD';event_pos=cur['possession_id'] if cur else None
                if adjusted:flag('CLOCK_ADJUSTED',idx)
                if cur is not None and cur['offense_team_side']!=side:cur['last_event_index']=idx
                award(side,idx,'JUMP_BALL')
            elif code=='JB' and side in SIDES:
                role='CONTROL_AWARD';d=clean(r.description)
                if 'won' in d:award(side,idx,'JUMP_BALL')
                elif 'lost' not in d:flag('UNKNOWN_JUMP_BALL_WINNER',idx,False)
            elif code=='JS':flag('UNKNOWN_JUMP_BALL_AWARD',idx,False)
            elif code=='ST':role='STEAL_AUXILIARY'
            elif code in ('ENDP','ENDG'):role='PERIOD_MARKER'
            elif pd.isna(code):flag('UNRECOGNIZED_ACTION',idx)
            # Keep all source events; scoring uses this explicit event link,
            # not a range join which would misattribute technical free throws.
            ledger.append(dict(competition_id=comp,game_id=game,period_number=period,event_index=idx,action_code=code,team_side=side,clock_seconds=r.clock_seconds,elapsed_seconds=offset+t,clock_adjusted=adjusted,possession_id=event_pos,event_role=role,point_allocation=allocation,points_a=delta[0],points_b=delta[1],ft_penalty_type=kind))
        # If the offense is observed, end its possession at the horn. If only
        # expected after a prior terminal event, a positive tail is a candidate
        # with no observed offensive action, never a supported possession.
        if cur is not None:
            if t<length:flag('UNOBSERVED_PERIOD_TAIL',int(events[-1].event_index))
            finish(length,'PERIOD_END',int(events[-1].event_index))
        elif expected is not None and boundary<length:
            begin(expected,boundary,None,'EXPECTED_TAIL');flag('EMPTY_PERIOD_TAIL',int(events[-1].event_index))
            if t<length:flag('UNOBSERVED_PERIOD_TAIL',int(events[-1].event_index))
            finish(length,'PERIOD_END')
        offset+=length
    a=pd.DataFrame(out);b=pd.DataFrame(ledger);c=pd.DataFrame(issues,columns=['competition_id','game_id','period_number','event_index','issue','possession_id'])
    if not a.empty:
        for side in SIDES:
            points=int(a.loc[a.offense_team_side.eq(side),'points'].sum());tech=int(b.loc[b.point_allocation.eq('TECHNICAL'),f'points_{side.lower()}'].sum())
            if points+tech!=score[SIDES.index(side)]:raise ValueError('Point conservation failed')
        allocated=b[b.point_allocation.eq('POSSESSION')].groupby('possession_id')[['points_a','points_b']].sum().sum(axis=1)
        for x in a.itertuples(index=False):
            if int(allocated.get(x.possession_id,0))!=x.points:raise ValueError('Possession score linkage failed')
    elif any(score):
        if score!=b.loc[b.point_allocation.eq('TECHNICAL'),['points_a','points_b']].sum().astype(int).tolist():raise ValueError('Unallocated points')
    return a,b,c
