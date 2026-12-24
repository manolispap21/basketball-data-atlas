"""Collect offline diagnostics for failed FIBA validation checks.

Run from the project root: python -m scripts.audits.diagnose_validation
No downloads; no changes to raw or processed data.
"""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path


def clock_seconds(value):
    try:
        m, s = str(value).split(':')
        return int(m) * 60 + int(s)
    except (TypeError, ValueError):
        return None


def period_key(label):
    label = str(label).upper()
    for prefix, offset in [('OT', 4), ('Q', 0), ('O', 4)]:
        if label.startswith(prefix) and label[len(prefix):].isdigit():
            return int(label[len(prefix):]) + offset
    raise ValueError(f'Unknown period: {label}')


def events_of(raw):
    groups = (raw.get('playByPlay') or {}).get('items') or {}
    result = []
    for period, group in sorted(groups.items(), key=lambda pair: period_key(pair[0])):
        for event in group.get('items') or []:
            result.append({'event_index': len(result)+1, 'period': period, **event})
    return result


def diagnose(raw, checks):
    game = raw['game']
    details = raw.get('gameDetails') or {}
    events = events_of(raw)
    out = {'game_id': game['gameId'], 'statistic_system': game.get('statisticSystem'),
           'score': [game.get('teamAScore'), game.get('teamBScore')], 'checks': checks}
    names = {r['check'] for r in checks}
    if names & {'player_seconds', 'player_plus_minus', 'team_box_row'}:
        out['box_diagnostics'] = {}
        for side in ('A','B'):
            detail = details.get('team'+side) or {}
            out['box_diagnostics'][side] = {
                'team_stats_present': bool(detail.get('Stats')),
                'players': [{'id': p.get('Id'), **{k: (p.get('Stats') or {}).get(k)
                            for k in ('TP','PM','HasPlayed','Starter','PTS')}}
                            for p in detail.get('Children') or []]}
    if 'clock_reversals' in names:
        windows = []
        for i in range(1,len(events)):
            prev, curr = events[i-1:i+1]
            a,b = clock_seconds(prev.get('Time')),clock_seconds(curr.get('Time'))
            if prev['period'] == curr['period'] and a is not None and b is not None and b>a:
                windows.append({'reversal_seconds': b-a,
                                'events': events[max(0,i-4):i+5]})
        out['clock_reversal_windows'] = windows
    if any(r['status']=='FAIL' and r['check'].startswith('pbp_') for r in checks):
        # Full source PBP retained here, including unknown action codes and shared IDs.
        out['pbp_events'] = events
        out['source_periods'] = {p: {k: g.get(k) for k in ('scoreA','scoreB')}
                                 for p,g in ((raw.get('playByPlay') or {}).get('items') or {}).items()}
        out['official_box'] = {}
        fields = ('PTS','FG2M','FG2A','FG3M','FG3A','FTM','FTA')
        for side in ('A','B'):
            d = details.get('team'+side) or {}
            out['official_box'][side] = {
                'organisation_id': (game.get('team'+side) or {}).get('organisationId'),
                'team_stats': {k: (d.get('Stats') or {}).get(k) for k in fields},
                'players': [{'id': p.get('Id'), **{k: (p.get('Stats') or {}).get(k) for k in fields}}
                            for p in d.get('Children') or []]}
        out['period_box'] = [{'id': d.get('Id'), 'periods': d.get('Periods')}
                             for d in details.get('c') or []]
        ids = Counter((e['period'], str(e['Id'])) for e in events if e.get('Id') is not None)
        out['shared_ids'] = [{'period': p, 'id': k, 'count': n}
                             for (p,k),n in ids.items() if n>1]
        payloads = Counter(json.dumps({k:v for k,v in e.items() if k!='event_index'}, sort_keys=True)
                           for e in events)
        out['exact_duplicate_payloads'] = [{'count': n,'event': json.loads(k)}
                                           for k,n in payloads.items() if n>1]
    return out


def main():
    from config import RAW_DIR, METADATA_DIR
    from collectors.raw_storage import raw_path, read_raw
    path = Path(METADATA_DIR) / 'validation_report.csv'
    with path.open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    grouped = defaultdict(list)
    for row in rows:
        if row['status'] in {'FAIL','ERROR','MISSING','SKIP'} or row['check']=='clock_reversals' and row['status']=='WARN':
            grouped[(row['competition_id'],row['game_id'])].append(row)
    output = {'non_pass_counts': dict(Counter(r['status'] for r in rows if r['status']!='PASS')),
              'games': []}
    for (comp, game), checks in sorted(grouped.items()):
        try:
            raw = read_raw(raw_path(Path(RAW_DIR)/comp/game))
            report = diagnose(raw, checks)
        except Exception as exc:
            report = {'competition_id':comp, 'game_id':game, 'checks':checks,'diagnostic_error':str(exc)}
        report['competition_id'] = comp
        output['games'].append(report)
        print(f'{comp}/{game}: {len(checks)} checks; '
              f'{len(report.get("clock_reversal_windows", []))} clock reversal(s)'
              + (f'; ERROR {report["diagnostic_error"]}' if 'diagnostic_error' in report else ''))
    dest=Path(METADATA_DIR)/'validation_diagnostics.json'
    dest.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Diagnostics: {dest}')


if __name__ == '__main__':
    main()
