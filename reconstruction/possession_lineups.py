"""Join candidate possessions and stints without duplicating points or time.

Positive-duration overlap and source-event membership are independent.
No possession-credit convention is imposed on downstream analytics.
"""
from collections import defaultdict
import pandas as pd
from reconstruction.stints import build_stints
from reconstruction.possessions import reconstruct_possessions

KEY = ['competition_id', 'game_id', 'period_number']
TERMINAL = {'MADE_FIELD_GOAL', 'MADE_FINAL_FT', 'DEFENSIVE_REBOUND', 'TURNOVER', 'JUMP_BALL'}


def integrate_possession_lineups(possessions, ledger, stints):
    """Return segments, full event-to-stint ledger, possession coverage.

    Inputs are the in-memory outputs of the two engines for one game.
    Time shares are descriptive only; zero-duration possessions have no
    time share. A terminal link is provided only for a linked terminal
    event of an ordinary observed ending, not an inferred boundary.
    """
    if ledger.empty and possessions.empty and stints.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    if ledger.empty or stints.empty:
        raise ValueError('Missing event ledger or stints')
    for frame, ident in ((ledger, 'event_index'), (stints, 'stint_id'), (possessions, 'possession_id')):
        if not frame.empty:
            if frame[ident].isna().any() or frame[ident].duplicated().any():
                raise ValueError(f'Invalid {ident}')
            if frame[['competition_id','game_id']].drop_duplicates().values.tolist() != ledger[['competition_id','game_id']].drop_duplicates().values.tolist():
                raise ValueError('Game identity mismatch')
    if len(ledger[['competition_id','game_id']].drop_duplicates()) != 1:
        raise ValueError('Expected a single game')
    ss = {int(s.stint_id):s for s in stints.itertuples(index=False)}
    pp = {int(p.possession_id):p for p in possessions.itertuples(index=False)}
    by_period = defaultdict(list)
    for s in ss.values():
        by_period[s.period_number].append(s)
        if s.end_elapsed-s.start_elapsed != s.duration_seconds or s.duration_seconds<0:
            raise ValueError('Invalid stint duration')
    for q, group in by_period.items():
        group.sort(key=lambda s:s.stint_id)
        if any(a.end_elapsed != b.start_elapsed for a,b in zip(group,group[1:])):
            raise ValueError('Noncontiguous stints')
    # Event range boundaries come from source order, not clock; the final
    # source row of an atomic substitution belongs to the old stint.
    event_rows=[]; event_lookup={}; linked=defaultdict(list); by_stint=defaultdict(list)
    for e in ledger.itertuples(index=False):
        matches=[s for s in by_period[e.period_number] if pd.notna(s.first_event_index) and s.first_event_index<=e.event_index<=s.last_event_index]
        if len(matches)!=1: raise ValueError(f'Event {e.event_index} belongs to {len(matches)} stints')
        s=matches[0]; sid=int(s.stint_id)
        if not s.start_elapsed<=e.elapsed_seconds<=s.end_elapsed:
            raise ValueError('Event outside stint clock interval')
        pid=int(e.possession_id) if pd.notna(e.possession_id) else None
        if pid is not None:
            if pid not in pp or pp[pid].period_number!=e.period_number:
                raise ValueError('Invalid possession event link')
            if not pp[pid].start_elapsed<=e.elapsed_seconds<=pp[pid].end_elapsed:
                raise ValueError('Linked event outside possession clock interval')
            linked[pid,sid].append(e)
        elif e.point_allocation=='POSSESSION': raise ValueError('Scoring event missing possession')
        event_lookup[int(e.event_index)]=(sid,pid)
        by_stint[sid].append(e)
        event_rows.append(dict(**e._asdict(),stint_id=sid,lineup_a=s.lineup_a,lineup_b=s.lineup_b,status_a=s.status_a,status_b=s.status_b,inference_method_a=s.inference_method_a,inference_method_b=s.inference_method_b))
    for sid,s in ss.items():
        for side in ('a','b'):
            if sum(getattr(e,f'points_{side}') for e in by_stint[sid])!=getattr(s,f'points_{side}'):
                raise ValueError('Stint point conservation failed')
    segments=[]; coverage=[]
    for pid,p in pp.items():
        if p.duration_seconds<0 or p.end_elapsed-p.start_elapsed!=p.duration_seconds:
            raise ValueError('Invalid possession duration')
        q=p.period_number; local=[]
        terminal=None
        if p.end_reason in TERMINAL and pd.notna(p.end_boundary_event_index):
            link=event_lookup.get(int(p.end_boundary_event_index))
            if link and link[1]==pid: terminal=link[0]
        for s in by_period[q]:
            sid=int(s.stint_id); ev=linked.get((pid,sid),[])
            lo=max(p.start_elapsed,s.start_elapsed); hi=min(p.end_elapsed,s.end_elapsed)
            dur=max(0,hi-lo)
            if not dur and not ev: continue
            if not dur:
                # Source-order linked events at a shared clock establish
                # participation even without positive time overlap.
                lo=min(e.elapsed_seconds for e in ev); hi=lo
            a=sum(e.points_a for e in ev); b=sum(e.points_b for e in ev)
            row=dict(competition_id=p.competition_id,game_id=p.game_id,period_number=q,
                possession_id=pid,stint_id=sid,offense_team_side=p.offense_team_side,
                start_elapsed=lo,end_elapsed=hi,duration_seconds=dur,
                time_share=dur/p.duration_seconds if p.duration_seconds else None,
                linked_events=len(ev),first_linked_event_index=min((e.event_index for e in ev),default=None),
                last_linked_event_index=max((e.event_index for e in ev),default=None),
                points_a=a,points_b=b,offense_points=a if p.offense_team_side=='A' else b,
                field_goal_attempts=sum(e.action_code in ('P2','P3') for e in ev),
                free_throw_attempts=sum(e.action_code=='FT' for e in ev),
                turnovers=sum(e.action_code in ('TO','TTO') for e in ev),
                offensive_rebounds=sum(e.event_role=='REBOUND' and e.team_side==p.offense_team_side for e in ev),
                terminal_event_link=sid==terminal,lineup_a=s.lineup_a,lineup_b=s.lineup_b,
                status_a=s.status_a,status_b=s.status_b,inference_method_a=s.inference_method_a,
                inference_method_b=s.inference_method_b,possession_confidence=p.confidence,
                possession_flags=p.flags,both_lineups_known=s.lineup_a is not None and s.lineup_b is not None)
            local.append(row)
        if sum(r['duration_seconds'] for r in local)!=p.duration_seconds:
            raise ValueError('Possession time conservation failed')
        for name in ('offense_points','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds'):
            target=p.points if name=='offense_points' else getattr(p,name)
            if sum(r[name] for r in local)!=target:
                raise ValueError(f'Possession {name} conservation failed')
        if sum(r['points_a']+r['points_b'] for r in local)!=p.points:
            raise ValueError('Unexpected opposing points in possession')
        segments.extend(local)
        known=[r for r in local if r['both_lineups_known']]
        coverage.append(dict(competition_id=p.competition_id,game_id=p.game_id,period_number=q,possession_id=pid,
            offense_team_side=p.offense_team_side,duration_seconds=p.duration_seconds,points=p.points,
            possession_confidence=p.confidence,possession_flags=p.flags,segments=len(local),
            positive_time_segments=sum(r['duration_seconds']>0 for r in local),
            event_only_segments=sum(r['duration_seconds']==0 for r in local),
            both_known_seconds=sum(r['duration_seconds'] for r in known),
            both_known_points=sum(r['offense_points'] for r in known),
            both_known_all_segments=bool(local) and len(known)==len(local),
            has_ot_inference=any('OT_MIN_BOUNDARY_CHANGE' in (r['inference_method_a'],r['inference_method_b']) for r in local),
            terminal_stint_id=terminal,terminal_lineups_known=terminal is not None and any(r['terminal_event_link'] and r['both_lineups_known'] for r in local)))
    return pd.DataFrame(segments),pd.DataFrame(event_rows),pd.DataFrame(coverage)


def reconstruct_possession_lineups(pbp, box_players):
    p,e,_=reconstruct_possessions(pbp)
    s,_=build_stints(pbp,box_players)
    return integrate_possession_lineups(p,e,s)
