"""Bounded, resumable benchmark of the existing routine executor (Part 4.7A).

Inventory counts file presence, not quality. Run only explicitly saved pilot IDs;
no force, no reconstruction, no network, no RAPM. Reports live outside checkpoints.
"""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from importlib.metadata import version, PackageNotFoundError
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time

from ..fingerprints import completed_games, engine_identity, FileDigests
from ..planner import discover, state_path
from ..registry import plan as job_plan
from ..state import State

VERSION = 1
MAX_PILOTS = 8
JOBS = tuple(j.key for j in job_plan(None))
SNAPSHOT = Path('analytics/reconstruction/partial/parquet/competitions')


def utc():
    return datetime.now(timezone.utc).isoformat()


def inventory(data):
    data = Path(data).resolve()
    result = []
    with State(state_path(data), readonly=True) as db:
        for comp in discover(data):
            row = dict(competition_id=comp, completed_games=0, box_team_files=0,
                       box_player_files=0, paired_box_files=0, pbp_files=0,
                       snapshot_games=0, snapshot_status='NOT_FOUND',
                       snapshot_status_counts={}, possession_rows=0, stint_rows=0,
                       attempts=sum(db.get(comp, j) is not None for j in JOBS), error=None)
            try:
                games = completed_games(data/'metadata'/str(comp)/'schedule.csv')
                row['completed_games'] = len(games)
                for g in games:
                    root = data/'processed'/str(comp)/str(g)
                    teams = (root/'box_teams.csv').is_file()
                    players = (root/'box_players.csv').is_file()
                    row['box_team_files'] += teams
                    row['box_player_files'] += players
                    row['paired_box_files'] += teams and players
                    row['pbp_files'] += (root/'pbp.csv').is_file()
                path = data/SNAPSHOT/str(comp)/'manifest.json'
                if path.is_file():
                    row['snapshot_status'] = 'INVALID'
                    m = json.loads(path.read_text(encoding='utf-8'))
                    if (m['competition_id'] != comp or m['schema_version'] != '1.0' or
                            m['format'] != 'parquet' or not isinstance(m['game_ids'], list)):
                        raise ValueError('Snapshot identity mismatch')
                    counts = m['status_counts']
                    if (not isinstance(counts, dict) or any(type(n) is not int or n < 0 for n in counts.values())
                            or sum(counts.values()) != len(m['game_ids'])):
                        raise ValueError('Invalid snapshot status counts')
                    for field, table in [('possession_rows','possessions'), ('stint_rows','stints')]:
                        n = m['tables'].get(table, {}).get('rows', 0)
                        if type(n) is not int or n < 0:
                            raise ValueError('Invalid snapshot row count')
                        row[field] = n
                    row.update(snapshot_status='MANIFEST_ONLY', snapshot_games=len(m['game_ids']),
                               snapshot_status_counts=counts)
                elif path.parent.exists():
                    row['snapshot_status'] = 'INVALID'
                    raise ValueError('Snapshot directory without manifest')
            except (OSError, ValueError, TypeError, KeyError) as exc:
                row['error'] = str(exc)
            row['stratum'] = classify(row)
            result.append(row)
    return result


def classify(row):
    if row['error']:
        return 'INVALID'
    if not row['completed_games']:
        return 'NO_COMPLETED_GAMES'
    if row['snapshot_status'] == 'MANIFEST_ONLY':
        if row['possession_rows'] or row['stint_rows']:
            return 'EVENT_SNAPSHOT'
        return 'EMPTY_EVENT_SNAPSHOT'
    if row['box_team_files'] or row['box_player_files']:
        return 'BOX_WITHOUT_SNAPSHOT'
    return 'NO_BOX_OR_SNAPSHOT'


def workload(row):
    return (max(row['paired_box_files'], row['snapshot_games'], row['pbp_files']),
            row['possession_rows']+row['stint_rows'], row['completed_games'], row['competition_id'])


def select(rows):
    """Cold pilots only; deterministic quantiles within workload strata."""
    picked = []
    for stratum, quantiles in [('EVENT_SNAPSHOT', (0.15, 0.50, 0.85, 0.95)),
                               ('EMPTY_EVENT_SNAPSHOT', (0.50,)),
                               ('BOX_WITHOUT_SNAPSHOT', (0.25, 0.85)),
                               ('NO_BOX_OR_SNAPSHOT', (0.50,))]:
        group = sorted((r for r in rows if r['stratum']==stratum and not r['attempts']), key=workload)
        seen = set()
        for q in quantiles:
            if not group: break
            row = group[round(q*(len(group)-1))]
            cid = row['competition_id']
            if cid not in seen:
                picked.append(dict(competition_id=cid, stratum=stratum, quantile=q))
                seen.add(cid)
    return picked


