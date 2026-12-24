"""Convert saved FIBA game-page JSON into tables without network access."""
import json
from pathlib import Path
import re
import pandas as pd
from processing.shot_quality import normalize_shot_results
from processing.event_order import inspect_event_order
from collectors.raw_storage import raw_path, read_raw

COMMON_STATS = {
    'points': 'PTS', 'fg_made': 'FGM', 'fg_attempted': 'FGA', 'fg_pct': 'FGP',
    'fg2_made': 'FG2M', 'fg2_attempted': 'FG2A', 'fg2_pct': 'FG2P',
    'fg3_made': 'FG3M', 'fg3_attempted': 'FG3A', 'fg3_pct': 'FG3P',
    'ft_made': 'FTM', 'ft_attempted': 'FTA', 'ft_pct': 'FTP',
    'reb_offensive': 'OR', 'reb_defensive': 'DR', 'reb_total': 'REB',
    'assists': 'AS', 'steals': 'ST', 'blocks': 'BS', 'blocks_received': 'BSR',
    'turnovers': 'TO', 'fouls': 'PF', 'fouls_drawn': 'FD',
    'paint_fg_made': 'FGIM', 'paint_fg_attempted': 'FGIA', 'paint_fg_pct': 'FGIP',
    'efficiency': 'EFF',
}
TEAM_STATS = {
    'biggest_lead': 'A_BL', 'biggest_lead_score': 'A_BLS',
    'biggest_run': 'A_BR', 'biggest_run_score': 'A_BRS',
    'fast_break_points': 'A_FBP', 'points_off_turnovers': 'A_PAT',
    'bench_points': 'A_PFB', 'points_in_paint': 'A_PIP', 'second_chance_points': 'A_SCP',
    'a_act': 'A_ACT', 'a_foul': 'A_FOUL', 'a_tod': 'A_TOD', 'a_tot': 'A_TOT',
    'team_reb_offensive': 'T_OR', 'team_reb_defensive': 'T_DR', 'team_reb_total': 'T_REB',
    'team_fouls': 'T_PF', 'team_turnovers': 'T_TO', 'team_bench_points_flag': 'T_PFB',
    'time_led': 'T_TL',
}
GAME_STATS = {'lead_changes': 'A_LC', 'times_tied': 'A_TT', 'duration': 'DUR', 'attendance': 'SPECT'}
PLAYER_PREFIX = ['game_id','competition_id','team_side','organisation_id','player_id','first_name','last_name','jersey','position','is_captain','is_starter','has_played','minutes','seconds_played']
PLAYER_COLUMNS = PLAYER_PREFIX + list(COMMON_STATS) + ['plus_minus','cb']
TEAM_COLUMNS = ['game_id','competition_id','statistic_system','team_side','organisation_id','score'] + list(COMMON_STATS) + list(TEAM_STATS) + list(GAME_STATS)
PBP_COLUMNS = ['game_id','competition_id','statistic_system','period','period_number','action_id','order','clock','clock_seconds','wall_time_ms','score_a','score_b','action_code','action_family','description','organisation_id','team_side','player_id','player2_id','sub_direction','made','points_attempted','shot_type','shot_x','shot_y','has_location','source_period_index','event_order_method']
PERIOD_COLUMNS = ['game_id','competition_id','team_side','organisation_id','period','period_number','points','points_first_five_min']


def mapped(stats, mapping):
    return {name: stats.get(key) for name, key in mapping.items()}


def seconds(value):
    if value is None or value == '':
        return None
    try:
        m, s = str(value).split(':')
        return int(m) * 60 + int(s)
    except (ValueError, TypeError):
        return None


def period_number(period):
    match = re.fullmatch(r'(Q|OT|O)(\d+)', str(period).upper())
    if not match:
        raise ValueError(f'Unsupported period label: {period!r}')
    return int(match[2]) + (4 if match[1] != 'Q' else 0)


