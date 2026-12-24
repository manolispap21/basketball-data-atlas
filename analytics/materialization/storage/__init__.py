"""Read and manage published materialization bundles, without changing engine identity."""
from dataclasses import dataclass, replace
from datetime import datetime
import json
from pathlib import Path
import re
import shutil

from .. import checkpoints
from ..executor import writer_lock
from ..fingerprints import FileDigests
from ..planner import state_path
from ..registry import REGISTRY
from ..state import Record, State


class StorageError(ValueError):
    """Invalid, missing or non-current publication."""


def _plain(path):
    # Reject symbolic links and Windows junctions (including ancestors).
    return not path.is_symlink() and not getattr(path, 'is_junction', lambda: False)() and path.resolve() == path


def _identity(data, comp, job):
    if type(comp) is not int or comp <= 0 or job not in REGISTRY or REGISTRY[job].scope != 'competition':
        raise StorageError('Invalid competition/job')
    return checkpoints.root(data, comp, job)


@dataclass(frozen=True)
class Publication:
    record: Record
    path: Path
    receipt: dict

    @property
    def latest_attempt_matches(self):
        return (self.record.status == self.receipt['status'] and
                self.record.fingerprint == self.record.good_fingerprint and
                self.record.attempt_id == self.receipt['attempt_id'])

    def summary(self):
        return {'competition_id': self.record.competition_id, 'job': self.record.job,
                'attempt_status': self.record.status, 'publication_status': self.receipt['status'],
                'latest_attempt_matches': self.latest_attempt_matches,
                'source_freshness': 'NOT_CHECKED', 'receipt_path': self.record.receipt_path,
                'receipt': self.receipt}


def _verify(data, record, files):
    """Authenticate receipt against SQLite, then validate table files. No source scan."""
    base = _identity(data, record.competition_id, record.job)
    if not record.receipt_path or not record.good_fingerprint or not record.receipt_sha256:
        raise StorageError('No published receipt')
    path = Path(data)/record.receipt_path
    try:
        if (path.parent.parent != base or path.name != 'receipt.json'
                or not re.fullmatch(r'[0-9a-f]{32}', path.parent.name) or not _plain(path)):
            raise StorageError('Unexpected receipt location')
        if not path.is_file() or files.file(path) != record.receipt_sha256:
            raise StorageError('Receipt hash mismatch')
        info = json.loads(path.read_text(encoding='utf-8'))
        # Latest execution status can be FAILED/RUNNING while the last published
        # receipt is still valid. Authenticate its status before adapting Record.
        if not isinstance(info, dict) or not isinstance(info.get('tables'), dict):
            raise StorageError('Invalid receipt structure')
        for name in REGISTRY[record.job].outputs:
            table_path = path.parent/(name+'.parquet')
            if not _plain(table_path) or not table_path.is_file():
                raise StorageError('Missing or linked table: '+name)
            if not isinstance(info['tables'].get(name), dict):
                raise StorageError('Invalid table metadata: '+name)
        verified_path, verified = checkpoints.inspect(data, record.competition_id, record.job,
            record.good_fingerprint, replace(record, status=info['status']), files=files)
        for name, meta in verified['tables'].items():
            if (type(meta['rows']) is not int or meta['rows'] < 0 or not isinstance(meta['columns'], list)
                    or not all(isinstance(c, str) for c in meta['columns'])
                    or len(set(meta['columns'])) != len(meta['columns'])):
                raise StorageError('Invalid table metadata: '+name)
        return Publication(record, verified_path, verified)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise StorageError(str(exc)) from exc


def publication(data, comp, job, *, allow_previous=False):
    """Verified last publication; reject a superseded/failed latest attempt by default.

    Source freshness is deliberately NOT checked. Use the planner for input currency.
    Paths are immutable until explicit offline pruning; do not retain across pruning.
    """
    data = Path(data).resolve(); _identity(data, comp, job)
    with State(state_path(data), readonly=True) as db:
        record = db.get(comp, job)
    if record is None:
        raise StorageError('No recorded job')
    result = _verify(data, record, FileDigests())
    if not result.latest_attempt_matches and not allow_previous:
        raise StorageError('Latest attempt does not match publication; explicit allow_previous required')
    return result


