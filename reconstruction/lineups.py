"""Conservative, period-wise five-player reconstruction for standard FIBA games.

Uses roster, Q1 starters, normalized substitutions and selected actor events.
Never fits official minutes or plus/minus; never invents missing substitutions.
A unique solution is conditional on the observed constraints, not ground truth.
An explicitly marked overtime continuity heuristic may resolve one unknown slot.
"""
from dataclasses import dataclass
from itertools import combinations
import pandas as pd
from reconstruction.substitutions import normalize_substitutions

ACTOR_CODES = frozenset({'P2','P3','FT','REB','ST','BS','TO','JB'})
SIDES = ('A','B')

@dataclass(frozen=True)
class PeriodResult:
    period_number: int
    team_side: str
    status: str
    transition_candidates: int
    actor_candidates: int
    min_actor_conflicts: int | None
    conflict_event_indices: tuple[int, ...]
    initial: tuple[int, ...] | None
    final: tuple[int, ...] | None
    previous_end: tuple[int, ...] | None
    boundary_changed: bool | None
    inference_method: str | None = None
    inference_event_indices: tuple[int, ...] = ()


def _ids(values):
    out = []
    for value in values:
        if pd.isna(value) or int(value) != float(value) or int(value) <= 0:
            raise ValueError(f'Invalid player ID: {value!r}')
        out.append(int(value))
    if len(set(out)) != len(out):
        raise ValueError('Duplicate player ID in team roster')
    return set(out)


def _matched_assists(rows, side):
    """Only immediate same-clock ASS following a made teammate field goal.

    This is secondary evidence for ambiguity, not a global hard constraint.
    Delayed assists and assists separated from a shot by any event are ignored.
    """
    out = {}
    for shot, assist in zip(rows, rows[1:]):
        made = getattr(shot, 'made_effective', None)
        if (shot.action_code in ('P2','P3') and pd.notna(made) and made == True
                and assist.action_code == 'ASS'
                and pd.notna(shot.team_side) and pd.notna(assist.team_side)
                and shot.team_side == assist.team_side == side
                and shot.clock_seconds == assist.clock_seconds
                and shot.period_number == assist.period_number
                and pd.notna(shot.player_id) and pd.notna(assist.player_id)
                and shot.player_id != assist.player_id):
            out[int(assist.event_index)] = int(assist.player_id)
    return out


def _assisted_candidates(clean, rows, side, changes):
    evidence = _matched_assists(rows, side)
    if not evidence:
        return [], ()
    matched = []
    for option in clean:
        on = set(option[0])
        for i in sorted(changes.keys() | evidence.keys()):
            if i in changes:
                t = changes[i]
                on = (on-set(t.players_out))|set(t.players_in)
            elif evidence[i] not in on:
                break
        else:
            matched.append(option)
    return matched, tuple(sorted(evidence))


def _overtime_candidate(clean, previous):
    """One missing slot, unique minimum boundary change, at most one replacement.

    This is a continuity hypothesis, not a proof of the unobserved fifth player.
    Never consult box-score minutes, plus/minus, or playing status.
    """
    if previous is None or len(clean) < 2:
        return None
    common = set.intersection(*(set(v[0]) for v in clean))
    if len(common) != 4:
        return None
    distances = [len(set(v[0]) - set(previous)) for v in clean]
    best = min(distances)
    if best > 1 or distances.count(best) != 1:
        return None
    return clean[distances.index(best)]


