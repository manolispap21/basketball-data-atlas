"""Immutable Parquet checkpoints; SQLite receipt pointer is the commit boundary."""
from pathlib import Path
import json
import os
import re
from tempfile import TemporaryDirectory
import pandas as pd
from .adapters import Result, validate_frames
from .registry import REGISTRY
from .fingerprints import FileDigests
from .state import utc


class InvalidCheckpoint(ValueError):
    pass


def root(data, comp, job):
    if type(comp) is not int or comp <= 0 or job not in REGISTRY:
        raise ValueError('Invalid checkpoint identity')
    return Path(data).resolve()/'materialized'/'competitions'/str(comp)/job/'versions'


def _write_table(frame, path):
    frame.to_parquet(path, engine='pyarrow', compression='zstd', index=False)


def _read_table(path):
    return pd.read_parquet(path, engine='pyarrow')


def publish(data, result, fingerprint, attempt):
    """Return receipt path/hash; caller commits pointer only after successful write.

    Staging and final version are on same filesystem. An orphan version after
    process interruption is harmless and never treated as current by readers.
    """
    job = REGISTRY[result.job]
    validate_frames(job, result.competition_id, result.frames)
    if result.status not in ('COMPLETE','UNAVAILABLE') or not re.fullmatch('[0-9a-f]{32}', attempt):
        raise ValueError('Invalid publication attempt')
    base = root(data, result.competition_id, result.job)
    base.mkdir(parents=True, exist_ok=True)
    target = base/attempt
    if target.exists():
        raise FileExistsError(target)
    info = {'schema_version':1, 'competition_id':result.competition_id, 'job':result.job,
            'fingerprint':fingerprint, 'attempt_id':attempt, 'status':result.status,
            'reason':result.reason, 'metadata':result.metadata, 'created_utc':utc(), 'tables':{}}
    files = FileDigests()
    with TemporaryDirectory(prefix='.stage-', dir=base) as tmp:
        stage = Path(tmp)/'bundle'; stage.mkdir()
        for name, frame in result.frames.items():
            path = stage/(name+'.parquet')
            _write_table(frame, path)
            with path.open('rb+') as f:
                os.fsync(f.fileno())
            info['tables'][name] = {'file':path.name, 'rows':len(frame), 'columns':list(frame.columns),
                                    'sha256':files.file(path)}
        receipt = stage/'receipt.json'
        with receipt.open('w',encoding='utf-8') as f:
            json.dump(info,f,ensure_ascii=False,indent=2,allow_nan=False)
            f.flush(); os.fsync(f.fileno())
        receipt_hash = files.file(receipt)
        stage.rename(target)
    return str((target/'receipt.json').relative_to(Path(data).resolve())), receipt_hash


def inspect(data, comp, key, fingerprint, record, *, files=None):
    """Verify receipt identity and all files without decoding entire tables."""
    files = files if files is not None else FileDigests()
    try:
        if not record or record.good_fingerprint != fingerprint or not record.receipt_path:
            raise InvalidCheckpoint('No matching publication')
        path = (Path(data).resolve()/record.receipt_path).resolve()
        base = root(data, comp, key).resolve()
        if path.parent.parent != base or path.name != 'receipt.json' or not re.fullmatch('[0-9a-f]{32}',path.parent.name):
            raise InvalidCheckpoint('Unexpected receipt location')
        if files.file(path) != record.receipt_sha256:
            raise InvalidCheckpoint('Receipt hash mismatch')
        info = json.loads(path.read_text(encoding='utf-8'))
        if (info['schema_version'],info['competition_id'],info['job'],info['fingerprint'],info['attempt_id'],info['status']) != (1,comp,key,fingerprint,path.parent.name,record.status):
            raise InvalidCheckpoint('Receipt identity mismatch')
        if info['status'] not in ('COMPLETE','UNAVAILABLE') or set(info['tables']) != set(REGISTRY[key].outputs):
            raise InvalidCheckpoint('Receipt table contract mismatch')
        for name, meta in info['tables'].items():
            f = path.parent/(name+'.parquet')
            if meta['file'] != f.name or not meta['sha256'] or files.file(f) != meta['sha256']:
                raise InvalidCheckpoint('Table hash mismatch: '+name)
        return path, info
    except (OSError,ValueError,TypeError,KeyError) as exc:
        raise InvalidCheckpoint(str(exc)) from exc


def load(bundle):
    path, info = bundle
    frames = {}
    for name, meta in info['tables'].items():
        df = _read_table(path.parent/meta['file'])
        if len(df) != meta['rows'] or list(df.columns) != meta['columns']:
            raise InvalidCheckpoint('Table schema/count mismatch: '+name)
        frames[name] = df
    validate_frames(REGISTRY[info['job']],info['competition_id'],frames)
    return Result(info['competition_id'],info['job'],frames,info['status'],info['reason'],info['metadata'])
