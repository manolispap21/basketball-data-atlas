"""Conservative free-throw sequence normalization (not possession counting).

Keep source event order. A candidate sequence is not proof of a penalty.
Numbering and penalty identification have separate confidence fields.
"""
import re
import json
from collections import Counter
import pandas as pd
from reconstruction.stints import integer

ADMIN = {'ASS', 'SUBST', 'TIMO', 'IRS', 'VTR'}
FOULS = {'FOUL', 'CFOUL'}
LIVE = {'P2', 'P3', 'REB', 'TREB', 'TO', 'TTO', 'JB', 'JS', 'ST'}
REQUIRED = {'competition_id','game_id','period_number','clock_seconds','event_index',
            'action_code','team_side','player_id','description','made_effective'}
COLUMNS = ['competition_id','game_id','period_number','clock_seconds','trip_id','team_side',
           'player_id','first_event_index','last_event_index','source_event_indices',
           'attempts','made','last_made','numbering_status','penalty_type','foul_event_index',
           'foul_candidates','and_one_shot_event_index']


def clean(v):
    return '' if pd.isna(v) else str(v).strip().lower()


def numbering(description):
    """Return (attempt number, awarded number); no invented total."""
    s = clean(description)
    m = re.search(r'\b(\d+)(?:st|nd|rd|th)?\s+of\s+(\d+)\b', s)
    if m: return tuple(map(int,m.groups()))
    m = re.search(r'\b(\d+)(?:st|nd|rd|th)\s+free throw',s)
    return (int(m[1]),None) if m else (None,None)


def foul_info(description):
    s = clean(description)
    m = re.search(r'\b(\d+)\s+free throws? awarded',s)
    n = int(m[1]) if m else None
    if 'second technical/unsportsmanlike' in s: kind = 'UNKNOWN'
    elif any(x in s for x in ('unsportsmanlike','disqualifying','flagrant')): kind = 'RETAINED'
    elif 'technical' in s: kind = 'TECHNICAL'; n = n if n is not None else 1
    elif 'personal foul' in s and n is not None: kind = 'ORDINARY'
    else: kind = 'UNKNOWN'
    return kind,n


def normalize_free_throws(pbp):
    """Return one row per candidate trip; unmatched/ambiguous penalties remain UNKNOWN.

    Never combine across a live action, foul, different shooter, clock or period.
    Numbered restarts split even consecutive attempts. Missing numbering is
    explicitly marked CONTEXT_ONLY and is not sufficient to end a possession.
    """
    if REQUIRED-set(pbp.columns): raise ValueError(f'Missing fields: {sorted(REQUIRED-set(pbp.columns))}')
    if pbp.empty: return pd.DataFrame(columns=COLUMNS)
    rows=list(pbp.itertuples(index=False)); indices=[integer(r.event_index,'event_index') for r in rows]
    if any(b<=a for a,b in zip(indices,indices[1:])): raise ValueError('event_index must be increasing')
    if pbp.game_id.nunique()!=1 or pbp.competition_id.nunique()!=1: raise ValueError('Expected one game')
    def key(r): return (integer(r.period_number,'period'),integer(r.clock_seconds,'clock'))
    def ftkey(r):
        if r.team_side not in ('A','B') or pd.isna(r.player_id): raise ValueError('Missing FT identity')
        if pd.isna(r.made_effective) or r.made_effective not in (True,False): raise ValueError('Missing FT result')
        return (*key(r),r.team_side,integer(r.player_id,'player_id'))
    groups=[]; current=[]
    for i,r in enumerate(rows):
        if r.action_code=='FT':
            k=ftkey(r); n,total=numbering(r.description)
            if current:
                prev=rows[current[-1]]; pn,pt=numbering(prev.description)
                if (ftkey(prev)!=k or n==1 or (pn is not None and pt is not None and pn==pt)
                    or (total is not None and pt is not None and total!=pt)):
                    groups.append(current); current=[]
            current.append(i)
        elif current and (clean(r.action_code).upper() not in ADMIN or key(r)!=key(rows[current[-1]])):
            groups.append(current); current=[]
    if current: groups.append(current)
    out=[]
    for positions in groups:
        first,last=positions[0],positions[-1]; r=rows[first]; p,clock,side,player=ftkey(r)
        ns=[numbering(rows[i].description) for i in positions]; length=len(positions)
        if all(n==j and t==length for j,(n,t) in enumerate(ns,1)): numbering_status='EXPLICIT_COMPLETE'
        elif all((n is None or n==j) and (t is None or t==length) for j,(n,t) in enumerate(ns,1)) and any(t is None for n,t in ns): numbering_status='CONTEXT_ONLY'
        else: numbering_status='INCOMPLETE_OR_CONFLICT'
        # Same-clock preceding dead-ball context. Stop at a live event; do not
        # infer penalties across an unrelated turnover or rebound.
        candidates=[]; shot=None
        for j in range(first-1,-1,-1):
            x=rows[j]
            if key(x)!=(p,clock): break
            if x.action_code in LIVE:
                if x.action_code in ('P2','P3') and x.team_side==side and not pd.isna(x.player_id) and int(x.player_id)==player and x.made_effective==True:
                    shot=int(x.event_index)
                break
            if x.action_code in FOULS and x.team_side in ('A','B') and x.team_side!=side:
                kind,n=foul_info(x.description)
                # Unknown counts or types remain possible candidates; they must
                # not silently vanish and leave a misleading unique match.
                if n is None or n==length: candidates.append((int(x.event_index),kind,n))
        penalty='UNKNOWN'; foul=None
        if len(candidates)==1 and numbering_status!='INCOMPLETE_OR_CONFLICT':
            f,k,n=candidates[0]
            if k!='UNKNOWN' and n==length: penalty=k; foul=f
        and_one=shot if penalty=='ORDINARY' and length==1 else None
        out.append(dict(competition_id=int(r.competition_id),game_id=int(r.game_id),period_number=p,clock_seconds=clock,
            trip_id=len(out)+1,team_side=side,player_id=player,first_event_index=int(r.event_index),last_event_index=int(rows[last].event_index),
            source_event_indices=json.dumps([int(rows[i].event_index) for i in positions]),attempts=length,
            made=sum(bool(rows[i].made_effective) for i in positions),last_made=bool(rows[last].made_effective),
            numbering_status=numbering_status,penalty_type=penalty,foul_event_index=foul,
            foul_candidates=json.dumps([c[0] for c in candidates]),and_one_shot_event_index=and_one))
    # One foul cannot independently authorize multiple trips. Abstain on all
    # such matches rather than choosing an arbitrary occurrence.
    counts=Counter(x['foul_event_index'] for x in out if x['foul_event_index'] is not None)
    for x in out:
        if counts[x['foul_event_index']]>1:
            x.update(penalty_type='UNKNOWN',foul_event_index=None,and_one_shot_event_index=None)
    return pd.DataFrame(out,columns=COLUMNS)
