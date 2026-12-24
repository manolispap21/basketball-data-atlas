"""Independent quality gate for reconstructed five-player FIBA games.

No reference values enter the reconstruction engine. A PASS is agreement with
available box scores and structural checks, not proof of every event lineup.
"""
from collections import Counter
import pandas as pd
from reconstruction.stints import build_stints, player_totals, integer
from reconstruction.lineups import reconstruct_lineups

SIDES = ('A', 'B')
RESOLVED = {'STARTERS', 'CONTINUITY', 'INFERRED'}


def reference_values(series):
    """Return complete integer reference values, or None if missing/invalid."""
    v = pd.to_numeric(series, errors='coerce')
    if v.empty or v.isna().any() or not (v % 1 == 0).all():
        return None
    return v.astype(int)


def classify_team(players, stints, side, tolerance=2):
    """Check independent references and residual bounds; never infer a lineup."""
    if tolerance < 0 or int(tolerance) != tolerance:
        raise ValueError('Tolerance must be a non-negative integer')
    p = players.copy()
    known = stints.loc[stints[f'lineup_{side.lower()}'].notna()]
    missing = stints.loc[stints[f'lineup_{side.lower()}'].isna()]
    total = int(stints.duration_seconds.sum())
    unknown = int(missing.duration_seconds.sum())
    complete = missing.empty
    own, opp = ('a', 'b') if side == 'A' else ('b', 'a')
    pf = int(stints[f'points_{own}'].sum())
    pa = int(stints[f'points_{opp}'].sum())
    missing_pf = int(missing[f'points_{own}'].sum())
    missing_pa = int(missing[f'points_{opp}'].sum())
    sec = reference_values(p.official_seconds)
    pm = reference_values(p.official_plus_minus)
    notes, failures = [], []
    expected_sec = 5 * total
    expected_pm = 5 * (pf - pa)
    minutes_coarse = bool(sec is not None and (sec > 0).any() and (sec[sec > 0] % 60 == 0).all())
    # One rounded value per player can shift the total. The per-player
    # comparison below still uses the configured tolerance, never this sum bound.
    sec_valid = sec is not None and sec.between(0, total).all() and abs(int(sec.sum())-expected_sec) <= len(p)*tolerance and not minutes_coarse
    pm_valid = pm is not None and pm.between(-pa, pf).all() and int(pm.sum()) == expected_pm
    if not sec_valid: notes.append('MINUTES_REFERENCE_MISSING_COARSE_OR_INCONSISTENT')
    if not pm_valid: notes.append('PLUS_MINUS_REFERENCE_MISSING_OR_INCONSISTENT')
    p['residual_seconds'] = p.official_seconds - p.known_seconds
    p['residual_plus_minus'] = p.official_plus_minus - p.known_plus_minus
    p['residual_seconds_bound_ok'] = p.residual_seconds.between(-tolerance, unknown+tolerance).astype('boolean') if sec_valid else pd.Series(pd.NA,index=p.index,dtype='boolean')
    p['residual_pm_bound_ok'] = p.residual_plus_minus.between(-missing_pa, missing_pf).astype('boolean') if pm_valid else pd.Series(pd.NA,index=p.index,dtype='boolean')
    if int(p.known_seconds.sum()) != 5*int(known.duration_seconds.sum()): failures.append('MINUTE_CONSERVATION')
    if int(p.known_plus_minus.sum()) != 5*int(known.plus_minus_a.sum())*(1 if side == 'A' else -1): failures.append('PM_CONSERVATION')
    if sec_valid and not p.residual_seconds_bound_ok.all(): failures.append('MINUTE_MISMATCH' if complete else 'RESIDUAL_MINUTE_OUT_OF_BOUNDS')
    if pm_valid and not p.residual_pm_bound_ok.all(): failures.append('PM_MISMATCH' if complete else 'RESIDUAL_PM_OUT_OF_BOUNDS')
    if failures: status = 'FAIL'
    elif not complete: status = 'PARTIAL'
    elif not (sec_valid and pm_valid): status = 'REVIEW_REFERENCE'
    elif p.residual_seconds.eq(0).all(): status = 'VERIFIED_EXACT'
    else: status = 'VERIFIED_TOLERANCE'
    return dict(team_side=side, status=status, complete=complete, roster_count=len(p),
                game_seconds=total, known_seconds=total-unknown, unknown_seconds=unknown,
                unknown_points_for=missing_pf, unknown_points_against=missing_pa,
                official_seconds_sum=int(sec.sum()) if sec is not None else None,
                official_pm_sum=int(pm.sum()) if pm is not None else None,
                expected_seconds_sum=expected_sec, expected_pm_sum=expected_pm,
                minutes_reference_valid=bool(sec_valid), pm_reference_valid=bool(pm_valid), minutes_coarse_suspected=minutes_coarse,
                max_abs_seconds_error=float(p.residual_seconds.abs().max()) if complete and sec_valid else None,
                max_abs_pm_error=float(p.residual_plus_minus.abs().max()) if complete and pm_valid else None,
                residual_seconds_violations=int((~p.residual_seconds_bound_ok).sum()) if sec_valid else None,
                residual_pm_violations=int((~p.residual_pm_bound_ok).sum()) if pm_valid else None,
                issues=';'.join(failures+notes)), p


