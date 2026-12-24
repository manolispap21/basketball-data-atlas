"""Probe actual game-page PBP, using the existing collector and parser.
Run in project root. Sampling is not evidence of exhaustive absence.
"""
import argparse
import pandas as pd


def make_plan(games, competitions):
    g = games.merge(competitions[['competition_id','family','scope','season','gender']],
                    on='competition_id', validate='many_to_one')
    if len(g) != len(games) or g['game_id'].duplicated().any():
        raise ValueError('Incomplete join or duplicate game IDs')
    g['year'] = pd.to_datetime(g['game_date_time_utc'], errors='raise').dt.year
    if g['year'].isna().any():
        raise ValueError('Missing game date')
    g['system_group'] = g['statistic_system'].fillna('MISSING')
    g['declared_pbp'] = g['game_play_by_play_status_code'].fillna('MISSING')
    g = g.sort_values(['game_date_time_utc','game_id'])
    old = g[(g.year < 2018) & (g.declared_pbp != 'VALID')]
    keys = ['competition_id','year','system_group','declared_pbp']
    samples = []
    for _, group in old.groupby(keys, sort=True):
        take = group.iloc[sorted({0, len(group)-1})].copy()
        take['probe_reason'] = 'HISTORICAL_FIRST_LAST'
        take['stratum_games'] = len(group)
        samples.append(take)
    recent = g[(g.year >= 2018) & (g.declared_pbp != 'VALID')].copy()
    recent['probe_reason'] = 'RECENT_NONVALID_ALL'
    recent['stratum_games'] = recent.groupby(keys)['game_id'].transform('size')
    early_valid = g[(g.year < 2018) & (g.declared_pbp == 'VALID')].copy()
    early_valid['probe_reason'] = 'EARLY_VALID_ALL'
    early_valid['stratum_games'] = early_valid.groupby(keys)['game_id'].transform('size')
    controls = g[(g.year >= 2018) & (g.declared_pbp == 'VALID')].groupby(
        ['family','system_group'], sort=True).head(1).copy()
    controls['probe_reason'] = 'VALID_CONTROL'
    controls['stratum_games'] = pd.NA
    plan = pd.concat([*samples,recent,early_valid,controls], ignore_index=True)
    return plan.sort_values(['year','competition_id','game_date_time_utc','game_id']).reset_index(drop=True)


def pilot_plan(plan):
    old = plan[plan.probe_reason == 'HISTORICAL_FIRST_LAST']
    # Spread 8 cases over historical dates, including both endpoints.
    positions = sorted({round(i*(len(old)-1)/7) for i in range(8)}) if len(old) else []
    conflicts = plan[plan.declared_pbp == 'CONFL'].head(2)
    controls = plan[plan.probe_reason == 'VALID_CONTROL'].head(2)
    return pd.concat([old.iloc[positions],conflicts,controls],ignore_index=True)


def inspect_payload(raw):
    """Count original events before parsing, so unsupported formats are not false absences."""
    pbp = raw.get('playByPlay')
    if pbp is None or (isinstance(pbp, dict) and 'items' not in pbp):
        return {'probe_status':'NO_PBP_FIELD','raw_events':None,'raw_gameplay_events':None}
    if not isinstance(pbp, dict):
        raise ValueError('Unexpected playByPlay structure')
    items = pbp['items']
    if items is None:
        return {'probe_status':'NO_PBP_FIELD','raw_events':None,'raw_gameplay_events':None}
    if not isinstance(items, dict):
        raise ValueError('Unexpected PBP items structure')
    events = []
    for period, group in items.items():
        if not isinstance(group, dict) or 'items' not in group:
            raise ValueError(f'Unexpected PBP period structure: {period}')
        period_events = group['items']
        if period_events is None:
            raise ValueError(f'Null event list: {period}')
        if not isinstance(period_events, list) or any(not isinstance(e, dict) for e in period_events):
            raise ValueError(f'Unexpected PBP event list: {period}')
        events.extend(period_events)
    gameplay = sum(e.get('ac') in {'P2','P3','FT','REB','TO','SUBST','FOUL','RFOUL','ASS','ST','BS'} for e in events)
    return {'probe_status': 'PBP_PRESENT' if gameplay else ('PBP_NON_GAMEPLAY' if events else 'PBP_EMPTY'),
            'raw_events':len(events),'raw_gameplay_events':gameplay}