def environment(data):
    import psutil
    libraries = {}
    for name in ('pandas','numpy','pyarrow','scipy','scikit-learn','duckdb','psutil'):
        try: libraries[name] = version(name)
        except PackageNotFoundError: libraries[name] = None
    mem = psutil.virtual_memory()
    disk = shutil.disk_usage(data)
    return dict(python=sys.version.split()[0], platform=platform.platform(),
                cpu_logical=os.cpu_count(), ram_bytes=mem.total, available_ram_bytes=mem.available,
                disk_free_bytes=disk.free, libraries=libraries,
                thread_environment={k:os.environ.get(k) for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS')},
                engine_identity=engine_identity(FileDigests()))


def make_plan(data, ids=None):
    rows = inventory(data)
    if ids is None:
        pilots = select(rows)
    else:
        if not ids or len(ids)>MAX_PILOTS or len(set(ids))!=len(ids) or any(type(c) is not int or c<=0 for c in ids):
            raise ValueError('Specify 1 to 8 distinct positive competition IDs')
        index = {r['competition_id']:r for r in rows}
        if any(c not in index or index[c]['error'] for c in ids):
            raise ValueError('Unknown or invalid competition')
        pilots = [dict(competition_id=c,stratum=index[c]['stratum'],quantile=None) for c in ids]
    return dict(schema_version=VERSION, created_utc=utc(), jobs=list(JOBS),
                engine_identity=engine_identity(FileDigests()), inventory=rows,
                summary=dict(Counter(r['stratum'] for r in rows)), pilots=pilots)


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name+'.tmp')
    with temp.open('w', encoding='utf-8') as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.flush(); os.fsync(f.fileno())
    os.replace(temp,path)


def load_plan(path):
    obj = json.loads(Path(path).read_text(encoding='utf-8'))
    if obj.get('schema_version')!=VERSION or obj.get('jobs')!=list(JOBS):
        raise ValueError('Benchmark plan schema/job mismatch')
    ids = [r['competition_id'] for r in obj['pilots']]
    if not ids or len(ids)>MAX_PILOTS or len(set(ids))!=len(ids) or any(type(c) is not int or c<=0 for c in ids):
        raise ValueError('Plan must contain 1 to 8 distinct positive IDs')
    return obj, ids


LINE = re.compile(r'^(\d+) (\w+): (\w+) \| (.*?) \| ([0-9.]+)s(?: \| (\d+) rows)?$')


def parse_jobs(lines, comp):
    result = []
    seen = set()
    for line in lines:
        match = LINE.fullmatch(line.strip())
        if match and int(match[1])==comp and match[2] in JOBS:
            if match[2] in seen:
                raise ValueError('Duplicate executor job log')
            seen.add(match[2])
            result.append(dict(job=match[2],status=match[3],reason=match[4],
                               seconds=float(match[5]),rows=int(match[6]) if match[6] else None))
    return result


def bytes_in(path):
    return sum(p.stat().st_size for p in Path(path).rglob('*') if p.is_file())


def process_tree_memory(proc):
    """Return sampled aggregate RSS and largest individual peak working set.

    On Windows a venv python.exe may be a small launcher with a real Python
    subprocess. RSS of the launcher alone is not the analytics memory usage.
    Summing RSS may count shared pages more than once; this is a sizing proxy.
    """
    import psutil
    processes = [proc]
    try:
        processes.extend(proc.children(recursive=True))
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    rss_total = 0; peak_single = 0; seen = set(); count = 0
    for p in processes:
        if p.pid in seen:
            continue
        seen.add(p.pid)
        try:
            m = p.memory_info()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        rss_total += m.rss
        peak_single = max(peak_single, m.rss, getattr(m, 'peak_wset', 0))
        count += 1
    return (rss_total, peak_single, count) if count else (None, None, 0)