def validate_game(pbp, box_players, box_teams, period_scores, metadata=None, tolerance=2, *, lineup_result=None, stint_result=None):
    """Return game, team, player and unresolved-period diagnostics.

    Structural failures raise ValueError (batch records ERROR). A mismatch
    against a usable reference gives FAIL. Unknown lineups never get PASS.
    Metadata, if absent, prevents game-level verification.
    Optional precomputed results must come from these exact same inputs.
    """
    if pbp.empty:
        return {'status':'SKIP','issues':'NO_PBP'}, [], pd.DataFrame(), []
    if lineup_result is None:
        lineup_result = reconstruct_lineups(pbp, box_players)
    s,d = build_stints(pbp, box_players, lineup_result=lineup_result) if stint_result is None else stint_result
    # Verify official period identifiers and totals independently of build_stints.
    q = period_scores
    keys = [(integer(r.period_number,'period'),r.team_side) for r in q.itertuples(index=False)]
    if len(set(keys)) != len(keys): raise ValueError('Duplicate period score row')
    expected = dict(zip(keys,[integer(v,'period points') for v in q.points]))
    actual = {(int(r.period_number), side):getattr(r,f'points_{side.lower()}') for r in d.itertuples(index=False) for side in SIDES}
    if len(d)<4 or actual != expected: raise ValueError('Period score or count mismatch')
    if sorted(box_teams.team_side.tolist()) != ['A','B']: raise ValueError('Expected exactly two team rows')
    final = {r.team_side:integer(r.score,'final score') for r in box_teams.itertuples(index=False)}
    if final != {side:int(s[f'points_{side.lower()}'].sum()) for side in SIDES}: raise ValueError('Final score mismatch')
    # Durations, endpoints and score continuity, including zero-time stints.
    total = 2400 + 300*(len(d)-4)
    if int(s.duration_seconds.sum()) != total or s.duration_seconds.lt(0).any(): raise ValueError('Invalid stint coverage')
    if s.start_elapsed.iloc[0] != 0 or s.end_elapsed.iloc[-1] != total or list(s.end_elapsed.iloc[:-1]) != list(s.start_elapsed.iloc[1:]): raise ValueError('Discontinuous stint intervals')
    if not (s.end_elapsed-s.start_elapsed).eq(s.duration_seconds).all(): raise ValueError('Stint duration mismatch')
    for side in SIDES:
        low=side.lower(); roster=set(box_players.loc[box_players.team_side.eq(side),'player_id'])
        for lineup in s[f'lineup_{low}'].dropna():
            if len(lineup)!=5 or len(set(lineup))!=5 or not set(lineup)<=roster: raise ValueError('Invalid lineup roster or size')
        if list(s[f'score_{low}_end'].iloc[:-1]) != list(s[f'score_{low}_start'].iloc[1:]): raise ValueError('Discontinuous stint score')
    notes = []
    if metadata is None: notes.append('RAW_METADATA_UNAVAILABLE')
    else:
        if metadata.get('statusCode') not in ('VALID','CLOS') or metadata.get('isLive') is not False or metadata.get('gameResultStatusCode') != 'VALID': notes.append('GAME_NOT_CONFIRMED_COMPLETE')
        if metadata.get('gameStatisticStatusCode') != 'VALID' or metadata.get('gamePlayByPlayStatusCode') != 'VALID': notes.append('SOURCE_STATUS_NOT_VALID')
        last = 'Q4' if len(d)==4 else f'OT{len(d)-4}'
        if metadata.get('currentPeriod') != last: raise ValueError('Raw final period disagrees with reconstruction')
        if any(metadata.get(f'team{side}Score') != final[side] for side in SIDES): raise ValueError('Raw final score mismatch')
    flags = []
    if d.clock_reversals.sum(): flags.append('CLOCK_REVERSAL')
    if d.unobserved_tail_seconds.sum(): flags.append('UNOBSERVED_TAIL')
    if (~d.end_marker).any(): flags.append('MISSING_END_MARKER')
    totals=player_totals(s,box_players)
    teams, players = [], []
    for side in SIDES:
        t,p=classify_team(totals.loc[totals.team_side.eq(side)],s,side,tolerance)
        teams.append(t); players.append(p)
    statuses={t['status'] for t in teams}
    if 'FAIL' in statuses: status='FAIL'
    elif 'PARTIAL' in statuses: status='PARTIAL'
    elif 'REVIEW_REFERENCE' in statuses or notes: status='REVIEW_REFERENCE'
    elif 'VERIFIED_TOLERANCE' in statuses: status='VERIFIED_TOLERANCE'
    else: status='VERIFIED_EXACT'
    # Keep clock flags orthogonal to verification against references.
    results,_=lineup_result
    for t in teams:
        t['ot_boundary_inferred_team_periods'] = sum(
            r.team_side == t['team_side'] and r.inference_method == 'OT_MIN_BOUNDARY_CHANGE' for r in results)
    unresolved=[]
    for r in results:
        if r.status not in RESOLVED:
            unresolved.append(dict(period_number=r.period_number,team_side=r.team_side,status=r.status,
                                   transition_candidates=r.transition_candidates,actor_candidates=r.actor_candidates,
                                   min_actor_conflicts=r.min_actor_conflicts,conflict_event_indices=str(r.conflict_event_indices)))
    g=dict(status=status, issues=';'.join(notes+[t['issues'] for t in teams if t['issues']]),
           clock_flags=';'.join(flags), periods=len(d), overtime_periods=len(d)-4,game_seconds=total,
           both_known_seconds=int(s.loc[s.lineup_a.notna()&s.lineup_b.notna(),'duration_seconds'].sum()),
           unresolved_team_periods=len(unresolved), assist_inferred_team_periods=sum(r.inference_method=='MATCHED_ASSIST' for r in results), ot_boundary_inferred_team_periods=sum(r.inference_method=='OT_MIN_BOUNDARY_CHANGE' for r in results),
           clock_reversals=int(d.clock_reversals.sum()),
           unobserved_tail_seconds=int(d.unobserved_tail_seconds.sum()),missing_end_markers=int((~d.end_marker).sum()),
           verified_team_count=sum(t['status'].startswith('VERIFIED_') for t in teams),tolerance_seconds=tolerance)
    return g,teams,pd.concat(players,ignore_index=True),unresolved
