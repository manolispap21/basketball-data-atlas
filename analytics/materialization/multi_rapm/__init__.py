"""Explicit, portable index of audited multi-competition RAPM publications.

Only registration writes. No source freshness claims or statistical recomputation.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

import pandas as pd
from analytics import scouting_profile as profile
from analytics.rapm_multi import sha
from ..executor import writer_lock

KEYS = ('gender', 'age', 'type', 'discipline', 'official')
FINAL_TABLES = {'holdout_common_sample_diagnostics', 'validation_learning_curve',
                'final_player_ratings', 'final_model_summary'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def index_path(data):
    return Path(data) / 'materialized/catalog/multi_rapm_index.json'


def cohort_key(meta):
    require(isinstance(meta, dict), 'INVALID_COHORT')
    key = tuple(meta.get(k) for k in KEYS)
    require(all(isinstance(v, str) and v.strip() for v in key), 'INCOMPLETE_COHORT')
    return key


def safe_root(data, rel):
    require(isinstance(rel, str) and '\\' not in rel and ':' not in rel, 'INVALID_RUN_PATH')
    p = PurePosixPath(rel)
    require(not p.is_absolute() and '..' not in p.parts and p.as_posix() == rel
            and p.parts[:2] == ('materialized', 'multi_rapm') and len(p.parts) > 2,
            'INVALID_RUN_PATH')
    base = Path(data).resolve() / 'materialized/multi_rapm'
    root = Path(data).resolve().joinpath(*p.parts)
    require(root.resolve() == root and root.is_relative_to(base), 'UNSAFE_RUN_PATH')
    return root


def _json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _csv(path, count):
    require(type(count) is int and count >= 0, 'INVALID_ROW_COUNT')
    try:
        frame = pd.read_csv(path, encoding='utf-8-sig', low_memory=False)
    except pd.errors.EmptyDataError:
        require(count == 0, 'EMPTY_NONEMPTY_TABLE')
        frame = pd.DataFrame()
    require(len(frame) == count, 'ROW_COUNT_MISMATCH:'+path.name)
    return frame


def _manifests(root):
    paths = [root / stage / 'manifest.json' for stage in ('sample','experiment','final')]
    sm, em, fm = map(_json, paths)
    hashes = [sha(p) for p in paths]
    require(all(m.get('schema_version') == '1.0' for m in (sm,em,fm)), 'INVALID_SCHEMA')
    require(sm['cohort'] == em['cohort'] == fm['cohort'], 'COHORT_MISMATCH')
    cohort_key(sm['cohort'])
    require(sm.get('format') == 'parquet' and sm.get('sample') == 'SUPPORTED_FULL_TEN_EVENT_CHECKED', 'NOT_PRODUCTION_SAMPLE')
    require(em.get('selection') == 'VALIDATION_ONLY' and fm.get('selection') == 'FROZEN_VALIDATION_ONLY', 'INVALID_SELECTION')
    require(em['sample_manifest_sha256'] == fm['sample_manifest_sha256'] == hashes[0]
            and fm['experiment_manifest_sha256'] == hashes[1], 'MANIFEST_CHAIN_MISMATCH')
    require(fm['as_of_exclusive'] == em['end_exclusive'], 'CUTOFF_MISMATCH')
    require(set(fm['rows']) == FINAL_TABLES, 'INVALID_FINAL_TABLES')
    require(all(type(sm.get(k)) is int and sm[k] > 0 for k in ('games','possessions'))
            and isinstance(sm.get('competitions'), list) and bool(sm['competitions']), 'INVALID_SAMPLE_TOTALS')
    require(type(fm['bootstrap_repeats']) is int and fm['bootstrap_repeats'] >= 2, 'INVALID_BOOTSTRAP')
    return sm, em, fm, hashes


def describe(data, folder):
    data = Path(data).resolve()
    root = Path(folder).absolute()
    rel = root.relative_to(data).as_posix()
    root = safe_root(data, rel)
    sm, em, fm, hashes = _manifests(root)
    files = {}
    for stage, manifest in [('experiment',em),('final',fm)]:
        for name, count in sorted(manifest['rows'].items()):
            require(isinstance(name,str) and name.isidentifier(), 'INVALID_TABLE_NAME')
            path = root/stage/(name+'.csv')
            frame = _csv(path,count)
            if stage == 'final' and name == 'final_player_ratings':
                require(not frame.empty and not frame.duplicated(['player_id','window']).any(), 'INVALID_FINAL_RATINGS')
                require(frame.as_of_exclusive.eq(fm['as_of_exclusive']).all() and fm['primary_window'] in set(frame.window), 'INVALID_RATINGS_WINDOW_OR_DATE')
            files[f'{stage}/{name}.csv'] = sha(path)
    diag = _csv(root/'final/holdout_common_sample_diagnostics.csv',fm['rows']['holdout_common_sample_diagnostics'])
    require(not diag.duplicated('subset').any() and {'ALL','RAPM_FULLY_KNOWN'} <= set(diag.subset), 'INVALID_HOLDOUT_DIAGNOSTICS')
    return dict(cohort=sm['cohort'], run=rel, games=sm['games'], possessions=sm['possessions'],
                competitions=len(sm['competitions']), primary_window=fm['primary_window'],
                as_of_exclusive=fm['as_of_exclusive'], validation_start=em['validation_start'],
                test_start=em['test_start'], bootstrap_repeats=fm['bootstrap_repeats'],
                manifest_hashes=dict(zip(('sample','experiment','final'),hashes)), table_hashes=files,
                holdout=profile.records(diag[diag.subset.isin(['ALL','RAPM_FULLY_KNOWN'])]),
                source_freshness='NOT_CHECKED')


def register(data, folders, *, expected_count=None):
    data = Path(data).resolve()
    require(data.is_dir(), 'DATA_NOT_FOUND')
    with writer_lock(data):
        entries = [describe(data,p) for p in folders]
        keys = [cohort_key(e['cohort']) for e in entries]
        require(bool(entries) and len(set(keys)) == len(keys), 'EMPTY_OR_DUPLICATE_COHORTS')
        require(expected_count is None or len(entries)==expected_count, 'UNEXPECTED_COHORT_COUNT')
        report = dict(schema_version=1, created_utc=datetime.now(timezone.utc).isoformat(),
                      source_freshness='NOT_CHECKED', entries=sorted(entries,key=lambda e:cohort_key(e['cohort'])))
        target = index_path(data); temp = None
        try:
            with NamedTemporaryFile('w',encoding='utf-8',dir=target.parent,prefix='.multi-rapm-',delete=False) as f:
                temp=Path(f.name); json.dump(report,f,allow_nan=False,indent=2); f.flush(); os.fsync(f.fileno())
            os.replace(temp,target)
        finally:
            if temp is not None and temp.exists(): temp.unlink()
        return report


def load(data):
    report = _json(index_path(data))
    require(report.get('schema_version') == 1 and isinstance(report.get('entries'),list), 'INVALID_MULTI_RAPM_INDEX')
    entries = report['entries']; keys = [cohort_key(e['cohort']) for e in entries]
    require(bool(keys) and len(keys)==len(set(keys)), 'DUPLICATE_OR_EMPTY_INDEX')
    for e in entries: safe_root(data,e['run'])
    return report


def verify(data, entry):
    root = safe_root(data,entry['run'])
    # Rebuild metadata from the current immutable files and compare the pinned hashes.
    current = describe(data,root)
    require(current == entry, 'MULTI_RAPM_INDEX_MISMATCH')
    return root


def player(data, meta, pid):
    require(type(pid) is int and pid > 0, 'INVALID_PLAYER_ID')
    if not index_path(data).is_file(): return profile.section('NOT_PUBLISHED')
    try:
        key = cohort_key(meta)
    except ValueError:
        return profile.section('INCOMPLETE_COHORT')
    try:
        entries = load(data)['entries']
        entry = next((e for e in entries if cohort_key(e['cohort'])==key),None)
        if entry is None: return profile.section('NO_COMPATIBLE_COHORT')
        root = verify(data,entry)
        section = profile.multi_rapm(root/'final',pid,meta)
        section.update(run=entry['run'],holdout=entry['holdout'],source_freshness='NOT_CHECKED',
                       source=str(PurePosixPath(entry['run'])/'final'))
        return section
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        return profile.section('INVALID_PUBLICATION',reason=str(exc))
