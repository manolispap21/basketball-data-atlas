"""Offline pilot: reparse selected raw games, validate temporary CSVs, report gates.
Never writes to the input dataset or collection database. Gates are diagnostics,
not final eligibility for metrics or reconstruction.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile
import time
import pandas as pd
from collectors.raw_storage import read_raw, raw_path, validate_identity
from processing.parsers import parse_game
from processing.validation import validate_game
from processing.event_order import inspect_event_order

KEY = ['competition_id', 'game_id']
COLLECTED = {'COLLECTED', 'COLLECTED_REVIEW'}


def load_plan(root, audits):
    report = pd.read_csv(root / 'metadata/catalog_audit/cloud_full/collection_report.csv')
    report = report[report.collection_status.isin(COLLECTED)].copy()
    if report.duplicated(KEY).any() or report[KEY].isna().any().any():
        raise ValueError('Duplicate or missing report keys')
    keys = set(map(tuple, report[KEY].to_numpy()))
    for name, fields in [
        ('event_order_audit.csv', ['order_status', 'out_of_range_clocks']),
        ('team_mapping_audit_v2.csv', ['mapping_status', 'roster_status']),
        ('reference_quality_audit.csv', ['time_delta_a', 'time_delta_b', 'pm_zero_nonzero_margin_a', 'pm_zero_nonzero_margin_b'])
    ]:
        audit = pd.read_csv(audits / name)
        if audit.duplicated(KEY).any() or set(map(tuple, audit[KEY].to_numpy())) != keys:
            raise ValueError(f'Game keys disagree: {name}')
        report = report.merge(audit[KEY + fields], on=KEY, validate='one_to_one')
    return report.sort_values(['year'] + KEY).reset_index(drop=True)


def select_pilot(plan):
    selected = []
    used = set()
    def take(name, mask, n):
        indices = [i for i in plan.index[mask] if i not in used]
        if len(indices) > n:
            indices = [indices[round(j*(len(indices)-1)/max(1,n-1))] for j in range(n)]
        for i in indices:
            used.add(i)
            selected.append((name, plan.loc[i]))
    delta = plan[['time_delta_a','time_delta_b']].abs().max(axis=1)
    take('OUT_OF_RANGE_CLOCK', plan.out_of_range_clocks.gt(0), 3)
    take('ORDER_REVIEW', plan.order_status.eq('SOURCE_REVIEW'), 12)
    take('INFERRED_ORDER', plan.order_status.eq('INFERRED_NUMERIC_ID'), 20)
    take('ALIAS', plan.mapping_status.str.startswith('ALIAS', na=False), 15)
    take('SWAPPED', plan.mapping_status.eq('SWAPPED'), 10)
    take('UNVERIFIED_ROSTER', plan.roster_status.eq('UNVERIFIED'), 5)
    take('SMALL_TIME_DEFICIT', delta.between(6,9), 15)
    take('LARGE_TIME_DELTA', delta.gt(9), 5)
    take('BASELINE_COLLECTED', plan.collection_status.eq('COLLECTED'), 15)
    take('OTHER', pd.Series(True,index=plan.index), 100-len(selected)) if len(selected)<100 else None
    return selected


def gate(checks, names):
    """Require every named check for both teams. Unknown is not a pass."""
    found = [c for c in checks if c['check'] in names]
    if any(c['status'] in {'FAIL','ERROR'} for c in found):
        return 'FAIL'
    for name in names:
        rows = [c for c in found if c['check']==name]
        if len(rows)!=2 or {c['team_side'] for c in rows}!={'A','B'} or any(c['status']!='PASS' for c in rows):
            return 'UNVERIFIED'
    return 'PASS'


def run_one(root, row, group, temp):
    cid,gid = int(row.competition_id),int(row.game_id)
    result = dict(competition_id=cid,game_id=gid,year=int(row.year),sample_group=group,
                  old_status=row.collection_status,old_fail=int(row.validation_fail),
                  prior_order_status=row.order_status,mapping_status=row.mapping_status)
    start=time.perf_counter()
    try:
        raw=read_raw(raw_path(root/'raw'/str(cid)/str(gid)))
        validate_identity(raw,cid,gid)
        _, order=inspect_event_order(raw)
        if order['order_status'] != row.order_status:
            raise ValueError('Current event order audit differs from supplied audit')
        tables=parse_game(raw)
        result.update({name+'_rows':len(df) for name,df in tables.items()})
        if len(tables['pbp']) != order['events']:
            raise ValueError('Parsed PBP row count differs from raw event count')
        folder=temp/str(cid)/str(gid)
        folder.mkdir(parents=True,exist_ok=False)
        for name,df in tables.items():
            df.to_csv(folder/f'{name}.csv', index=False, encoding='utf-8-sig')
        (folder/'game_metadata.json').write_text(json.dumps(raw['game'],ensure_ascii=False),encoding='utf-8')
        checks=validate_game(folder)
        counts=Counter(c['status'] for c in checks)
        result.update({'new_'+s.lower():counts[s] for s in ['PASS','WARN','FAIL','MISSING','SKIP','ERROR']})
        result['fail_delta']=result['new_fail']-result['old_fail']
        result['team_score_gate']=gate(checks,['team_box_row','team_box_score'])
        result['player_points_gate']=gate(checks,['player_points'])
        result['pbp_score_gate']=gate(checks,['pbp_final_score'])
        shot_fields=['fg2_made','fg2_attempted','fg3_made','fg3_attempted','ft_made','ft_attempted']
        result['player_shot_gate']=gate(checks,['player_sum_'+s for s in shot_fields])
        result['pbp_shot_gate']=gate(checks,['pbp_'+s for s in shot_fields])
        q=tables['period_scores']
        nums=pd.to_numeric(q['period_number'],errors='coerce')
        result['pbp_period_gate']='UNVERIFIED'
        if len(nums) and nums.notna().all() and nums.mod(1).eq(0).all() and nums.max()>=4:
            expected=list(range(1,int(nums.max())+1))
            if all(sorted(nums[q.team_side.eq(s)].tolist())==expected for s in ['A','B']):
                result['pbp_period_gate']=gate(checks,['period_points']+[f'pbp_period_points_{n}' for n in expected])
        result['order_gate']='REVIEW' if order['order_status']=='SOURCE_REVIEW' else 'INFERRED' if order['order_status']=='INFERRED_NUMERIC_ID' else 'SOURCE'
        result['new_status']='COLLECTED_REVIEW' if (any(counts[s] for s in ['FAIL','MISSING','ERROR']) or result['pbp_score_gate']!='PASS' or any(df.empty for df in tables.values())) else 'COLLECTED'
        result['issues']=json.dumps([c for c in checks if c['status'] in {'FAIL','MISSING','ERROR','WARN'}],ensure_ascii=False,default=str)
        result['run_status']='OK'
    except Exception as exc:
        result['run_status']='ERROR'
        result['error']=f'{type(exc).__name__}: {exc}'
    result['elapsed_seconds']=round(time.perf_counter()-start,3)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--audits',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    if args.output.exists():
        p.error('Output already exists; choose a fresh report filename')
    if args.output.resolve().is_relative_to(args.root.resolve()):
        p.error('Output must be outside input data root')
    plan=load_plan(args.root,args.audits)
    sample=select_pilot(plan)
    print('Plan:',len(plan),'| Pilot:',len(sample),flush=True)
    if not sample:
        raise ValueError('No games selected')
    results=[]
    with tempfile.TemporaryDirectory(prefix='fiba_quality_pilot_') as d:
        for i,(group,row) in enumerate(sample,1):
            result=run_one(args.root,row,group,Path(d))
            results.append(result)
            print(f'[{i}/{len(sample)}] {result["competition_id"]}/{result["game_id"]} {group}: {result["run_status"]} FAIL {result["old_fail"]}->{result.get("new_fail","?")} {result.get("error", "")}',flush=True)
    df=pd.DataFrame(results)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.output.with_suffix('.tmp')
    df.to_csv(tmp,index=False,encoding='utf-8-sig')
    tmp.replace(args.output)
    print('\n--- PILOT SUMMARY ---')
    print(df.run_status.value_counts().to_string())
    ok=df[df.run_status.eq('OK')]
    if not ok.empty:
        print(pd.crosstab(ok.old_status,ok.new_status).to_string())
        print('FAIL before/after:',ok.old_fail.sum(),ok.new_fail.sum())
        print('Elapsed seconds:',round(df.elapsed_seconds.sum(),2))
        for col in ['team_score_gate','player_points_gate','pbp_score_gate','player_shot_gate','pbp_shot_gate','pbp_period_gate','order_gate']:
            print(col,ok[col].value_counts().to_dict())
    print('Report:',args.output)
    if len(ok)!=len(df):
        raise SystemExit(1)

if __name__=='__main__':
    main()
