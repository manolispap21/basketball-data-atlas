"""Read-only inventory of published reconstruction metadata for RAPM cohorts.

This is a coarse candidate screen, not a reconstruction audit or a RAPM sample.
Run from the project root: python -m analytics.rapm_inventory
"""
import argparse
import json
from datetime import date
from pathlib import Path

import pandas as pd

META = {
    'name': 'competition_official_name',
    'code': 'competition_competition_code',
    'season': 'competition_season',
    'gender': 'competition_gender',
    'age': 'competition_age_category',
    'age_type': 'competition_competition_category_age_type',
    'type': 'competition_competition_type',
    'zone': 'competition_fiba_zone',
    'category': 'competition_competition_category_code',
    'category_name': 'competition_competition_category_name',
    'discipline': 'competition_discipline',
    'official': 'competition_official',
}
REQUIRED = ('game_manifest', 'lineup_game_quality', 'lineup_team_quality',
            'possession_game_quality', 'possession_team_quality', 'stints',
            'possessions', 'possession_stints', 'possession_quality',
            'event_lineups', 'event_possessions', 'event_stints')
GOOD = ('VERIFIED_EXACT', 'VERIFIED_TOLERANCE', 'PARTIAL')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def dates(s):
    """Use explicit UTC date when available; local date is a labeled fallback."""
    def parse(v):
        try:
            return date.fromisoformat(str(v)[:10]).isoformat()
        except ValueError:
            return None
    u = s.get('game_date_time_utc', pd.Series(None, index=s.index, dtype=object)).map(parse)
    l = s.get('game_date_time', pd.Series(None, index=s.index, dtype=object)).map(parse)
    return u.fillna(l), u.isna() & l.notna()


def load_schedule(path, comp):
    s = pd.read_csv(path, encoding='utf-8-sig', dtype=str)
    require(len(s)>0, 'EMPTY_SCHEDULE')
    require(s['competition_competition_id'].eq(str(comp)).all(), 'SCHEDULE_COMPETITION_ID')
    g = pd.to_numeric(s['game_id'], errors='raise')
    require(g.notna().all() and g.gt(0).all() and (g % 1 == 0).all() and not g.duplicated().any(), 'SCHEDULE_GAME_IDS')
    s['game_id'] = g.astype('int64')
    return s


def metadata(s):
    out = {}
    for key, col in META.items():
        values = sorted(set(s[col].dropna().str.strip()) - {''}) if col in s else []
        out[key] = values[0] if len(values)==1 else ''
        if len(values)>1:
            out[key+'_conflicting_values'] = json.dumps(values, ensure_ascii=False)
    out['cohort_metadata_complete'] = all(out[k] for k in ('gender','age','type','discipline')) and not any(k.endswith('_conflicting_values') for k in out)
    return out


def read_quality(root, manifest, comp, name, source_csv=False):
    t = manifest['tables'][name]
    path = root/(name+'.csv' if source_csv else t['file'])
    df = pd.read_csv(path) if source_csv else pd.read_parquet(path, engine='pyarrow')
    require(len(df)==t['rows'] and df['competition_id'].eq(comp).fillna(False).all(), 'SNAPSHOT_TABLE_IDENTITY_'+name)
    keys = ['game_id','team_side'] if name=='lineup_team_quality' else ['game_id']
    require(df[keys].notna().all().all() and not df.duplicated(keys).any(), 'SNAPSHOT_DUPLICATE_OR_MISSING_KEYS_'+name)
    return df


def candidate_ids(s, gm, lgame, lt, pg):
    completed = s[s.status_code.isin(('VALID','CLOS')) & s.game_play_by_play_status_code.eq('VALID')]
    m = gm[gm.status.isin(('READY','REVIEW')) & gm.stints.gt(0) & gm.possessions.gt(0) & gm.possession_status.isin(('STRUCTURAL_PASS','REVIEW'))]
    m = m.merge(lgame[['game_id','status','game_seconds']], on='game_id', suffixes=('','_lgame'), validate='one_to_one')
    m = m[m.lineup_status.eq(m.status_lgame)]
    p = pg[pg.reference_review.eq(False).fillna(False)]
    m = m.merge(p[['game_id','status']], on='game_id', suffixes=('','_pg'), validate='one_to_one')
    m = m[m.possession_status.eq(m.status_pg)]
    l = lt.merge(m[['game_id','game_seconds']], on='game_id', suffixes=('','_game'), validate='many_to_one')
    good = (l.status.isin(GOOD) & l.minutes_reference_valid.eq(True) & l.pm_reference_valid.eq(True) &
            l.residual_seconds_violations.eq(0) & l.residual_pm_violations.eq(0) & l.game_seconds.eq(l.game_seconds_game)).fillna(False)
    l = l.assign(good=good)
    valid = {int(g) for g, t in l.groupby('game_id') if len(t)==2 and set(t.team_side)=={'A','B'} and t.good.all()}
    return set(completed.game_id) & set(m.game_id) & valid


