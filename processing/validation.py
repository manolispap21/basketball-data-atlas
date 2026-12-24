"""Offline first-pass statistical checks for processed FIBA games."""
import argparse
import json
import traceback
from pathlib import Path
import pandas as pd

TABLES = ('box_players', 'box_teams', 'pbp', 'period_scores')
SHOT_FIELDS = {'P2': ('fg2_made', 'fg2_attempted'),
               'P3': ('fg3_made', 'fg3_attempted'),
               'FT': ('ft_made', 'ft_attempted')}


def validate_game(folder: Path) -> list[dict]:
    folder = Path(folder)
    results = []
    def record(check, status, expected=None, actual=None, side='', reason=None):
        row = dict(competition_id=folder.parent.name, game_id=folder.name,
                   team_side=side, check=check, status=status,
                   expected=expected, actual=actual)
        if reason is not None:
            row['reason'] = reason
        results.append(row)
    def compare(check, expected, actual, side='', tolerance=0):
        # Missing numeric values are not zero. Nonempty malformed values
        # are reported explicitly instead of crashing the entire game.
        def missing(value):
            return pd.isna(value) or (isinstance(value, str) and not value.strip())
        if missing(expected) or missing(actual):
            record(check, 'SKIP', expected, actual, side)
            return
        x = pd.to_numeric(expected, errors='coerce')
        y = pd.to_numeric(actual, errors='coerce')
        if pd.isna(x) or pd.isna(y):
            record(check, 'FAIL', expected, actual, side)
            record('invalid_numeric_' + check, 'WARN', 'numeric values',
                   f'expected={expected!r}; actual={actual!r}', side)
            return
        record(check, 'PASS' if abs(x-y) <= tolerance else 'FAIL',
               expected, actual, side)
    def number(row, field):
        return pd.to_numeric(row.get(field), errors='coerce')
    def total(df, field):
        if df.empty or field not in df:
            return None
        vals = pd.to_numeric(df[field], errors='coerce')
        return vals.sum() if vals.notna().all() else None
    tables = {}
    for name in TABLES:
        try:
            tables[name] = pd.read_csv(folder / f'{name}.csv', dtype={'action_id': 'string'} if name == 'pbp' else None)
            record(name+'_available', 'PASS' if not tables[name].empty else 'MISSING', '>0 rows', len(tables[name]))
        except (OSError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
            tables[name] = pd.DataFrame()
            record(name+'_available', 'MISSING', '>0 rows', str(exc))
    players, teams, pbp, periods = (tables[x] for x in TABLES)
    try:
        game = json.loads((folder / 'game_metadata.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        game = {}
        record('game_metadata_available', 'MISSING')
    # Use the auditable normalized result when available, preserving source made.
    if 'made_effective' in pbp:
        if 'shot_correction_reason' in pbp:
            n = int(pbp['shot_correction_reason'].notna().sum())
            if n:
                record('verified_shot_corrections', 'WARN', 0, n)
        pbp = pbp.copy()
        pbp['made'] = pbp['made_effective']
    def team_rows(df, side):
        return df[df['team_side'].eq(side)] if 'team_side' in df else df.iloc[:0]
    scores = {s: pd.to_numeric(game.get('team'+s+'Score'), errors='coerce') for s in ('A','B')}
    # Period numbers are used for duration only when the complete sequence is present.
    duration = None
    if not periods.empty and 'period_number' in periods:
        nums = pd.to_numeric(periods['period_number'], errors='coerce')
        if nums.notna().all() and len(nums) and nums.max() >= 4:
            n = int(nums.max())
            if all(sorted(pd.to_numeric(team_rows(periods,s)['period_number'], errors='coerce').tolist()) == list(range(1,n+1)) for s in ('A','B')):
                duration = 2400 + 300*(n-4)
    # Keep raw reference values unchanged. Require both teams to have complete,
    # unique player identities and integer references before any downgrade.
    def complete_reference(side, field):
        p = team_rows(players, side)
        if p.empty or not {'player_id', field} <= set(p.columns):
            return None
        if p.player_id.isna().any() or p.player_id.duplicated().any():
            return None
        v = pd.to_numeric(p[field], errors='coerce')
        if v.isna().any() or not (v % 1 == 0).all():
            return None
        return v

    distinct_rosters = ('player_id' in players and
                        players.player_id.notna().all() and
                        not players.player_id.duplicated().any())
    time_refs = {s: complete_reference(s, 'seconds_played') for s in ('A','B')}
    pm_refs = {s: complete_reference(s, 'plus_minus') for s in ('A','B')}
    # Empirical FLS pattern: small, one-sided deficits on both sides, bounded
    # by the number of positive reported times. This is a compatibility flag,
    # not proof of truncation. Never forgive a positive excess or >9 seconds.
    truncation_compatible = False
    if distinct_rosters and duration is not None and game.get('statisticSystem') == 'FLS':
        if all(v is not None and v.between(0, duration).all() for v in time_refs.values()):
            deficits = {s: 5*duration - int(v.sum()) for s,v in time_refs.items()}
            truncation_compatible = (
                6 <= max(deficits.values()) <= 9 and
                all(0 <= deficits[s] < int(time_refs[s].gt(0).sum()) for s in deficits)
            )
    # Entire zero-filled PM reference in a non-tied game contradicts the
    # conservation identity. Do not reinterpret individual zero values.
    zero_pm_unusable = (
        distinct_rosters and all(pd.notna(v) and v % 1 == 0 for v in scores.values())
        and scores['A'] != scores['B']
        and all(v is not None and v.eq(0).all() for v in pm_refs.values())
    )
    for side in ('A','B'):
        p, t, e, q = (team_rows(df,side) for df in (players, teams, pbp, periods))
        score = scores[side]
        if len(t) != 1:
            record('team_box_row', 'MISSING' if t.empty else 'FAIL', 1, len(t), side)
        else:
            record('team_box_row','PASS',1,1,side)
        tr = t.iloc[0] if len(t)==1 else {}
        compare('team_box_score', score, number(tr,'score'), side)
        compare('player_points', score, total(p,'points'), side)
        compare('period_points', score, total(q,'points'), side)
        if duration is not None:
            actual = total(p,'seconds_played')
            if truncation_compatible and 6 <= duration*5 - actual <= 9:
                record('player_seconds', 'WARN', duration*5, actual, side,
                       reason='FLS_SMALL_DEFICIT_COMPATIBLE_WITH_TRUNCATION')
            else:
                compare('player_seconds', duration*5, actual, side, tolerance=5)
        else:
            record('player_seconds','SKIP',side=side)
        other = 'B' if side=='A' else 'A'
        if zero_pm_unusable:
            record('player_plus_minus', 'WARN', 5*(score-scores[other]),
                   total(p,'plus_minus'), side,
                   reason='ALL_ZERO_PM_NONZERO_MARGIN_REFERENCE_UNUSABLE')
        else:
            compare('player_plus_minus', 5*(score-scores[other]), total(p,'plus_minus'), side)
        if not p.empty:
            starter = p['is_starter'].astype('string').str.lower() if 'is_starter' in p else pd.Series(dtype='string')
            compare('starter_count',5,int(starter.isin(['true','1']).sum()) if len(starter) and starter.notna().all() else None,side)
        for code,(made_col,attempt_col) in SHOT_FIELDS.items():
            for col in (made_col,attempt_col):
                compare('player_sum_'+col, number(tr,col), total(p,col),side)
            if pbp.empty or e.empty or not {'action_code','made'}.issubset(e.columns):
                record('pbp_'+code,'SKIP',side=side)
                continue
            shots=e[e['action_code'].eq(code)]
            made=shots['made'].astype('string').str.lower()
            valid=made.isin(['true','false','1','0']).all()
            compare('pbp_'+attempt_col,number(tr,attempt_col),len(shots),side)
            compare('pbp_'+made_col,number(tr,made_col),int(made.isin(['true','1']).sum()) if valid else None,side)
        # Score independently from made shots, not potentially stale snapshots.
        if not pbp.empty and {'action_code','made','team_side','period_number'}.issubset(pbp.columns):
            shots = pbp[pbp['action_code'].isin(SHOT_FIELDS)].copy()
            made = shots['made'].astype('string').str.lower()
            known = made.isin(['true','false','1','0'])
            valid = known.all() and shots['team_side'].isin(['A','B']).all()
            if valid:
                scored = shots[made.isin(['true','1']) & shots['team_side'].eq(side)]
                values = {'P2': 2, 'P3': 3, 'FT': 1}
                actual = sum(values[c] for c in scored['action_code'])
                compare('pbp_final_score',score,actual,side)
                if not q.empty and 'period_number' in q:
                    for _, row in q.iterrows():
                        n = row['period_number']
                        pts = sum(values[c] for c in scored.loc[scored['period_number'].eq(n), 'action_code'])
                        compare(f'pbp_period_points_{n}', row['points'], pts, side)
            else:
                record('pbp_final_score','FAIL',score,'Unresolved shot result/team',side)
        else:
            record('pbp_final_score','SKIP',side=side)
    if not pbp.empty and 'action_id' in pbp:
        ids=pbp['action_id']
        # Shared IDs are legal for paired OUT/IN rows in OVR 2022.
        # Never drop rows merely because their source ID is shared.
        duplicate_count=0
        pairs=0
        required={'period_number','action_code','sub_direction','player_id','team_side','clock_seconds','order'}
        if required.issubset(pbp.columns):
            for _, group in pbp[ids.notna()].groupby(['period_number','action_id'],dropna=False):
                if len(group) < 2:
                    continue
                legal=(len(group)==2 and group['action_code'].eq('SUBST').all()
                       and set(group['sub_direction'])=={'IN','OUT'}
                       and group['player_id'].notna().all() and group['player_id'].nunique()==2
                       and group['team_side'].isin(['A','B']).all() and group['team_side'].nunique()==1
                       and group['clock_seconds'].notna().all() and group['clock_seconds'].nunique()==1
                       and group['order'].nunique(dropna=False)==1)
                if legal:
                    pairs+=1
                else:
                    duplicate_count+=len(group)-1
            record('shared_substitution_ids','PASS',None,pairs)
        else:
            duplicate_count=int(ids.dropna().duplicated().sum())
        record('duplicate_action_ids','WARN' if duplicate_count else 'PASS',0,duplicate_count)
        if 'event_index' in pbp:
            actual=pd.to_numeric(pbp['event_index'],errors='coerce').tolist()
            record('event_index_sequence','PASS' if actual==list(range(1,len(pbp)+1)) else 'FAIL',len(pbp),len(set(actual)))
        if {'period_number','clock_seconds'}.issubset(pbp.columns):
            reversals=0
            for _, group in pbp.groupby('period_number',sort=False):
                clock=pd.to_numeric(group['clock_seconds'],errors='coerce')
                reversals+=int(clock.diff().gt(0).sum())
            record('clock_reversals','WARN' if reversals else 'PASS',0,reversals)
        record('missing_action_ids','WARN' if ids.isna().any() else 'PASS',0,int(ids.isna().sum()))
    if not players.empty and {'has_played','seconds_played'}.issubset(players.columns):
        inconsistent=players['has_played'].astype('string').str.lower().isin(['false','0']) & pd.to_numeric(players['seconds_played'],errors='coerce').gt(0)
        record('has_played_vs_minutes','WARN' if inconsistent.any() else 'PASS',0,int(inconsistent.sum()))
    return results


def main():
    from config import PROCESSED_DIR, METADATA_DIR
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition',type=int)
    args=parser.parse_args()
    root=Path(PROCESSED_DIR)
    folders=sorted(p.parent for p in root.glob(f'{args.competition if args.competition is not None else "*"}/*/game_metadata.json'))
    if not folders:
        print('No processed games found.'); return
    records=[]
    for folder in folders:
        try:
            records.extend(validate_game(folder))
        except Exception as exc:
            records.append(dict(competition_id=folder.parent.name,game_id=folder.name,team_side='',check='validator_exception',status='ERROR',expected=None,actual=traceback.format_exc()))
    report=pd.DataFrame(records)
    path=Path(METADATA_DIR)/('validation_report'+(f'_{args.competition}' if args.competition else '')+'.csv')
    path.parent.mkdir(parents=True,exist_ok=True)
    report.to_csv(path,index=False,encoding='utf-8-sig')
    print(f'Games: {len(folders)}')
    print(report['status'].value_counts().to_string())
    print('\nGames by worst observed status:')
    severity={'PASS':0,'SKIP':1,'MISSING':2,'WARN':3,'FAIL':4,'ERROR':5}
    worst=report.assign(rank=report.status.map(severity)).groupby(['competition_id','game_id'])['rank'].max()
    print(worst.map({v:k for k,v in severity.items()}).value_counts().to_string())
    print('\nNon-PASS checks by category:')
    issues=report[report.status.isin(['FAIL','WARN','MISSING','ERROR'])]
    if not issues.empty:
        print(issues.groupby(['status','check']).size().to_string())
    columns=['competition_id','game_id','team_side','check','status','expected','actual']
    critical=report[report.status.isin(['FAIL','ERROR','MISSING'])].copy()
    if not critical.empty:
        critical['_severity']=critical.status.map(severity)
        critical=critical.sort_values(['_severity','competition_id','game_id','check'],ascending=[False,True,True,True])
        print('\nAll FAIL / ERROR / MISSING checks:')
        print(critical[columns].to_string(index=False))
    warnings=report[report.status.eq('WARN')]
    if not warnings.empty:
        print('\nFirst 30 warnings:')
        print(warnings[columns].head(30).to_string(index=False))
    print(f'\nReport: {path}')


if __name__=='__main__':
    main()