def resolve_team_details(game, details):
    """Resolve box-score sides by organisation identity, not display order.

    If an explicit identity contradicts the game header and cannot be resolved
    uniquely, fail rather than attribute the box score to the wrong team.
    Legacy details without an ID retain their original slot only when no
    explicit mapping contradicts that slot.
    Returns a mapping of canonical side to (source side, detail).
    """
    expected = {}
    for side in ('A', 'B'):
        org = (game.get('team' + side) or {}).get('organisationId')
        if org is not None:
            identity = f'T_{org}'
            if identity in expected:
                raise ValueError(f'Duplicate game organisation ID: {identity}')
            expected[identity] = side
    resolved = {}
    unidentified = []
    for source_side in ('A', 'B'):
        detail = details.get('team' + source_side) or {}
        if not detail:
            continue
        identity = detail.get('Id')
        if identity in (None, ''):
            unidentified.append((source_side, detail))
            continue
        side = expected.get(str(identity))
        if side is None:
            # Preserve old behavior only if the corresponding header ID is
            # unavailable and no known header identity matches the detail.
            if (game.get('team' + source_side) or {}).get('organisationId') is None:
                unidentified.append((source_side, detail))
                continue
            raise ValueError(f'Unmatched box-score organisation ID: {identity}')
        if side in resolved:
            raise ValueError(f'Duplicate box-score organisation ID: {identity}')
        resolved[side] = (source_side, detail)
    for source_side, detail in unidentified:
        if source_side in resolved or any(side != source for side, (source, _) in resolved.items()):
            raise ValueError('Ambiguous box-score team identity')
        resolved[source_side] = (source_side, detail)
    return resolved


def _roster_assignment(raw, mapping):
    """Use exact, nonempty, disjoint player sets, independent of slot order."""
    rosters = {s: raw.get('playersTeam'+s) or [] for s in 'AB'}
    roster_ids = {s: {str(p['personId']) for p in rosters[s]} for s in 'AB'}
    box_ids = {s: {str(p['Id']).removeprefix('P_') for p in d.get('Children') or []}
               for s, (_, d) in mapping.items()}
    if set(box_ids) != set('AB') or not all(box_ids.values()) or roster_ids['A'] & roster_ids['B']:
        return None
    candidates = [dict(zip('AB', order)) for order in ('AB', 'BA')
                  if all(box_ids[s] == roster_ids[t] for s, t in zip('AB', order))]
    return candidates[0] if len(candidates) == 1 else None


def resolve_game_teams(raw):
    """Resolve header sides, roster slots and event IDs for this game only.

    An ID alias requires one exact header anchor, exact disjoint roster sets,
    matching official scores, and corroborating PBP actors with no conflict.
    Raw event oId is preserved in the exported organisation_id column;
    team_side is the canonical header side. No global aliases are inferred.
    """
    game = raw['game']
    details = raw.get('gameDetails') or {}
    header = {s: (game.get('team'+s) or {}) for s in 'AB'}
    event_sides = {h['organisationId']: s for s, h in header.items()
                   if h.get('organisationId') is not None}
    alias = False
    try:
        mapping = resolve_team_details(game, details)
    except ValueError as exc:
        if not str(exc).startswith('Unmatched box-score organisation ID:'):
            raise
        if len(event_sides) != 2 or not all(details.get('team'+s) for s in 'AB'):
            raise
        by_id = {}
        for source in 'AB':
            detail = details['team'+source]
            match = re.fullmatch(r'T_(\d+)', str(detail.get('Id')))
            if not match:
                raise ValueError('Unmatched box-score organisation ID; alias proof: invalid detail identity') from exc
            identity = int(match[1])
            if identity in by_id:
                raise ValueError('Unmatched box-score organisation ID; alias proof: duplicate detail identity') from exc
            by_id[identity] = (source, detail)
        anchors = set(by_id) & set(event_sides)
        if len(anchors) != 1:
            raise ValueError('Unmatched box-score organisation ID; alias proof: requires one exact header anchor') from exc
        anchor = next(iter(anchors))
        other_id = next(iter(set(by_id)-anchors))
        known = event_sides[anchor]
        other = 'B' if known == 'A' else 'A'
        mapping = {known: by_id[anchor], other: by_id[other_id]}
        roster_order = _roster_assignment(raw, mapping)
        if roster_order is None:
            raise ValueError('Unmatched box-score organisation ID; alias proof: roster sets do not match uniquely') from exc
        if any(game.get('team'+s+'Score') is None or mapping[s][1].get('Score') != game.get('team'+s+'Score') for s in 'AB'):
            raise ValueError('Unmatched box-score organisation ID; alias proof: official scores disagree') from exc
        event_sides[other_id] = other
        # Team IDs are distinct from organisation IDs. Admit them only if
        # they do not conflict with any identity already established.
        for s, h in header.items():
            tid = h.get('teamId')
            if tid is not None:
                if tid in event_sides and event_sides[tid] != s:
                    raise ValueError('Unmatched box-score organisation ID; alias proof: conflicting team ID') from exc
                event_sides[tid] = s
        actors = {str(p['personId']): s for s in 'AB'
                  for p in raw['playersTeam'+roster_order[s]]}
        corroborated = set()
        for group in ((raw.get('playByPlay') or {}).get('items') or {}).values():
            for event in group.get('items') or []:
                org, pid = event.get('oId'), str(event.get('pId'))
                actual = event_sides.get(org)
                expected = actors.get(pid)
                if org is not None and actual is None:
                    raise ValueError('Unmatched box-score organisation ID; alias proof: unknown PBP team ID') from exc
                if actual is not None and expected is not None and actual != expected:
                    raise ValueError('Unmatched box-score organisation ID; alias proof: conflicting PBP actor') from exc
                if org == other_id and expected == other:
                    corroborated.add(pid)
        if len(corroborated) < 2:
            raise ValueError('Unmatched box-score organisation ID; alias proof: insufficient PBP corroboration') from exc
        alias = True
    roster_order = _roster_assignment(raw, mapping) or dict(zip('AB', 'AB'))
    if not alias and len(event_sides) == 2:
        # Legacy PBP may put the game's teamId in oId, especially for
        # team rebounds, turnovers and timeouts. Only admit unambiguous
        # identities from this game's header; never overwrite an org ID.
        ids = {s: header[s].get('teamId') for s in 'AB'}
        if all(v is not None for v in ids.values()) and len(set(ids.values())) == 2:
            actors = {str(p['Id']).removeprefix('P_'): s
                      for s, (_, detail) in mapping.items()
                      for p in detail.get('Children') or []}
            events = [e for group in ((raw.get('playByPlay') or {}).get('items') or {}).values()
                      for e in group.get('items') or []]
            for side, tid in ids.items():
                if tid in event_sides:
                    continue
                if any(e.get('oId') == tid and e.get('pId') is not None
                       and actors.get(str(e['pId'])) != side for e in events):
                    continue
                event_sides[tid] = side
    return mapping, roster_order, event_sides, alias


