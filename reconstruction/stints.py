"""Build period-local stints from the lineup engine, without fitting box scores."""
import pandas as pd
from reconstruction.lineups import reconstruct_lineups

SIDES = ('A', 'B')
RESOLVED = {'STARTERS', 'CONTINUITY', 'INFERRED'}


def integer(v, name):
    if pd.isna(v) or int(v) != float(v):
        raise ValueError(f'Invalid {name}: {v}')
    return int(v)


def build_stints(pbp, box_players, *, lineup_result=None):
    """Return stints and period diagnostics. Standard 4x600s, OT 300s.

    Use a monotone elapsed-time envelope within each period; flag every
    affected event. A substitution takes effect after its last source row.
    Atomic intermediate snapshots are not mistaken for unresolved lineups.
    Unknown side-periods remain unknown; score and clock stay available.
    lineup_result is an internal reuse option for the exact same input frames.
    """
    # Internal pipeline may reuse the result computed for the same inputs.
    results, states = reconstruct_lineups(pbp, box_players) if lineup_result is None else lineup_result
    if pbp.empty:
        return pd.DataFrame(), pd.DataFrame()
    if len(states) != len(pbp) or list(states.event_index) != list(pbp.event_index):
        raise ValueError('Lineup event alignment mismatch')
    lookup = {(r.period_number, r.team_side): r for r in results}
    game = integer(pbp.game_id.iloc[0], 'game_id')
    comp = integer(pbp.competition_id.iloc[0], 'competition_id')
    rows, diagnostics = [], []
    score = (0, 0)
    offset = 0
    for period, group in pbp.groupby('period_number', sort=False):
        period = int(period)
        duration = 600 if period <= 4 else 300
        rr = [lookup[period, s] for s in SIDES]
        on = tuple(r.initial for r in rr)
        t = 0
        start = 0
        first = last = None
        start_score = score
        affected = reversals = 0
        previous_raw = 0
        period_start = score
        period_states = states.loc[states.period_number.eq(period)]
        def close(end):
            rows.append(dict(competition_id=comp, game_id=game, period_number=period,
                             stint_id=len(rows)+1, start_clock=duration-start,
                             end_clock=duration-end, start_elapsed=offset+start,
                             end_elapsed=offset+end, duration_seconds=end-start,
                             lineup_a=on[0], lineup_b=on[1], status_a=rr[0].status,
                             status_b=rr[1].status,
                             inference_method_a=rr[0].inference_method,
                             inference_method_b=rr[1].inference_method, first_event_index=first,
                             last_event_index=last, score_a_start=start_score[0],
                             score_b_start=start_score[1], score_a_end=score[0],
                             score_b_end=score[1], points_a=score[0]-start_score[0],
                             points_b=score[1]-start_score[1],
                             plus_minus_a=(score[0]-start_score[0])-(score[1]-start_score[1]),
                             clock_adjusted_events=affected))
        for p, s in zip(group.itertuples(index=False), period_states.itertuples(index=False)):
            raw = duration-integer(p.clock_seconds, 'clock_seconds')
            if not 0 <= raw <= duration:
                raise ValueError(f'Clock outside period at {p.event_index}')
            reversals += int(raw < previous_raw)
            previous_raw = raw
            adjusted = raw < t
            t = max(t, raw)
            next_score = tuple(integer(getattr(p, f'running_score_{side.lower()}'), 'running score') for side in SIDES)
            delta = tuple(b-a for a,b in zip(score,next_score))
            if p.action_code in ('P2','P3','FT'):
                if pd.isna(p.made_effective) or p.made_effective not in (True,False):
                    raise ValueError('Unknown shot result')
                value = {'P2':2,'P3':3,'FT':1}[p.action_code] if p.made_effective else 0
                if p.team_side not in SIDES or delta != tuple(value if p.team_side == side else 0 for side in SIDES):
                    raise ValueError(f'Score delta disagrees with shot at {p.event_index}')
            elif delta != (0,0):
                raise ValueError(f'Non-shot scoring event {p.event_index}')
            for i, side in enumerate(SIDES):
                before = getattr(s,f'lineup_{side.lower()}_before')
                if before is not None and before != on[i]:
                    raise ValueError('Lineup continuity mismatch')
            if first is None:
                first = int(p.event_index)
            last = int(p.event_index)
            affected += int(adjusted)
            score = next_score
            after = tuple(getattr(s,f'lineup_{side.lower()}_after') or on[i] for i,side in enumerate(SIDES))
            if after != on:
                if p.action_code != 'SUBST':
                    raise ValueError('Unexpected lineup change')
                close(t)
                on = after
                start = t
                start_score = score
                first = last = None
                affected = 0
        # Completed-game assumption: period clock runs through zero even if
        # the final marker is absent. Expose the unobserved tail explicitly.
        close(duration)
        diagnostics.append(dict(competition_id=comp,game_id=game,period_number=period,
                                duration_seconds=duration,clock_reversals=reversals,
                                last_observed_elapsed=t,unobserved_tail_seconds=duration-t,
                                end_marker=bool((group.action_code.isin(['ENDP','ENDG']) & group.clock_seconds.eq(0)).any()),
                                points_a=score[0]-period_start[0],points_b=score[1]-period_start[1]))
        offset += duration
    return pd.DataFrame(rows), pd.DataFrame(diagnostics)


def player_totals(stints, box_players):
    """Aggregate known side-periods; never label a partial total full-game."""
    out = []
    total = int(stints.duration_seconds.sum())
    for side in SIDES:
        key = f'lineup_{side.lower()}'
        known = stints.loc[stints[key].notna()]
        coverage = int(known.duration_seconds.sum())
        complete = len(known) == len(stints)
        seconds, pm = {}, {}
        for r in known.itertuples(index=False):
            for p in getattr(r,key):
                seconds[p] = seconds.get(p,0)+r.duration_seconds
                pm[p] = pm.get(p,0)+r.plus_minus_a*(1 if side=='A' else -1)
        for b in box_players.loc[box_players.team_side.eq(side)].itertuples(index=False):
            p = int(b.player_id)
            sec = seconds.get(p,0)
            plus = pm.get(p,0)
            out.append(dict(competition_id=int(b.competition_id),game_id=int(b.game_id),team_side=side,player_id=p,
                            first_name=b.first_name,last_name=b.last_name,coverage_seconds=coverage,
                            game_seconds=total,complete=complete,known_seconds=sec,known_plus_minus=plus,
                            reconstructed_seconds=sec if complete else None,
                            reconstructed_plus_minus=plus if complete else None,
                            official_seconds=b.seconds_played,official_plus_minus=b.plus_minus,
                            seconds_error=sec-b.seconds_played if complete and pd.notna(b.seconds_played) else None,
                            plus_minus_error=plus-b.plus_minus if complete and pd.notna(b.plus_minus) else None))
    frame = pd.DataFrame(out)
    for col in ('reconstructed_seconds','reconstructed_plus_minus','official_seconds',
                'official_plus_minus','seconds_error','plus_minus_error'):
        frame[col] = pd.to_numeric(frame[col]).astype('Float64')
    return frame
