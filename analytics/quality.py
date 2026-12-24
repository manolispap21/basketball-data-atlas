"""Team-game gates, independent of lineup status. No reconstruction changes."""
import math
import pandas as pd
from .metrics import finite
from .loaders import SIDES, STATS


def integer(x):
    return finite(x) and float(x).is_integer() and x >= 0


def validate_box(box, schedule):
    if len(box)!=2 or set(box.team_side)!=set(SIDES):
        raise ValueError('MISSING_OR_INVALID_BOX_PAIR')
    teams={}
    for side in SIDES:
        row=box[box.team_side.eq(side)].iloc[0].to_dict()
        prefix='team_'+side.lower()+'_'
        if not integer(row.get('organisation_id')) or row['organisation_id']!=schedule.get(prefix+'organisation_id'):
            raise ValueError('BOX_SCHEDULE_TEAM_MISMATCH')
        if not integer(row.get('points')) or row['points']!=schedule.get(prefix+'score'):
            raise ValueError('BOX_SCHEDULE_SCORE_MISMATCH')
        if finite(row.get('score')) and row['score']!=row['points']:
            raise ValueError('BOX_SCORE_MISMATCH')
        for k in STATS:
            v=row.get(k,math.nan)
            row[k]=float(v) if integer(v) else math.nan
        # Reject contradictory shooting arithmetic, but keep incomplete legacy fields missing.
        for k in ('fg','fg2','fg3','ft'):
            m,a=row[k+'_made'],row[k+'_attempted']
            if finite(m) and finite(a) and m>a:
                raise ValueError('BOX_MAKES_EXCEED_ATTEMPTS')
        for total, parts in [('points', [('fg2_made',2),('fg3_made',3),('ft_made',1)]),
                             ('fg_made',[('fg2_made',1),('fg3_made',1)]),
                             ('fg_attempted',[('fg2_attempted',1),('fg3_attempted',1)])]:
            vals=[row[k]*w for k,w in parts]
            if finite(row[total]) and all(finite(v) for v in vals) and row[total]!=sum(vals):
                raise ValueError('BOX_SCORING_ARITHMETIC')
        if all(finite(row[k]) for k in ('reb_offensive','reb_defensive','reb_total')) and row['reb_total']!=row['reb_offensive']+row['reb_defensive']:
            row['reb_total']=math.nan
        row.update(team_id=schedule.get(prefix+'team_id'),team_code=schedule.get(prefix+'code'),
                   team_name=schedule.get(prefix+'official_name'))
        teams[side]=row
    if teams['A']['organisation_id']==teams['B']['organisation_id']:
        raise ValueError('DUPLICATE_TEAM_IDENTITY')
    if teams['A']['points']==teams['B']['points']:
        raise ValueError('TIED_FINAL_SCORE')
    return teams


def validate_periods(periods, teams):
    if periods.empty or periods.duplicated(['period_number','team_side']).any():
        return None
    if not periods.period_number.map(integer).all(): return None
    n=int(periods.period_number.max())
    if n<4 or set(zip(periods.period_number,periods.team_side)) != {(i,s) for i in range(1,n+1) for s in SIDES}:
        return None
    if not periods.points.map(integer).all(): return None
    for side in SIDES:
        g=periods[periods.team_side.eq(side)]
        if not g.organisation_id.eq(teams[side]['organisation_id']).fillna(False).all() or g.points.sum()!=teams[side]['points']:
            return None
    # Every overtime must follow a tied score.
    for p in range(4,n):
        g=periods[periods.period_number.le(p)].groupby('team_side').points.sum()
        if g['A']!=g['B']: return None
    return n


