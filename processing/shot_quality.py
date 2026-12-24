"""Conservative, auditable corrections of inconsistent shot results."""
from collections import Counter
import pandas as pd

POINTS = {'P2': 2, 'P3': 3, 'FT': 1}
FIELDS = {'P2': ('fg2_made','fg2_attempted'),
          'P3': ('fg3_made','fg3_attempted'),
          'FT': ('ft_made','ft_attempted')}


def normalize_shot_results(events, players, teams, periods):
    """Preserve made; change made_effective only if all cross-checks agree.

    Requires a made FG immediately followed by an opposing block and rebound,
    all at the same clock, with a zero source score on the shot. The complete
    proposed correction must reconcile every player/team shooting total,
    every period and each remaining made-shot score snapshot.
    """
    events = events.copy()
    events['made_effective'] = events['made'].astype('boolean')
    events['shot_correction_reason'] = pd.Series(pd.NA, index=events.index, dtype='string')
    if events.empty:
        return events
    rows = events.to_dict('records')

    def known(v):
        return not pd.isna(v)

    def is_value(v, target):
        return known(v) and v == target

    candidates = []
    for i in range(len(rows)-2):
        a,b,c = rows[i:i+3]
        if (a['action_code'] not in ('P2','P3') or
            not is_value(a['made'], True) or
            b['action_code'] != 'BS' or c['action_code'] not in ('REB','TREB')):
            continue
        if not (a['team_side'] in ('A','B') and
                b['team_side'] in ('A','B') and a['team_side'] != b['team_side'] and
                c['team_side'] in ('A','B') and known(a['player_id']) and
                known(b['player_id']) and known(a['clock_seconds']) and
                all(is_value(x['clock_seconds'],a['clock_seconds']) and
                    is_value(x['period_number'],a['period_number']) for x in (b,c)) and
                is_value(a['score_a'],0) and is_value(a['score_b'],0)):
            continue
        candidates.append(i)
    if not candidates:
        return events

    # Refuse to infer anything if source box/period data is incomplete.
    if len(teams)!=2 or set(teams['team_side'])!={'A','B'} or players.empty or periods.empty:
        return events
    if players.duplicated(['team_side','player_id']).any() or periods.duplicated(['team_side','period_number']).any():
        return events

    def agrees(changed):
        pc,tc,qc = Counter(),Counter(),Counter()
        running = {'A':0,'B':0}
        player_keys = set(zip(players['team_side'],players['player_id']))
        period_keys = set(zip(periods['team_side'],periods['period_number']))
        for i,e in enumerate(rows):
            action=e['action_code']
            if action not in POINTS:
                continue
            side,pid,pn=e['team_side'],e['player_id'],e['period_number']
            if (not known(pid) or not known(e['made']) or
                (side,pid) not in player_keys or (side,pn) not in period_keys):
                return False
            made=bool(e['made']) and i not in changed
            for counts,key in ((pc,(side,pid,action)),(tc,(side,action))):
                counts[key+('attempt',)]+=1
                counts[key+('made',)]+=int(made)
            if made:
                running[side]+=POINTS[action]
                qc[(side,pn)]+=POINTS[action]
                if not (is_value(e['score_a'],running['A']) and is_value(e['score_b'],running['B'])):
                    return False
        for frame,counts,keycols in ((players,pc,['team_side','player_id']),(teams,tc,['team_side'])):
            for r in frame.to_dict('records'):
                key=tuple(r[k] for k in keycols)
                for action,(m,a) in FIELDS.items():
                    if not (is_value(r.get(m),counts[key+(action,'made')]) and
                            is_value(r.get(a),counts[key+(action,'attempt')])):
                        return False
        for r in periods.to_dict('records'):
            if not is_value(r['points'],qc[(r['team_side'],r['period_number'])]):
                return False
        for r in teams.to_dict('records'):
            if not is_value(r['score'],running[r['team_side']]):
                return False
        return True

    if agrees(set(candidates)):
        for i in candidates:
            idx=events.index[i]
            events.at[idx,'made_effective']=False
            events.at[idx,'shot_correction_reason']='blocked_shot_verified_by_box_period_and_score'
    return events