def inspect(data, comp, source_csv=False):
    path = data/'metadata'/str(comp)/'schedule.csv'
    root = data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)
    row = dict(competition_id=comp, inventory_status='OK', detail='', candidate_games=None, candidate_possessions_upper=None)
    try:
        s = load_schedule(path, comp)
        row.update(metadata(s))
        row.update(scheduled_games=len(s), completed_games=int(s.status_code.isin(('VALID','CLOS')).sum()), completed_valid_pbp_games=int((s.status_code.isin(('VALID','CLOS')) & s.game_play_by_play_status_code.eq('VALID')).sum()))
        if not (root/'manifest.json').is_file():
            row.update(inventory_status='NO_SNAPSHOT', candidate_games=0, candidate_possessions_upper=0)
            return row
        manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
        require(manifest.get('competition_id')==comp and manifest.get('schema_version')=='1.0' and manifest.get('format')=='parquet', 'SNAPSHOT_IDENTITY')
        row['snapshot_created_utc'] = manifest.get('created_utc')
        row['snapshot_games'] = len(manifest['game_ids'])
        for name in REQUIRED:
            require(manifest['tables'][name]['file']==name+'.parquet' and (root/(name+('.csv' if source_csv else '.parquet'))).is_file(), 'MISSING_SNAPSHOT_TABLE_'+name)
        gm, lg, lt, pg = (read_quality(root, manifest, comp, name, source_csv) for name in REQUIRED[:4])
        require(set(gm.game_id)==set(manifest['game_ids']), 'SNAPSHOT_GAME_IDS')
        row['snapshot_ready_review_games'] = int(gm.status.isin(('READY','REVIEW')).sum())
        ids = candidate_ids(s, gm, lg, lt, pg)
        a = s[s.game_id.isin(ids)]
        d, fallback = dates(a)
        row.update(candidate_games=len(ids), candidate_possessions_upper=int(gm.loc[gm.game_id.isin(ids),'possessions'].sum()),
                   candidate_dated_games=int(d.notna().sum()), candidate_local_date_fallback_games=int(fallback.sum()),
                   candidate_first_date=min(d.dropna(), default=''), candidate_last_date=max(d.dropna(), default=''),
                   candidate_statistic_systems=json.dumps(sorted(set(a.statistic_system.dropna()))) if 'statistic_system' in a else '[]')
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        row.update(inventory_status='UNAVAILABLE', detail=f'{type(exc).__name__}: {exc}')
    return row


def inventory(data, source_csv=False):
    data = Path(data)
    snapshots = data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'
    paths = list((data/'metadata').glob('*/schedule.csv'))
    ids = {int(p.parent.name) for p in paths if p.parent.name.isdecimal()}
    ids |= {int(p.name) for p in snapshots.iterdir() if p.is_dir() and p.name.isdecimal()} if snapshots.is_dir() else set()
    require(bool(ids), 'NO_LOCAL_COMPETITIONS')
    return pd.DataFrame([inspect(data, comp, source_csv) for comp in sorted(ids)])


def main():
    from config import DATA_DIR
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir', type=Path, default=DATA_DIR)
    p.add_argument('--output', type=Path, default=Path.home()/'Downloads'/'FIBA_rapm_inventory.csv')
    p.add_argument('--source-csv', action='store_true', help='Diagnostic only; requires snapshot CSV copies')
    a = p.parse_args()
    df = inventory(a.data_dir, a.source_csv)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.output, index=False, encoding='utf-8-sig')
    print('Competitions:', len(df), '| inventory:', df.inventory_status.value_counts().to_dict())
    valid = df[df.inventory_status.eq('OK') & df.cohort_metadata_complete.eq(True) & df.candidate_games.gt(0)] if 'cohort_metadata_complete' in df else df.iloc[:0]
    if not valid.empty:
        print(valid.groupby(['gender','age','type'], dropna=False).agg(competitions=('competition_id','size'), candidate_games=('candidate_games','sum'), candidate_possessions_upper=('candidate_possessions_upper','sum')).to_string())
    print('Candidate screen only; actual training sample will be smaller.')
    print('Output:', a.output)


if __name__ == '__main__':
    main()