def assess_possessions(snapshot, game, teams, periods, n_periods, schedule):
    """Return candidates plus conservative game eligibility. Never drop flagged rows from a full-game denominator."""
    result=dict(reconstruction_status='UNAVAILABLE',possession_status='UNAVAILABLE',
                possession_eligible=False,possession_reference_checked=False,possession_reason='NO_SNAPSHOT',
                review_possessions=0,empty_tails=0,counts={},without_tails={})
    def reject(reason):
        result['possession_reason']=reason
        return result
    if snapshot is None: return result
    def frame(name): return snapshot[name].get(game,pd.DataFrame())
    m=frame('game_manifest'); q=frame('possession_game_quality'); p=frame('possessions')
    pq=frame('possession_quality'); e=frame('event_possessions')
    if len(m)!=1: return reject('MISSING_OR_DUPLICATE_GAME_MANIFEST')
    result.update(reconstruction_status=str(m.iloc[0].status),possession_status=str(m.iloc[0].possession_status))
    if result['reconstruction_status'] not in ('READY','REVIEW','POSSESSION_ONLY'):
        return reject('NO_PUBLISHED_POSSESSIONS')
    if n_periods is None: return reject('INVALID_PERIOD_REFERENCE')
    if len(q)!=1 or p.empty or pq.empty or e.empty: return reject('MISSING_POSSESSION_TABLES')
    status=str(q.iloc[0].status)
    if status != result['possession_status'] or status not in ('STRUCTURAL_PASS','REVIEW','REVIEW_REFERENCE'):
        return reject('POSSESSION_STATUS_MISMATCH_OR_FAIL')
    if p.possession_id.isna().any() or p.possession_id.duplicated().any() or pq.possession_id.duplicated().any() or e.event_index.duplicated().any():
        return reject('DUPLICATE_OR_MISSING_POSSESSION_ID')
    if len(p)!=m.iloc[0].possessions or len(p)!=q.iloc[0].candidates:
        return reject('POSSESSION_COUNT_MISMATCH')
    keys=['possession_id','period_number','offense_team_side']
    if len(p)!=len(pq) or len(p.merge(pq,on=keys))!=len(p) or not set(p.offense_team_side)==set(SIDES):
        return reject('POSSESSION_QUALITY_IDENTITY_MISMATCH')
    if set(p.period_number)!=set(range(1,n_periods+1)) or set(e.period_number)!=set(range(1,n_periods+1)):
        return reject('POSSESSION_PERIOD_COVERAGE')
    for field in ('points','duration_seconds'):
        if not p[field].map(integer).all(): return reject('INVALID_POSSESSION_VALUES')
    for col in ('points_a','points_b'):
        if not e[col].map(integer).all(): return reject('INVALID_EVENT_POINTS')
    if not pq.structural_fail.eq(False).fillna(False).all(): return reject('STRUCTURAL_FAIL')
    tails=p.start_reason.eq('EXPECTED_TAIL').fillna(False)
    tail_keys=set(p.loc[tails,'possession_id'])
    if pq.empty_tail.isna().any() or tail_keys!=set(pq.loc[pq.empty_tail.fillna(False),'possession_id']) or p.loc[tails,'points'].ne(0).any():
        return reject('EMPTY_TAIL_MISMATCH')
    if p.start_reason.isna().any(): return reject('MISSING_START_REASON')
    if not p.confidence.isin(['SUPPORTED','REVIEW']).all(): return reject('INVALID_CONFIDENCE')
    if not p.set_index('possession_id').confidence.sort_index().equals(pq.set_index('possession_id').confidence.sort_index()):
        # Compare values, not pandas extension dtype.
        if p.set_index('possession_id').confidence.sort_index().tolist()!=pq.set_index('possession_id').confidence.sort_index().tolist():
            return reject('CONFIDENCE_MISMATCH')
    for side in SIDES:
        a=p[p.offense_team_side.eq(side)]; col='points_'+side.lower()
        # Match current official score by side AND period, including technical FT points.
        ref=periods[periods.team_side.eq(side)].set_index('period_number').points
        actual=e.groupby('period_number')[col].sum().reindex(ref.index)
        if not actual.eq(ref).fillna(False).all(): return reject('LEDGER_PERIOD_SCORE_MISMATCH')
        tech=e[e.point_allocation.eq('TECHNICAL')].groupby('period_number')[col].sum()
        scored=a.groupby('period_number').points.sum().reindex(ref.index,fill_value=0).add(tech,fill_value=0)
        if not scored.reindex(ref.index).eq(ref).fillna(False).all(): return reject('POSSESSION_PERIOD_SCORE_MISMATCH')
    result['counts']={s:int(p.offense_team_side.eq(s).sum()) for s in SIDES}
    result['without_tails']={s:int((p.offense_team_side.eq(s)&~tails).sum()) for s in SIDES}
    result['review_possessions']=int(p.confidence.eq('REVIEW').sum()); result['empty_tails']=int(tails.sum())
    # Strict, transparent initial gate. Start-side inference and clock adjustments
    # are still review flags; don't certify these as ground truth. The full candidate
    # counts remain available for separate sensitivity analysis.
    if status=='REVIEW_REFERENCE' or not pq.reference_review.eq(False).fillna(False).all() or schedule.get('game_play_by_play_status_code')!='VALID':
        return reject('REFERENCE_REVIEW')
    result['possession_reference_checked']=True
    if status!='STRUCTURAL_PASS' or not pq.conservative_candidate.eq(True).fillna(False).all() or result['review_possessions'] or result['empty_tails']:
        return reject('BOUNDARY_REVIEW')
    result.update(possession_eligible=True,possession_reason='STRICT_STRUCTURAL_PASS')
    return result
