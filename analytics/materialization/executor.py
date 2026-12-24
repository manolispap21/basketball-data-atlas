"""Run routine competition analytics; durable checkpoints, single writer, explicit scope."""
import argparse
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
import os
import sqlite3
import time
from . import checkpoints
from .adapters import compute, accepts_dependency
from .fingerprints import FileDigests
from .planner import build_plan, discover, state_path
from .registry import plan, REGISTRY
from .state import State


@contextmanager
def writer_lock(data):
    """OS-held lock is released on process death, even on Windows. Never unlink it."""
    path = state_path(data).parent/'executor.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as f:
        f.seek(0, os.SEEK_END)
        if not f.tell():
            f.write(b'0'); f.flush()
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            acquire = lambda: msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            release = lambda: msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            acquire = lambda: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            release = lambda: fcntl.flock(f, fcntl.LOCK_UN)
        try:
            acquire()
        except OSError as exc:
            raise ValueError('Another materialization executor holds the writer lock') from exc
        try:
            yield
        finally:
            f.seek(0); release()


def run(data, competitions, keys=None, *, force=False, retry_failed=False, allow_selective=False):
    data = Path(data).resolve()
    if allow_selective and tuple(keys or ()) != ('rapm',):
        raise ValueError('Selective RAPM requires explicit rapm job')
    jobs = plan(keys)
    if not jobs or any(j.scope != 'competition' or (j.strategy != 'batch' and not (allow_selective and j.key == 'rapm')) for j in jobs):
        raise ValueError('Executor supports routine competition batch jobs only')
    if not competitions or any(type(c) is not int or c <= 0 for c in competitions):
        raise ValueError('Explicit positive competition IDs required')
    if not (data/'metadata').is_dir():
        raise ValueError('Missing metadata directory')
    all_statuses = {}
    with writer_lock(data), State(state_path(data)) as db:
        for comp in sorted(set(competitions)):
            # With exclusive OS lock, any RUNNING row from this executor is abandoned.
            recovered = set()
            for j in jobs:
                rec = db.get(comp,j.key)
                if rec and rec.status == 'RUNNING':
                    db.recover(comp,j.key,rec.attempt_id); recovered.add(j.key)
            files = FileDigests()
            tasks = build_plan(data,[comp],keys,force=force,execution=True,files=files)
            cache, statuses, effective = {}, {}, {}
            counts = Counter(d for t in tasks for d in REGISTRY[t.job].dependencies)
            for t in tasks:
                key=t.job; job=REGISTRY[key]; started=time.monotonic()
                status, reason = t.status, t.reason
                result = None; bundle = None
                if any(d not in cache or not accepts_dependency(key,d,effective.get(d)) for d in job.dependencies):
                    status, reason = 'BLOCKED', 'DEPENDENCY_NOT_READY'
                elif t.fingerprint is not None and status in ('UP_TO_DATE','UNAVAILABLE'):
                    # Even a diagnostic-only result is a real published checkpoint.
                    try:
                        bundle = checkpoints.inspect(data,comp,key,t.fingerprint,db.get(comp,key),files=files)
                        if counts[key]:
                            result = checkpoints.load(bundle)
                        status = 'UP_TO_DATE' if bundle[1]['status']=='COMPLETE' else 'UNAVAILABLE'
                        reason = 'VERIFIED_CHECKPOINT' if status=='UP_TO_DATE' else 'VERIFIED_UNAVAILABLE_CHECKPOINT'
                        effective[key] = bundle[1]['status']
                    except Exception as exc:
                        status, reason = 'STALE', 'CHECKPOINT_NOT_REUSABLE: '+str(exc)
                        result=None; bundle=None
                if t.fingerprint is not None and (status in ('PENDING','STALE') or (status=='FAILED' and (retry_failed or key in recovered or db.get(comp,key).detail=='INTERRUPTED_ATTEMPT'))):
                    attempt = db.start(comp,key,t.fingerprint)
                    try:
                        result = compute(data,comp,key,{d:cache[d] for d in job.dependencies}, **({'allow_selective':True} if key == 'rapm' and allow_selective else {}))
                        # Recheck source identity before publication. Shared file-digest
                        # cache avoids rereading unchanged source bytes for every job.
                        fresh = build_plan(data,[comp],[key],execution=True,files=files)[-1]
                        if fresh.fingerprint != t.fingerprint:
                            raise ValueError('INPUTS_CHANGED_DURING_EXECUTION')
                        receipt, sha = checkpoints.publish(data,result,t.fingerprint,attempt)
                        # Catch changes during serialization as well. Orphan bundle is harmless.
                        fresh = build_plan(data,[comp],[key],execution=True,files=files)[-1]
                        if fresh.fingerprint != t.fingerprint:
                            raise ValueError('INPUTS_CHANGED_DURING_PUBLICATION')
                        db.finish(comp,key,attempt,result.status,detail=result.reason,receipt_path=receipt,receipt_sha256=sha)
                        status, reason = result.status,result.reason
                        effective[key] = result.status
                    except Exception as exc:
                        status, reason = 'FAILED',f'{type(exc).__name__}: {exc}'
                        db.finish(comp,key,attempt,'FAILED',detail=reason)
                        result=None
                    # KeyboardInterrupt/SystemExit intentionally leave RUNNING for recovery.
                if result is not None and counts[key] and effective.get(key) in ('COMPLETE','UNAVAILABLE'):
                    cache[key]=result
                statuses[key]=status; all_statuses[(comp,key)]=status
                rows = (sum(len(f) for f in result.frames.values()) if result is not None else
                        sum(m['rows'] for m in bundle[1]['tables'].values()) if bundle is not None else None)
                print(f'{comp} {key}: {status} | {reason} | {time.monotonic()-started:.2f}s'+(f' | {rows} rows' if rows is not None else ''),flush=True)
                for d in job.dependencies:
                    counts[d]-=1
                    if not counts[d]: cache.pop(d,None)
            print(f'COMPETITION {comp} | {dict(Counter(statuses.values()))}',flush=True)
    print(f'MATERIALIZATION | {dict(Counter(all_statuses.values()))}',flush=True)
    return all_statuses


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir',type=Path,default=Path('data'))
    scope=p.add_mutually_exclusive_group(required=True)
    scope.add_argument('--competition',type=int,action='append')
    scope.add_argument('--all',action='store_true',help='Explicitly run all discovered competitions')
    p.add_argument('--jobs',nargs='+',help='Default: all routine batch jobs')
    p.add_argument('--allow-selective',action='store_true',help='Explicitly enable competition RAPM with --jobs rapm and --competition')
    p.add_argument('--force',action='store_true',help='Recompute selected jobs and required dependencies')
    p.add_argument('--retry-failed',action='store_true',help='Retry previous failures with unchanged fingerprints')
    a=p.parse_args()
    if a.allow_selective and (a.all or a.jobs != ['rapm']): p.error('--allow-selective requires --jobs rapm and explicit competitions')
    try:
        import pyarrow  # fail before creating output if runtime dependency is missing
        statuses=run(a.data_dir,discover(a.data_dir) if a.all else a.competition,a.jobs,force=a.force,retry_failed=a.retry_failed,allow_selective=a.allow_selective)
    except (ImportError,ValueError,OSError,sqlite3.Error) as exc:
        p.error(str(exc))
    return int(any(s in ('FAILED','BLOCKED','RUNNING') for s in statuses.values()))


if __name__=='__main__':
    raise SystemExit(main())