def _solve(period, side, roster, starters, rows, transitions, previous,
           allow_ot_inference=True, previous_heuristic=False):
    changes = {t.first_event_index:t for t in transitions}
    acts = {int(r.event_index): int(r.player_id) for r in rows
            if pd.notna(r.team_side) and r.team_side == side and r.action_code in ACTOR_CODES and pd.notna(r.player_id)}
    if any(not (set(t.players_in)|set(t.players_out)) <= roster for t in transitions):
        raise ValueError('Substitution player outside roster')
    required, excluded, touched = set(), set(), set()
    for t in transitions:
        required |= set(t.players_out)-touched
        excluded |= set(t.players_in)-touched
        touched |= set(t.players_in)|set(t.players_out)
    if period == 1:
        options = [starters]
    elif len(required) > 5 or required & excluded:
        options = []
    else:
        options = (required|set(extra) for extra in combinations(sorted(roster-required-excluded),5-len(required)))
    timeline = sorted(changes.keys()|acts.keys())
    feasible = []
    for start in options:
        on = start.copy()
        bad = []
        for i in timeline:
            if i in changes:
                t = changes[i]
                ins, outs = set(t.players_in),set(t.players_out)
                if not outs <= on or ins & on:
                    break
                on = (on-outs)|ins
            elif acts[i] not in on:
                bad.append(i)
        else:
            feasible.append((tuple(sorted(start)),tuple(sorted(on)),tuple(bad)))
    best = min((len(v[2]) for v in feasible),default=None)
    clean = [v for v in feasible if not v[2]]
    initial = final = None
    conflicts = ()
    inference_method = None
    inference_events = ()
    if not feasible:
        status = 'NO_TRANSITION_SOLUTION'
    elif not clean:
        status = 'ACTOR_CONFLICT'
        conflicts = tuple(sorted({i for v in feasible if len(v[2]) == best for i in v[2]}))
    elif len(clean)>1:
        # Narrowly linked assist evidence has priority. The separate OT
        # heuristic is deliberately restricted to a single unknown slot.
        matched, indices = _assisted_candidates(clean, rows, side, changes)
        if len(matched) == 1:
            initial, final, _ = matched[0]
            status = 'INFERRED'
            inference_method = 'MATCHED_ASSIST'
            inference_events = indices
        else:
            status = 'AMBIGUOUS'
            # If assist evidence exists but contradicts every candidate, abstain.
            # Never chain one OT heuristic directly from another.
            if (period > 4 and allow_ot_inference and not previous_heuristic
                    and (not indices or matched)):
                candidate = _overtime_candidate(matched if indices else clean, previous)
                if candidate is not None:
                    initial, final, _ = candidate
                    status = 'INFERRED'
                    inference_method = 'OT_MIN_BOUNDARY_CHANGE'
                    inference_events = indices
    else:
        initial, final, _ = clean[0]
        if period == 1:
            status = 'STARTERS'
        elif initial == previous:
            status = 'CONTINUITY'
        else:
            status = 'INFERRED'
    boundary = None if previous is None or initial is None else initial != previous
    result = PeriodResult(period,side,status,len(feasible),len(clean),best,conflicts,initial,final,previous,boundary,inference_method,inference_events)
    # State before/after each source event. Separate groups are atomic:
    # intermediate rows carry no valid before/after snapshot until completion.
    snapshots = {}
    on = set(initial) if initial is not None else None
    member = {i:t for t in transitions for i in t.source_event_indices}
    for r in rows:
        i = int(r.event_index)
        before = tuple(sorted(on)) if on is not None else None
        t = member.get(i)
        if t and on is not None:
            if i == t.last_event_index:
                on = (on-set(t.players_out))|set(t.players_in)
            if i != t.first_event_index:
                before = None
        after = tuple(sorted(on)) if on is not None else None
        if t and i != t.last_event_index:
            after = None
        snapshots[i] = (before,after)
    return result,snapshots


def reconstruct_lineups(pbp: pd.DataFrame, box_players: pd.DataFrame, *, allow_ot_inference=True):
    """Return (period results, event states dataframe); empty PBP is a caller SKIP.

    One event row per PBP event; unresolved side-periods have null lineups.
    Full-clock substitutions are processed in event order, even before STARTP.
    Initial is the pre-first-event reference state, not necessarily tipoff lineup.
    Set allow_ot_inference=False to disable the optional continuity hypothesis.
    """
    columns = ['event_index','period_number','clock_seconds','action_code',
               'lineup_a_before','lineup_a_after','lineup_b_before','lineup_b_after','status_a','status_b',
               'inference_method_a','inference_method_b']
    if pbp.empty:
        return [],pd.DataFrame(columns=columns)
    transitions = normalize_substitutions(pbp)
    if not set(box_players.team_side.unique()) <= set(SIDES):
        raise ValueError('Unknown roster team side')
    for key in ('competition_id','game_id'):
        if set(box_players[key].unique()) != set(pbp[key].unique()):
            raise ValueError(f'Box/PBP {key} mismatch')
    roster = {s:_ids(box_players.loc[box_players.team_side.eq(s),'player_id']) for s in SIDES}
    starters = {s:_ids(box_players.loc[box_players.team_side.eq(s)&box_players.is_starter.eq(True),'player_id']) for s in SIDES}
    if any(len(starters[s])!=5 for s in SIDES) or roster['A']&roster['B']:
        raise ValueError('Invalid starting five or overlapping rosters')
    period_values = pbp.period_number.tolist()
    if any(pd.isna(v) or int(v)!=float(v) or int(v)<1 for v in period_values):
        raise ValueError('Invalid period number')
    if any(a>b for a,b in zip(period_values,period_values[1:])):
        raise ValueError('Periods out of order')
    periods = [int(x) for x in pbp.period_number.drop_duplicates()]
    if periods != list(range(1,len(periods)+1)):
        raise ValueError('Periods missing or out of order')
    previous = dict.fromkeys(SIDES)
    previous_heuristic = dict.fromkeys(SIDES, False)
    results,output = [],[]
    for period in periods:
        rows = list(pbp.loc[pbp.period_number.eq(period)].itertuples(index=False))
        states, statuses, methods = {},{},{}
        for side in SIDES:
            relevant = [t for t in transitions if t.period_number==period and t.team_side==side]
            result,states[side] = _solve(period,side,roster[side],starters[side],rows,relevant,previous[side],
                                          allow_ot_inference,previous_heuristic[side])
            results.append(result)
            statuses[side]=result.status
            methods[side]=result.inference_method
            previous[side]=result.final
            previous_heuristic[side]=result.inference_method == 'OT_MIN_BOUNDARY_CHANGE'
        for r in rows:
            i=int(r.event_index)
            output.append((i,period,r.clock_seconds,r.action_code,*states['A'][i],*states['B'][i],statuses['A'],statuses['B'],methods['A'],methods['B']))
    frame=pd.DataFrame(output,columns=columns)
    frame.insert(0,'game_id',int(pbp.game_id.iloc[0]))
    frame.insert(0,'competition_id',int(pbp.competition_id.iloc[0]))
    return results,frame