def run_child(command, log, *, interval=0.2):
    """Sample the whole child process tree, including venv launchers.

    Sampled aggregate RSS can miss short spikes and double count shared pages;
    it is not an exact measurement of required VM memory. The largest observed
    individual working-set peak is also retained where the OS provides it.
    """
    import psutil
    if interval <= 0:
        raise ValueError('Sampling interval must be positive')
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    started=time.monotonic(); peak=None; single_peak=None; min_available=None
    samples=0; max_processes=0
    with Path(log).open('w', encoding='utf-8', buffering=1) as output:
        child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding='utf-8', errors='replace', env=env)
        def drain():
            for line in child.stdout:
                output.write(line)
                try: print(line.rstrip(),flush=True)
                except UnicodeEncodeError: pass
        reader=threading.Thread(target=drain, daemon=True); reader.start()
        try:
            proc=psutil.Process(child.pid)
            while child.poll() is None:
                rss, single, count = process_tree_memory(proc)
                if count:
                    samples += 1
                    max_processes = max(max_processes, count)
                    peak = rss if peak is None else max(peak, rss)
                    single_peak = single if single_peak is None else max(single_peak, single)
                a=psutil.virtual_memory().available
                min_available=a if min_available is None else min(min_available,a)
                time.sleep(interval)
        except psutil.NoSuchProcess:
            pass
        except BaseException:
            # Stop descendants as well as a possible Windows launcher. The
            # executor's OS lock and durable checkpoints handle interruption.
            if child.poll() is None:
                try: descendants=psutil.Process(child.pid).children(recursive=True)
                except (psutil.NoSuchProcess, psutil.AccessDenied): descendants=[]
                for p in reversed(descendants):
                    try: p.terminate()
                    except (psutil.NoSuchProcess, psutil.AccessDenied): pass
                child.terminate()
                _, alive = psutil.wait_procs(descendants, timeout=3)
                for p in alive:
                    try: p.kill()
                    except (psutil.NoSuchProcess, psutil.AccessDenied): pass
            raise
        finally:
            child.wait(); reader.join(); child.stdout.close()
    return dict(exit_code=child.returncode, wall_seconds=round(time.monotonic()-started,3),
                peak_process_rss_bytes=max(x for x in (peak,single_peak) if x is not None)
                    if peak is not None else None,
                peak_process_tree_rss_bytes=peak,
                peak_single_process_rss_bytes=single_peak,
                memory_measurement='PROCESS_TREE_V2', memory_samples=samples,
                max_sampled_processes=max_processes,
                min_system_available_ram_bytes=min_available)


def run(data, plan_path, report_dir, *, retry_failed=False):
    data=Path(data).resolve(); report_dir=Path(report_dir).resolve()
    obj, ids=load_plan(plan_path)
    env=environment(data)
    if obj['engine_identity']!=env['engine_identity']:
        raise ValueError('Engine changed since benchmark planning; create a new plan')
    if set(ids)-set(discover(data)):
        raise ValueError('Benchmark competitions missing from local schedules')
    # Do not silently overwrite previous benchmark timings.
    report_dir.mkdir(parents=True,exist_ok=False)
    report=dict(schema_version=VERSION,started_utc=utc(),environment=env,
                plan=str(Path(plan_path).resolve()),pilots=ids,results=[],complete=False)
    target=report_dir/'benchmark.json'; write_json(target,report)
    for comp in ids:
        print(f'BENCHMARK {comp} | {ids.index(comp)+1}/{len(ids)}',flush=True)
        root=data/'materialized'/'competitions'/str(comp)
        before=bytes_in(root)
        log=report_dir/f'{comp}.log'
        command=[sys.executable,'-m','analytics.materialization.executor','--data-dir',str(data),'--competition',str(comp)]
        if retry_failed: command.append('--retry-failed')
        result=run_child(command,log)
        rows=parse_jobs(log.read_text(encoding='utf-8').splitlines(),comp)
        after=bytes_in(root)
        result.update(competition_id=comp,log=log.name,bytes_before=before,bytes_after=after,
                      bytes_added=after-before,jobs=rows,job_counts=dict(Counter(r['status'] for r in rows)),
                      all_jobs_reported=len(rows)==len(JOBS))
        report['results'].append(result); write_json(target,report)
        print(f"BENCHMARK RESULT {comp} | {result['wall_seconds']}s | {result['job_counts']} | RSS={result['peak_process_rss_bytes']} bytes | added={result['bytes_added']} bytes",flush=True)
        # Missing results generally indicate process failure/OOM, not a data-quality exclusion.
        if not result['all_jobs_reported']:
            print('Stopping pilot: executor did not report all jobs. See log.',flush=True)
            return report
    report['complete']=True; report['finished_utc']=utc(); write_json(target,report)
    return report