def read_table(data, comp, job, table, *, allow_previous=False, allow_unavailable=False):
    """Read one verified table and return (DataFrame, publication metadata).

    UNAVAILABLE diagnostic data require explicit opt-in; no fallback or zero fill.
    Uses the writer lock so offline pruning cannot remove a version during decoding.
    """
    data = Path(data).resolve(); _identity(data, comp, job)
    if table not in REGISTRY[job].outputs:
        raise StorageError('Unknown table for job: '+str(table))
    if not state_path(data).is_file():
        raise StorageError('No materialization state')
    with writer_lock(data):
        pub = publication(data, comp, job, allow_previous=allow_previous)
        if pub.receipt['status'] == 'UNAVAILABLE' and not allow_unavailable:
            raise StorageError('Publication UNAVAILABLE; explicit allow_unavailable required')
        meta = pub.receipt['tables'][table]
        frame = checkpoints._read_table(pub.path.parent/meta['file'])
        if len(frame) != meta['rows'] or list(frame.columns) != meta['columns']:
            raise StorageError('Table schema/count mismatch: '+table)
        if not frame.empty and ('competition_id' not in frame or not frame.competition_id.eq(comp).fillna(False).all()):
            raise StorageError('Table competition mismatch: '+table)
        return frame, pub


def _records(data):
    with State(state_path(data), readonly=True) as db:
        if db.db is None:
            return {}
        return {(r['competition_id'],r['job']): Record(**dict(r)) for r in
                db.db.execute('SELECT * FROM jobs ORDER BY competition_id,job')}


def _size(path):
    """Count only regular files in a flat immutable bundle; never follow links."""
    return sum(p.stat().st_size for p in path.iterdir() if _plain(p) and p.is_file())


def _unreferenced(data, comp, job, path, files):
    """A self-consistent bundle is NOT proof it was ever published."""
    receipt = path/'receipt.json'
    if not _plain(receipt):
        raise StorageError('Linked receipt')
    info = json.loads(receipt.read_text(encoding='utf-8'))
    expected = {'receipt.json'} | {n+'.parquet' for n in REGISTRY[job].outputs}
    if {p.name for p in path.iterdir()} != expected or any(not _plain(p) or not p.is_file() for p in path.iterdir()):
        raise StorageError('Unexpected version contents')
    rec = Record(comp,job,info['status'],info['fingerprint'],path.name,'',info['created_utc'],
                 info['fingerprint'],str(receipt.relative_to(data)),files.file(receipt))
    return _verify(data, rec, files)