def parse_game(raw):
    game = raw['game']
    details = raw.get('gameDetails') or {}
    base = {'game_id': game['gameId'], 'competition_id': game['competition']['competitionId']}
    system = {'statistic_system': game.get('statisticSystem')}
    players, teams, pbp, periods = [], [], [], []
    details_by_side, roster_order, org_to_side, _ = resolve_game_teams(raw)
    for side in ('A','B'):
        team = game.get('team'+side) or {}
        org = team.get('organisationId')
        if org is not None:
            org_to_side[org] = side
        team_base = {**base, 'team_side': side, 'organisation_id': org}
        detail = details_by_side.get(side, (side, {}))[1]
        roster = {str(p['personId']): p for p in (raw.get('playersTeam'+roster_order[side]) or [])}
        for child in detail.get('Children') or []:
            pid = int(str(child['Id']).removeprefix('P_'))
            p = roster.get(str(pid), {})
            s = child.get('Stats') or {}
            players.append({**team_base, 'player_id': pid, 'first_name': p.get('firstName'),
                'last_name': p.get('lastName'), 'jersey': p.get('uniformNumber'), 'position': p.get('position'),
                'is_captain': p.get('isCaptain'), 'is_starter': s.get('Starter'), 'has_played': s.get('HasPlayed'),
                'minutes': s.get('TP'), 'seconds_played': seconds(s.get('TP')),
                **mapped(s, COMMON_STATS), 'plus_minus': s.get('PM'), 'cb': s.get('CB')})
        if detail.get('Stats'):
            s = detail['Stats']
            teams.append({**team_base, **system, 'score': detail.get('Score'),
                **mapped(s, COMMON_STATS), **mapped(s, TEAM_STATS), **mapped(details.get('Stats') or {}, GAME_STATS)})
        # The c array has official per-period and first-five-minute scores.
        for entry in details.get('c') or []:
            if str(entry.get('Id')) != str(detail.get('Id')) or not detail.get('Id'):
                continue
            for p in entry.get('Periods') or []:
                periods.append({**team_base, 'period': p['Id'], 'period_number': period_number(p['Id']),
                    'points': p.get('Score'), 'points_first_five_min': p.get('HalfTimeScore')})
    ordered, order_audit = inspect_event_order(raw)
    for period, group in ordered.items():
        for source_index, e in group:
            code = e.get('ac')
            shot_type = {'P2': '2PT', 'P3': '3PT', 'FT': 'FT'}.get(code)
            x, y = e.get('x'), e.get('y')
            pbp.append({**base, **system, 'period': period, 'period_number': period_number(period),
                'source_period_index': source_index, 'event_order_method': order_audit['order_status'],
                'action_id': str(e['Id']) if e.get('Id') is not None else None,
                'order': e.get('order'), 'clock': e.get('Time'), 'clock_seconds': seconds(e.get('Time')),
                'wall_time_ms': e.get('GT'), 'score_a': e.get('SA'), 'score_b': e.get('SB'),
                'action_code': code, 'action_family': e.get('act'), 'description': e.get('txt'),
                'organisation_id': e.get('oId'), 'team_side': org_to_side.get(e.get('oId')),
                'player_id': e.get('pId'), 'player2_id': e.get('p2Id'), 'sub_direction': e.get('in'),
                'made': e.get('made'), 'points_attempted': e.get('pts'), 'shot_type': shot_type,
                'shot_x': x, 'shot_y': y,
                'has_location': (x is not None and y is not None and (x != 0 or y != 0)) if shot_type else None})
    tables = {
        'box_players': pd.DataFrame(players, columns=PLAYER_COLUMNS),
        'box_teams': pd.DataFrame(teams, columns=TEAM_COLUMNS),
        'pbp': pd.DataFrame(pbp, columns=PBP_COLUMNS).sort_values('period_number', kind='stable').reset_index(drop=True),
        'period_scores': pd.DataFrame(periods, columns=PERIOD_COLUMNS).sort_values(['team_side','period_number'], kind='stable').reset_index(drop=True),
    }
    # IDs with missing values remain integers, never decimal-valued IDs.
    for df in tables.values():
        for col in ('game_id','competition_id','organisation_id','player_id','player2_id','order','wall_time_ms','source_period_index'):
            if col in df:
                df[col] = df[col].astype('Int64')
    # Preserve source order unless the conservative legacy recovery rule applies.
    # source_period_index traces every output event to its original array slot.
    events = tables['pbp']
    events['action_id'] = events['action_id'].astype('string')
    events['event_index'] = pd.Series(range(1, len(events) + 1), dtype='Int64')
    events = normalize_shot_results(events, tables['box_players'], tables['box_teams'], tables['period_scores'])
    tables['pbp'] = events
    # Derived score: never overwrite the score snapshots from the source.
    score = {'A': 0, 'B': 0}
    valid = True
    running = []
    for event in events.itertuples(index=False):
        if event.action_code in ('P2', 'P3', 'FT'):
            if pd.isna(event.made_effective):
                valid = False
            elif event.made_effective == True:
                if event.team_side not in ('A', 'B'):
                    valid = False
                else:
                    score[event.team_side] += {'P2': 2, 'P3': 3, 'FT': 1}[event.action_code]
            elif event.made_effective != False:
                valid = False
        running.append((score['A'], score['B']) if valid else (None, None))
    for i, side in enumerate(('a', 'b')):
        events['running_score_' + side] = pd.array([r[i] for r in running], dtype='Int64')
    return tables


def process_game(competition_id, game_id):
    from config import RAW_DIR, PROCESSED_DIR
    source = raw_path(RAW_DIR / str(competition_id) / str(game_id))
    raw = read_raw(source)
    if (str(raw['game']['gameId']) != str(game_id) or
            str(raw['game']['competition']['competitionId']) != str(competition_id)):
        raise ValueError('Saved JSON IDs do not match requested game')
    tables = parse_game(raw)
    folder = PROCESSED_DIR / str(competition_id) / str(game_id)
    folder.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        path = folder / f'{name}.csv'
        temp = path.with_suffix('.tmp')
        df.to_csv(temp, index=False, encoding='utf-8-sig')
        temp.replace(path)
        print(f'[{"EMPTY" if df.empty else "OK"}] {name}: {df.shape}')
    path = folder / 'game_metadata.json'
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(raw['game'], ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)
    return tables
