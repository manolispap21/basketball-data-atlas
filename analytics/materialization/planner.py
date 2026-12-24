"""Read-only competition materialization planner (Part 4.2A)."""
import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sqlite3

from .fingerprints import CompetitionSources, FileDigests, digest, engine_identity
from .registry import VERSION, plan
from .compatibility import compatible_engine
from .state import State


@dataclass(frozen=True)
class Task:
    competition_id: int
    job: str
    status: str
    reason: str
    fingerprint: str | None
    completed_games: int
    previous_good: bool = False


def discover(data):
    root = Path(data)/'metadata'
    if not root.is_dir():
        raise ValueError(f'Metadata directory not found: {root}')
    return sorted(int(p.name) for p in root.iterdir()
                  if p.is_dir() and p.name.isascii() and p.name.isdigit()
                  and str(int(p.name)) == p.name and int(p.name) > 0
                  and (p/'schedule.csv').is_file())


def state_path(data):
    return Path(data)/'materialized'/'catalog'/'jobs.sqlite3'


def build_plan(data, competitions=None, keys=None, *, state=None, force=False, execution=False, files=None):
    data = Path(data).resolve()
    jobs = plan(keys)
    if any(j.scope != 'competition' or j.strategy == 'on_demand' for j in jobs):
        raise ValueError('Planner accepts competition jobs only; cohort/query jobs require explicit scopes')
    comps = discover(data) if competitions is None else sorted(set(competitions))
    if any(type(c) is not int or c <= 0 for c in comps):
        raise ValueError('Competition IDs must be positive integers')
    files = files if files is not None else FileDigests()
    engine = engine_identity(files)
    result = []
    with State(state or state_path(data), readonly=True) as db:
        for comp in comps:
            src = CompetitionSources(data, comp, files)
            tasks = {}
            for job in jobs:
                rec = db.get(comp, job.key)
                prior = bool(rec and rec.good_fingerprint)
                fp, n = None, 0
                try:
                    schedule_hash, games = src.schedule_inputs()
                    n = len(games)
                    # The executor may retry a failed dependency, or consume a published
                    # diagnostic-only players_box result for full opponent analytics.
                    bad = [d for d in job.dependencies if tasks[d].fingerprint is None or
                           (not execution and tasks[d].status in ('UNAVAILABLE', 'BLOCKED', 'RUNNING', 'FAILED')
                            and not (job.key == 'opponents' and d == 'players_box' and tasks[d].status == 'UNAVAILABLE'))]
                    if bad:
                        status, reason = 'BLOCKED', 'DEPENDENCY_NOT_READY: '+','.join(bad)
                    elif schedule_hash is None:
                        status, reason = 'UNAVAILABLE', 'NO_SCHEDULE'
                    elif not games:
                        status, reason = 'UNAVAILABLE', 'NO_COMPLETED_GAMES'
                    else:
                        processed = src.processed(job.processed, games)
                        snapshot = src.snapshot(job.snapshot) if job.snapshot else None
                        if job.snapshot and snapshot is None:
                            status, reason = 'UNAVAILABLE', 'NO_PUBLISHED_RECONSTRUCTION_SNAPSHOT'
                        elif 'box_teams' in processed and not any(processed['box_teams'].values()):
                            status, reason = 'UNAVAILABLE', 'NO_TEAM_BOX_FILES'
                        else:
                            fp = digest({'registry': VERSION, 'engine': compatible_engine(engine, job.key), 'job': asdict(job),
                                         'competition': comp, 'schedule': schedule_hash,
                                         'processed': processed, 'snapshot': snapshot,
                                         'dependencies': {d: tasks[d].fingerprint for d in job.dependencies}})
                            receipt_ok = False
                            if prior and rec.receipt_path and rec.good_fingerprint == fp:
                                receipt = Path(rec.receipt_path)
                                if not receipt.is_absolute():
                                    receipt = data/receipt
                                receipt_ok = files.file(receipt) == rec.receipt_sha256
                            # A force rebuild never bypasses a live attempt. The executor will
                            # perform output integrity checks before treating any receipt as reusable.
                            if rec and rec.status == 'RUNNING':
                                status, reason = 'RUNNING', 'ACTIVE_OR_INTERRUPTED_ATTEMPT'
                            elif force:
                                status, reason = 'PENDING', 'FORCED'
                            elif rec and rec.status == 'COMPLETE' and prior and receipt_ok:
                                status, reason = 'UP_TO_DATE', 'MATCHING_FINGERPRINT_AND_RECEIPT'
                            elif rec and rec.status == 'UNAVAILABLE' and rec.fingerprint == fp:
                                status, reason = 'UNAVAILABLE', 'PREVIOUS_ENGINE_UNAVAILABLE: '+rec.detail
                            elif rec and rec.status == 'FAILED' and rec.fingerprint == fp:
                                status, reason = 'FAILED', 'PREVIOUS_ATTEMPT_FAILED: '+rec.detail
                            elif prior or rec:
                                status, reason = 'STALE', 'INPUTS_CHANGED_OR_RECEIPT_MISSING'
                            else:
                                status, reason = 'PENDING', 'NOT_MATERIALIZED'
                except (OSError, ValueError, UnicodeError) as exc:
                    status, reason = 'BLOCKED', f'SOURCE_ERROR: {exc}'
                task = Task(comp, job.key, status, reason, fp, n, prior)
                tasks[job.key] = task
                result.append(task)
    return tuple(result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir', type=Path, default=Path('data'))
    p.add_argument('--competition', type=int, action='append', help='Repeat for multiple IDs; omit for all schedules')
    p.add_argument('--jobs', nargs='+', help='Default: routine batch jobs, including required dependencies')
    p.add_argument('--state', type=Path, help='Override state DB path (read-only)')
    p.add_argument('--force', action='store_true', help='Plan recomputation, without executing')
    p.add_argument('--json', action='store_true')
    p.add_argument('--summary', action='store_true', help='Only aggregate counts in text output')
    a = p.parse_args()
    try:
        tasks = build_plan(a.data_dir, a.competition, a.jobs, state=a.state, force=a.force)
    except (ValueError, OSError, sqlite3.Error) as exc:
        p.error(str(exc))
    counts = dict(Counter(t.status for t in tasks))
    if a.json:
        print(json.dumps({'dry_run': True, 'counts': counts, 'tasks': [asdict(t) for t in tasks]}, indent=2))
    else:
        if not a.summary:
            for t in tasks:
                print(f'{t.competition_id:9} {t.job:23} {t.status:12} {t.reason}')
        print(f'DRY RUN | competitions={len({t.competition_id for t in tasks})} | jobs={len(tasks)} | {counts}')


if __name__ == '__main__':
    main()