def inventory(data, competitions=None, *, keep_previous=1):
    """Read-only inventory and conservative prune plan. No sources are read.

    Noncurrent bundles are unreferenced, not necessarily previously published.
    Unknown, corrupt, staging and unlinked bundles with no good current pointer
    are never prune candidates. Retain at least keep_previous newest valid ones.
    """
    if type(keep_previous) is not int or keep_previous < 0:
        raise StorageError('keep_previous must be a nonnegative integer')
    if competitions is not None and any(type(c) is not int or c <= 0 for c in competitions):
        raise StorageError('Invalid competition filter')
    data = Path(data).resolve(); records = _records(data); files = FileDigests()
    selected = None if competitions is None else set(competitions)
    keys = set(records); warnings = []
    protected = {(data/r.receipt_path).resolve() for r in records.values() if r.receipt_path}
    base = data/'materialized'/'competitions'
    if base.exists():
        if not _plain(base):
            raise StorageError('Linked competition root')
        for c in sorted(base.iterdir()):
            if not _plain(c) or not c.is_dir() or not re.fullmatch(r'[1-9][0-9]*', c.name):
                warnings.append(str(c.relative_to(data))); continue
            comp = int(c.name)
            if selected is not None and comp not in selected: continue
            for j in sorted(c.iterdir()):
                if not _plain(j) or not j.is_dir() or j.name not in REGISTRY or REGISTRY[j.name].scope != 'competition':
                    warnings.append(str(j.relative_to(data))); continue
                keys.add((comp,j.name))
    jobs = []; versions = []
    for comp,job in sorted(keys):
        if selected is not None and comp not in selected: continue
        rec = records.get((comp,job)); pub = None; error = None
        try:
            if rec and rec.receipt_path: pub = _verify(data,rec,files)
        except StorageError as exc: error = str(exc)
        jobs.append({'competition_id':comp,'job':job,'attempt_status':rec.status if rec else None,
                     'publication_status':pub.receipt['status'] if pub else None,
                     'latest_attempt_matches':pub.latest_attempt_matches if pub else False,
                     'receipt_path':rec.receipt_path if rec else None,'error':error,
                     'rows':sum(t['rows'] for t in pub.receipt['tables'].values()) if pub else None})
        try: root = _identity(data,comp,job)
        except StorageError: continue
        if not root.exists(): continue
        if not _plain(root): warnings.append(str(root.relative_to(data))); continue
        prior = []
        pointed = data/rec.receipt_path if rec and rec.receipt_path else None
        for path in sorted(root.iterdir()):
            row = {'competition_id':comp,'job':job,'version':path.name,'path':str(path.relative_to(data)),
                   'bytes':0,'status':'UNKNOWN','prune_candidate':False,'created_utc':None}
            versions.append(row)
            if not _plain(path) or not path.is_dir(): continue
            row['bytes'] = _size(path)
            if pointed == path/'receipt.json':
                row['status'] = 'CURRENT' if pub else 'CURRENT_INVALID'; continue
            if path.name.startswith('.stage-'):
                row['status']='STAGING'; continue
            if not re.fullmatch(r'[0-9a-f]{32}',path.name): continue
            try:
                old = _unreferenced(data,comp,job,path,files)
                row.update(status='UNREFERENCED',created_utc=old.receipt['created_utc'])
                date = datetime.fromisoformat(row['created_utc'])
                if date.tzinfo is None: raise StorageError('Invalid creation date')
                if (path/'receipt.json').resolve() not in protected: prior.append(row)
            except (OSError,ValueError,TypeError,KeyError): row['status']='UNREFERENCED_INVALID'
        if pub and pub.latest_attempt_matches:
            for row in sorted(prior,key=lambda r:(datetime.fromisoformat(r['created_utc']),r['version']),reverse=True)[keep_previous:]:
                row['prune_candidate']=True
    return {'source_freshness':'NOT_CHECKED','keep_previous':keep_previous,'jobs':jobs,'versions':versions,
            'warnings':warnings,'summary':{'jobs':len(jobs),'verified_publications':sum(j['publication_status'] is not None for j in jobs),
              'published_rows':sum(j['rows'] or 0 for j in jobs),'versions':len(versions),
              'version_bytes':sum(v['bytes'] for v in versions),'prune_candidates':sum(v['prune_candidate'] for v in versions),
              'prune_bytes':sum(v['bytes'] for v in versions if v['prune_candidate'])}}


def prune(data, competitions, *, keep_previous=1, apply=False):
    """Preview by default. Explicit offline apply, with the executor's writer lock.

    All other external readers must be stopped before apply. Never delete current,
    invalid, staging, unknown or unreferenced versions with no verified current job.
    """
    data = Path(data).resolve()
    if apply and not competitions:
        raise StorageError('Explicit competition scope required for apply')
    if not apply: return inventory(data, competitions, keep_previous=keep_previous)
    if not state_path(data).is_file(): raise StorageError('No materialization state')
    with writer_lock(data):
        report = inventory(data, competitions, keep_previous=keep_previous)
        if report['warnings'] or any(j['error'] for j in report['jobs']):
            raise StorageError('Resolve inventory errors/unknown paths before pruning')
        deleted = []
        for row in report['versions']:
            if not row['prune_candidate']: continue
            path = data/row['path']
            # Recheck exact path and flat bundle contents immediately before removal.
            _unreferenced(data,row['competition_id'],row['job'],path,FileDigests())
            shutil.rmtree(path)
            deleted.append(row['path'])
        report['deleted'] = deleted
        return report
