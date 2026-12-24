"""Read one existing processed PBP CSV; never parse raw or rebuild analytics."""
import csv
import hashlib
import io
import os
import re
from contextlib import nullcontext
from pathlib import Path
from .queries import QueryInputError, QueryBusy, _GATE
from .interactive_tables import MAX_TABLE_ROWS

MAX_BYTES = 8 * 1024 * 1024
REQUIRED = {'competition_id','game_id','period_number','clock','action_code'}
INTS = ('event_index','period_number','clock_seconds','organisation_id','player_id','player2_id',
        'score_a','score_b','running_score_a','running_score_b','source_period_index','points_attempted')
TEXT = ('period','clock','action_id','action_code','action_family','description','team_side','statistic_system',
        'event_order_method','sub_direction','made','made_effective','shot_correction_reason','shot_type')


def _int(raw, key):
    if raw is None or raw == '': return None
    if not re.fullmatch(r'-?[0-9]+(?:\.0+)?', raw):
        raise QueryInputError(f'Invalid integer in processed PBP: {key}.')
    n = int(raw.split('.')[0])
    if abs(n) >= 10**18: raise QueryInputError(f'Out-of-range PBP integer: {key}.')
    return n


def _sig(s):
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns


def _read(path):
    with path.open('rb') as f:
        before = _sig(os.fstat(f.fileno()))
        if before[2] > MAX_BYTES: raise QueryInputError('PBP file exceeds the 8 MiB limit; no partial display.')
        data = f.read(MAX_BYTES+1)
        if len(data)>MAX_BYTES: raise QueryInputError('PBP file exceeds the 8 MiB limit; no partial display.')
        if before != _sig(os.fstat(f.fileno())) or before != _sig(path.stat()):
            raise QueryInputError('Processed PBP changed during read; reload.')
    return data


def parse_pbp(data, comp, game):
    if not data: raise QueryInputError('Empty PBP file without a header.')
    try:
        reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'),newline=''), strict=True)
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields) or not REQUIRED.issubset(fields):
            raise QueryInputError('Unsupported or duplicate processed PBP columns.')
        indexed = 'event_index' in fields
        rows = []
        for i, raw in enumerate(reader,1):
            if i>MAX_TABLE_ROWS: raise QueryInputError(f'PBP exceeds {MAX_TABLE_ROWS:,} rows; no partial display.')
            if None in raw or any(v is None for v in raw.values()): raise QueryInputError('Malformed PBP row.')
            if _int(raw['competition_id'],'competition_id')!=comp or _int(raw['game_id'],'game_id')!=game:
                raise QueryInputError('Processed PBP identity mismatch.')
            r={k:_int(raw.get(k),k) for k in INTS}
            r.update({k:raw.get(k) or None for k in TEXT})
            r['file_row']=i
            if not indexed: r['event_index']=i
            if r['event_index'] is None or r['event_index']<=0: raise QueryInputError('Invalid event index.')
            rows.append(r)
    except (UnicodeError,csv.Error) as exc:
        raise QueryInputError('Malformed processed PBP CSV.') from exc
    if indexed:
        rows.sort(key=lambda r:r['event_index'])
        if [r['event_index'] for r in rows] != list(range(1,len(rows)+1)):
            raise QueryInputError('Missing or duplicate event indexes; no partial chronology.')
    warnings=[]
    if not indexed: warnings.append('Legacy schema: sequence is CSV row order, not an explicit event_index.')
    if any(r['event_order_method'] in ('SOURCE_REVIEW','INFERRED_NUMERIC_ID') for r in rows):
        warnings.append('Source ordering was flagged for review or inferred by the processor; inspect Order method.')
    if any(r['period_number'] is None or r['period_number']<1 or r['clock_seconds'] is None or not 0<=r['clock_seconds']<=(600 if r['period_number']<=4 else 300) for r in rows):
        warnings.append('Some period/clock fields are missing or outside expected FIBA limits; retained as recorded.')
    if any(a['period_number'] is not None and b['period_number'] is not None and (b['period_number']<a['period_number'] or (b['period_number']==a['period_number'] and a['clock_seconds'] is not None and b['clock_seconds'] is not None and b['clock_seconds']>a['clock_seconds'])) for a,b in zip(rows,rows[1:])):
        warnings.append('Clock or period reversals detected; event sequence retained without reordering by clock.')
    return rows, warnings, 'EVENT_INDEX' if indexed else 'CSV_ROW_ORDER'


def load_pbp(data_dir, comp, game, *, wait_seconds=5):
    if any(type(x) is not int or not 0<x<10**18 for x in (comp,game)):
        raise QueryInputError('Invalid game identity.')
    root=Path(data_dir).resolve()
    path=root/'processed'/str(comp)/str(game)/'pbp.csv'
    if not path.resolve().is_relative_to(root): raise QueryInputError('PBP path outside dataset.')
    if not _GATE.acquire(timeout=wait_seconds): raise QueryBusy('Dataset request queue busy; retry.')
    try:
        if not path.is_file(): return {'rows':[],'status':'NOT_AVAILABLE','warnings':[],'sha256':None,'sequence':None}
        # Materialization locks coordinate materialized updates. Processed files
        # are individually replaced atomically by the collector, not by this lock.
        from analytics.materialization.planner import state_path
        lock=nullcontext()
        if state_path(root).is_file():
            from analytics.materialization.executor import writer_lock
            lock=writer_lock(root)
        try:
            with lock:
                payload=_read(path)
                rows,warnings,sequence=parse_pbp(payload,comp,game)
        except ValueError as exc:
            if str(exc)=='Another materialization executor holds the writer lock': raise QueryBusy('Dataset locked; retry.') from exc
            raise
        except FileNotFoundError as exc:
            raise QueryInputError('Processed PBP changed during read; reload.') from exc
        return {'rows':rows,'status':'PROCESSED_SOURCE' if rows else 'EMPTY','warnings':warnings,
                'sha256':hashlib.sha256(payload).hexdigest(),'sequence':sequence}
    finally: _GATE.release()
