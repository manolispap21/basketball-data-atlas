"""Read-only census of raw box time, plus/minus and event clock quality."""
import argparse
import csv
import gzip
import json
import re
from collections import Counter
from pathlib import Path


def time_seconds(value):
    m = re.fullmatch(r'(\d+):([0-5]?\d)', str(value))
    return int(m[1])*60 + int(m[2]) if m else None


def integer(value):
    if isinstance(value, bool):
        return None
    try:
        return int(str(value))
    except (ValueError, TypeError):
        return None


def period_num(value):
    m = re.fullmatch(r'(Q|OT|O)(\d+)', str(value))
    return int(m[2]) + (4 if m[1] != 'Q' else 0) if m else None


def inspect(raw):
    game = raw['game']
    details = raw.get('gameDetails') or {}
    sides = [details.get('team'+s) or {} for s in 'AB']
    periods = [[period_num(p.get('Id')) for entry in details.get('c') or []
                if d.get('Id') and entry.get('Id') == d['Id']
                for p in entry.get('Periods') or []] for d in sides]
    duration = None
    if all(p and None not in p for p in periods):
        n = max(periods[0])
        if n >= 4 and all(sorted(p) == list(range(1,n+1)) for p in periods):
            duration = 2400 + 300*(n-4)
    result = {'duration_seconds': duration}
    for i, d in enumerate(sides):
        side = 'ab'[i]  # source box slot, not canonical game side
        stats = [p.get('Stats') or {} for p in d.get('Children') or []]
        times = [time_seconds(s.get('TP')) for s in stats]
        pms = [integer(s.get('PM')) for s in stats]
        total = sum(times) if times and None not in times else None
        pm = sum(pms) if pms and None not in pms else None
        own, opp = integer(d.get('Score')), integer(sides[1-i].get('Score'))
        expected_pm = 5*(own-opp) if own is not None and opp is not None else None
        suffix = '_'+side
        for k,v in dict(box_id=d.get('Id'), player_rows=len(stats),
                        time_missing=sum(t is None for t in times),
                        time_positive=sum(t is not None and t>0 for t in times),
                        time_total=total,
                        time_delta=total-5*duration if total is not None and duration is not None else None,
                        pm_missing=sum(p is None for p in pms), pm_total=pm,
                        pm_expected=expected_pm,
                        pm_all_zero=bool(pms and all(p == 0 for p in pms)),
                        pm_zero_nonzero_margin=bool(pms and all(p == 0 for p in pms) and expected_pm not in (0,None))).items():
            result[k+suffix]=v
    inc=dec=flat=invalid=out_of_range=events=empty=reverse_like=0
    for period, group in ((raw.get('playByPlay') or {}).get('items') or {}).items():
        ev = group.get('items') or []
        events += len(ev)
        empty += not bool(ev)
        clock = [time_seconds(e.get('Time')) for e in ev]
        invalid += sum(t is None for t in clock)
        pn=period_num(period)
        if pn is not None:
            out_of_range += sum(t is not None and t > (600 if pn<=4 else 300) for t in clock)
        # Only adjacent source events with valid times: don't bridge missing values.
        diffs=[b-a for a,b in zip(clock,clock[1:]) if a is not None and b is not None]
        up=sum(d>0 for d in diffs); down=sum(d<0 for d in diffs)
        inc+=up; dec+=down; flat+=sum(d==0 for d in diffs)
        reverse_like += up>down
    result.update(events=events, empty_period_groups=empty, invalid_clocks=invalid,
                  out_of_range_clocks=out_of_range, clock_increases=inc,
                  clock_decreases=dec, clock_equal=flat, periods_more_increases=reverse_like)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args=p.parse_args()
    with (args.root/'metadata/catalog_audit/cloud_full/collection_report.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=[r for r in csv.DictReader(f) if r['collection_status'] in ('COLLECTED','COLLECTED_REVIEW')]
    fields=list(inspect({'game':{}}))
    counts=Counter()
    with args.output.open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['competition_id','game_id','year','statistic_system','collection_status']+fields+['error'])
        w.writeheader()
        for i,r in enumerate(rows,1):
            row={k:r[k] for k in ['competition_id','game_id','year','statistic_system','collection_status']}
            try:
                with gzip.open(args.root/'raw'/r['competition_id']/r['game_id']/'raw.json.gz','rt',encoding='utf-8-sig') as source:
                    raw=json.load(source)
                if str(raw['game']['gameId'])!=r['game_id'] or str(raw['game']['competition']['competitionId'])!=r['competition_id']:
                    raise ValueError('Raw identity mismatch')
                row.update(inspect(raw))
                counts['READ_OK']+=1
                deltas=[row['time_delta_'+s] for s in 'ab']
                if None in deltas: counts['TIME_REFERENCE_MISSING']+=1
                elif max(map(abs,deltas))<=5: counts['TIME_WITHIN_5']+=1
                elif max(map(abs,deltas))<=9: counts['TIME_6_TO_9']+=1
                else: counts['TIME_OVER_9']+=1
                if any(row['pm_zero_nonzero_margin_'+s] for s in 'ab'): counts['PM_ZERO_NONZERO_MARGIN']+=1
                if row['clock_increases']: counts['CLOCK_INCREASE']+=1
                if row['periods_more_increases']: counts['PERIOD_MORE_INCREASES']+=1
                if row['invalid_clocks']: counts['INVALID_CLOCK']+=1
                if row['out_of_range_clocks']: counts['OUT_OF_RANGE_CLOCK']+=1
            except Exception as exc:
                row['error']=f'{type(exc).__name__}: {exc}'
                counts['ERROR']+=1
            w.writerow(row)
            if i%1000==0:
                f.flush(); print(f'[{i}/{len(rows)}]',dict(counts),flush=True)
    print('--- RAW REFERENCE AUDIT ---')
    print('Games:',len(rows))
    for k,v in sorted(counts.items()): print(f'{k}: {v}')
    print('Report:',args.output)

if __name__=='__main__':
    main()