def write_csv(df, path):
    import time

    tmp = path.with_suffix('.tmp')
    df.to_csv(tmp, index=False, encoding='utf-8-sig')

    for attempt in range(20):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


def main():
    from config import RAW_DIR, METADATA_DIR
    from collectors.games import download_game
    from collectors.raw_storage import raw_path, read_raw, validate_identity
    from processing.parsers import parse_game
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pilot',action='store_true')
    p.add_argument('--retry-errors',action='store_true',help='Retry failed fetches or unrecognized raw structures')
    args = p.parse_args()
    source = METADATA_DIR/'catalog_audit'/'full'
    out = METADATA_DIR/'catalog_audit'/'pbp_probe'
    out.mkdir(parents=True,exist_ok=True)
    plan = make_plan(pd.read_csv(source/'completed_game_index.csv'),pd.read_csv(source/'schedule_audit.csv'))
    write_csv(plan,out/'probe_plan.csv')
    chosen = pilot_plan(plan) if args.pilot else plan
    report = out/'probe_results.csv'
    previous = pd.read_csv(report) if report.exists() else pd.DataFrame()
    records = {int(r['game_id']):r for r in previous.to_dict('records')}
    for i, row in enumerate(chosen.to_dict('records'),1):
        cid,gid = int(row['competition_id']),int(row['game_id'])
        prior = records.get(gid)
        if prior is not None:
            if int(prior['competition_id']) != cid:
                raise ValueError(f'Cached result competition mismatch: {gid}')
            if not (args.retry_errors and prior['probe_status'] in {'FETCH_ERROR','RAW_REVIEW'}):
                continue
        print(f'[{i}/{len(chosen)}] {cid}/{gid} {row["year"]} {row["declared_pbp"]}',flush=True)
        rec = {**row,'probe_status':'FETCH_ERROR','raw_events':None,'raw_gameplay_events':None,
               'parsed_pbp_rows':None,'box_players_rows':None,'box_teams_rows':None,
               'parse_status':'NOT_RUN','error':'','parse_error':'',
               'cached_before':raw_path(RAW_DIR/str(cid)/str(gid)).exists()}
        try:
            path = download_game(cid,gid)
            raw = read_raw(path)
            validate_identity(raw,cid,gid)
            rec['probe_status'] = 'RAW_REVIEW'
            rec.update(inspect_payload(raw))
            if rec['probe_status'] in {'PBP_PRESENT','PBP_NON_GAMEPLAY'}:
                try:
                    tables = parse_game(raw)
                    rec.update(parsed_pbp_rows=len(tables['pbp']),box_players_rows=len(tables['box_players']),
                               box_teams_rows=len(tables['box_teams']),parse_status='OK')
                except Exception as exc:
                    rec['parse_status']='ERROR'
                    rec['parse_error']=f'{type(exc).__name__}: {exc}'
        except Exception as exc:
            rec['error']=f'{type(exc).__name__}: {exc}'
        records[gid]=rec
        write_csv(pd.DataFrame(list(records.values())),report)
        print(f'[{rec["probe_status"]}] events={rec["raw_events"]} parse={rec["parse_status"]} {rec["error"]} {rec["parse_error"]}',flush=True)
    result = pd.DataFrame([records[int(g)] for g in chosen.game_id if int(g) in records])
    print('\n--- PBP PROBE SUMMARY ---')
    print('Plan:',len(plan),'| selected:',len(chosen),'| recorded:',len(result))
    if not result.empty:
        print(pd.crosstab(result['declared_pbp'],result['probe_status']).to_string())
        print('Parser errors:',int(result['parse_status'].eq('ERROR').sum()))
    print('Output:',out)


if __name__ == '__main__':
    main()
