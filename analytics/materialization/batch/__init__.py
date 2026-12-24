"""Linux competition-parallel runner and cross-platform receipt path checks.

No change to the fingerprinted executor or statistical builders. The parent
owns the existing exclusive flock; forked workers inherit its open description
and each processes exactly one competition using independent SQLite connections.
"""
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import json
import os
import re
import sys
import time

ELIGIBLE = {'EVENT_SNAPSHOT', 'EMPTY_EVENT_SNAPSHOT', 'BOX_WITHOUT_SNAPSHOT'}
THREAD_VARS = ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS',
               'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'BLIS_NUM_THREADS')


def identity():
    from ..fingerprints import engine_identity, FileDigests
    return engine_identity(FileDigests())


def native_receipt(record):
    """Accept only the exact relative checkpoint layout, using either separator."""
    from ..registry import REGISTRY
    if not record.receipt_path:
        if record.good_fingerprint or record.receipt_sha256 or record.status == 'COMPLETE':
            raise ValueError('Incomplete publication pointer')
        return record
    if not record.good_fingerprint or not record.receipt_sha256:
        raise ValueError('Incomplete publication pointer')
    if type(record.competition_id) is not int or record.competition_id <= 0 or record.job not in REGISTRY:
        raise ValueError('Invalid publication identity')
    raw = record.receipt_path
    if not isinstance(raw, str):
        raise ValueError('Receipt path must be text')
    if '/' in raw and '\\' in raw:
        raise ValueError('Mixed separators in receipt path')
    pattern = (r'materialized/competitions/'+str(record.competition_id)+'/'+re.escape(record.job)
               +r'/versions/([0-9a-f]{32})/receipt\.json')
    match = re.fullmatch(pattern, raw.replace('\\', '/'))
    if not match:
        raise ValueError('Unexpected receipt path: '+raw)
    return replace(record, receipt_path=str(Path(*raw.replace('\\', '/').split('/'))))


def paths(data, *, apply=False):
    """Verify ALL pointers in target copy before an atomic, path-only migration.

    Never re-sign a receipt, update fingerprints, or change attempt status.
    Caller must transfer a quiescent complete materialized directory first.
    """
    from ..executor import writer_lock
    from ..fingerprints import FileDigests
    from ..planner import state_path
    from ..state import State
    from ..storage import _records, _verify
    data = Path(data).resolve()
    if not state_path(data).is_file():
        raise ValueError('Missing materialization state database')
    with writer_lock(data):
        records = _records(data)
        changed, errors, count = [], [], 0
        files = FileDigests()
        for record in records.values():
            try:
                adapted = native_receipt(record)
                if adapted.receipt_path:
                    _verify(data, adapted, files)
                    count += 1
                if adapted != record:
                    changed.append(adapted)
            except (ValueError, OSError, TypeError) as exc:
                errors.append({'competition_id':record.competition_id, 'job':record.job, 'error':str(exc)})
        if apply and not errors and changed:
            with State(state_path(data)) as db, db.db:
                db.db.executemany('UPDATE jobs SET receipt_path=? WHERE competition_id=? AND job=?',
                    [(r.receipt_path,r.competition_id,r.job) for r in changed])
        return {'records':len(records), 'verified_publications':count, 'paths_to_normalize':len(changed),
                'applied':bool(apply and not errors and changed), 'errors':errors,
                'source_freshness':'NOT_CHECKED', 'engine_identity':identity()}


def selection(data, plan_path, competitions=None, *, all_eligible=False):
    """Explicit scope from saved inventory, checked against current local inventory."""
    from ..benchmark import inventory, workload, JOBS
    if bool(competitions) == bool(all_eligible):
        raise ValueError('Choose explicit competition IDs or all eligible competitions')
    obj = json.loads(Path(plan_path).read_text(encoding='utf-8-sig'))
    if obj.get('schema_version') != 1 or obj.get('jobs') != list(JOBS):
        raise ValueError('Unexpected benchmark plan contract')
    actual = identity()
    if obj.get('engine_identity') != actual:
        raise ValueError('ENGINE_IDENTITY_MISMATCH: expected '+str(obj.get('engine_identity'))+' actual '+actual)
    saved = obj['inventory']
    before = {r['competition_id']:r for r in saved}
    if len(before) != len(saved):
        raise ValueError('Duplicate competition in saved inventory')
    rows = inventory(data)
    live = {r['competition_id']:r for r in rows}
    if set(before) != set(live):
        raise ValueError('Competition scope differs from saved inventory')
    # Attempts may change (pilot and resumed jobs); all input presence/manifest counts must match.
    if any({k:v for k,v in before[c].items() if k != 'attempts'} !=
           {k:v for k,v in live[c].items() if k != 'attempts'} for c in live):
        raise ValueError('Input inventory differs from saved benchmark plan')
    invalid = [r['competition_id'] for r in rows if r['stratum']=='INVALID']
    if invalid:
        raise ValueError('Invalid input inventory: '+str(invalid))
    ids = [r['competition_id'] for r in rows if r['stratum'] in ELIGIBLE] if all_eligible else competitions
    if not ids or len(ids)!=len(set(ids)) or any(type(c) is not int or c not in live or live[c]['stratum'] not in ELIGIBLE for c in ids):
        raise ValueError('Scope must contain distinct eligible competition IDs')
    ids = sorted(ids, key=lambda c:workload(live[c]), reverse=True)
    return {'engine_identity':actual, 'competition_ids':ids,
            'excluded':dict(Counter(r['stratum'] for r in rows if r['competition_id'] not in ids)),
            'paired_box_files':sum(live[c]['paired_box_files'] for c in ids)}


