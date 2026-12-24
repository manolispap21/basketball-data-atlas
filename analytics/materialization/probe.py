"""Explicit in-memory materialization pilot for one competition. No data writes."""
import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from .planner import build_plan
from .registry import REGISTRY
from .adapters import compute, accepts_dependency


def probe(data, comp, keys):
    # Ignore persistent execution state: this diagnostic neither reads nor updates it.
    with TemporaryDirectory() as tmp:
        tasks = build_plan(data, [comp], keys, state=Path(tmp)/'unused.sqlite3')
    if any(REGISTRY[t.job].strategy != 'batch' for t in tasks):
        raise ValueError('Probe supports routine batch jobs only')
    cache = {}; statuses = {}; counts = Counter(d for t in tasks for d in REGISTRY[t.job].dependencies)
    for t in tasks:
        job = REGISTRY[t.job]
        if t.status != 'PENDING':
            status, reason = t.status, t.reason
        elif any(d not in cache or not accepts_dependency(t.job, d, statuses[d]) for d in job.dependencies):
            status, reason = 'BLOCKED', 'DEPENDENCY_NOT_READY'
        else:
            try:
                result = compute(data, comp, t.job, {d:cache[d] for d in job.dependencies})
                status, reason = result.status, result.reason
                if counts[t.job] and status in ('COMPLETE','UNAVAILABLE'):
                    cache[t.job] = result
                for name, frame in result.frames.items():
                    print(f'  {name}: {len(frame)} rows', flush=True)
                del result
            except Exception as exc:
                status, reason = 'FAILED', f'{type(exc).__name__}: {exc}'
        statuses[t.job] = status
        print(f'{comp} {t.job}: {status} | {reason}', flush=True)
        for d in job.dependencies:
            counts[d] -= 1
            if not counts[d]: cache.pop(d, None)
    print(f'IN-MEMORY PROBE | {dict(Counter(statuses.values()))} | no outputs published', flush=True)
    return statuses


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir', type=Path, default=Path('data'))
    p.add_argument('--competition', type=int, required=True)
    p.add_argument('--jobs', nargs='+', required=True)
    a = p.parse_args()
    try:
        statuses = probe(a.data_dir, a.competition, a.jobs)
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    return int('FAILED' in statuses.values() or 'BLOCKED' in statuses.values())


if __name__ == '__main__':
    raise SystemExit(main())