def _atomic_json(path, value):
    from ..benchmark import write_json
    write_json(path,value)


def _worker(data, comp, report_dir, retry_failed, keys=None, allow_selective=False):
    # Only called in fork children of run() while its parent flock is held.
    # The inherited OS file description keeps the global lock alive even if the
    # parent dies. No second lock acquisition; no independent CLI bypass.
    from contextlib import nullcontext, redirect_stdout, redirect_stderr
    import resource
    import traceback
    from .. import executor
    started = time.monotonic()
    report = {'competition_id':comp, 'jobs':{}, 'error':None}
    log = report_dir/(str(comp)+'.log')
    original = executor.writer_lock
    try:
        executor.writer_lock = lambda data: nullcontext()
        with log.open('w', encoding='utf-8', buffering=1) as stream, redirect_stdout(stream), redirect_stderr(stream):
            try:
                result = executor.run(data,[comp],keys,retry_failed=retry_failed,allow_selective=allow_selective)
                report['jobs'] = {key:status for (cid,key),status in result.items() if cid==comp}
            except Exception as exc:
                traceback.print_exc()
                report['error'] = f'{type(exc).__name__}: {exc}'
    finally:
        executor.writer_lock = original
        report['wall_seconds'] = round(time.monotonic()-started,3)
        report['peak_rss_bytes'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024
        _atomic_json(report_dir/(str(comp)+'.json'),report)


@contextmanager
def _linux_lock(data):
    """Same lock file/protocol as executor.writer_lock, without importing pandas
    in the parent before fork. Children inherit the held open-file description.
    """
    import fcntl
    from ..planner import state_path
    path=state_path(data).parent/'executor.lock'
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as f:
        f.seek(0,os.SEEK_END)
        if not f.tell(): f.write(b'0'); f.flush()
        f.seek(0)
        try: fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc: raise ValueError('Another materialization executor holds the writer lock') from exc
        try: yield
        finally: fcntl.flock(f.fileno(),fcntl.LOCK_UN)


def run(data, plan_path, report_dir, *, competitions=None, all_eligible=False, workers=1, retry_failed=False, keys=None, allow_selective=False):
    """Linux-only, one competition per child, bounded concurrency, resumable SQLite.

    Reports are separate from checkpoints. Nonzero/absent child reports are
    failures; unavailable/blocked jobs are never silently counted as success.
    Sources must be frozen throughout. Do not collect/reconstruct/prune concurrently.
    """
    if sys.platform != 'linux':
        raise ValueError('Parallel runner requires Linux fork; use original executor on Windows')
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError('Workers must be between 1 and 8')
    import multiprocessing as mp
    from multiprocessing.connection import wait
    from ..registry import plan
    from ..planner import state_path
    from ..state import State
    data = Path(data).resolve(); report_dir = Path(report_dir).resolve()
    if report_dir.is_relative_to(data/'materialized'):
        raise ValueError('Report directory must be outside materialized checkpoints')
    report_dir.mkdir(parents=True,exist_ok=False)
    ctx = mp.get_context('fork')
    active = {}; results = []; started = time.monotonic()
    jobs = plan(keys)
    if allow_selective and (all_eligible or tuple(keys or ()) != ('rapm',)):
        raise ValueError('Selective RAPM requires explicit competitions and only rapm')
    if not jobs or any(j.scope != 'competition' or (j.strategy != 'batch' and not (allow_selective and j.key == 'rapm')) for j in jobs):
        raise ValueError('Unsupported batch scope')
    expected = {j.key for j in jobs}
    with _linux_lock(data):
        scope = selection(data, plan_path, competitions, all_eligible=all_eligible)
        # Initialize SQLite before forking; never share open SQLite connections.
        with State(state_path(data)):
            pass
        pending = iter(scope['competition_ids']); total = len(scope['competition_ids'])
        def save(complete=False):
            counts = Counter(s for r in results for s in r['jobs'].values())
            report = dict(scope,workers=workers,selected_jobs=[j.key for j in jobs],results=results,job_counts=dict(counts),
                          complete=complete,wall_seconds=round(time.monotonic()-started,3),
                          review_competitions=[r['competition_id'] for r in results if r['error'] or
                              r['exit_code'] or set(r['jobs'])!=expected or any(s in ('FAILED','BLOCKED','RUNNING') for s in r['jobs'].values())])
            _atomic_json(report_dir/'batch.json',report)
            return report
        save()
        try:
            while True:
                while len(active)<workers:
                    comp = next(pending,None)
                    if comp is None: break
                    p=ctx.Process(target=_worker,args=(data,comp,report_dir,retry_failed,keys,allow_selective))
                    p.start(); active[p.sentinel]=(comp,p)
                    print(f'START {comp} | active={len(active)} | done={len(results)}/{total}',flush=True)
                if not active: break
                for sentinel in wait(list(active),timeout=1):
                    comp,p=active.pop(sentinel); p.join(); code=p.exitcode; p.close()
                    try:
                        row=json.loads((report_dir/(str(comp)+'.json')).read_text(encoding='utf-8'))
                    except (OSError,ValueError):
                        row={'competition_id':comp,'jobs':{},'error':'MISSING_WORKER_REPORT'}
                    row['exit_code']=code; results.append(row)
                    print(f'DONE {comp} | {len(results)}/{total} | {dict(Counter(row["jobs"].values()))} | exit={code}',flush=True)
                    save()
        finally:
            # Never unlock while a child may still write. Interrupted jobs retain
            # RUNNING attempts, recoverable by the original executor.
            for comp,p in active.values():
                if p.is_alive(): p.terminate()
            for comp,p in active.values():
                p.join(); p.close()
        return save(complete=True)
