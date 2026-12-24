"""Date-scoped discovery and updates via the existing collector and engine.

A single workflow owns the dataset workflow lock. A new global catalog is
published only after all selected competition updates finish successfully.
"""
from pathlib import Path
import csv
import time
import traceback
from .services.update_workflows import Request, require
from analytics.materialization.executor import writer_lock
from analytics.materialization.planner import discover, state_path
from analytics.rapm_inventory import dates, load_schedule
from collectors.raw_storage import raw_path
from reconstruction.pipeline import INPUT_NAMES

MAX_COMPETITIONS = 150


def local_candidates(data, start, end, progress, known_remote=()):
    """Include known editions spanning the requested dates (ongoing seasons too)."""
    candidates = set()
    if not (data / 'metadata').is_dir():
        return candidates
    for comp in discover(data):
        progress.check_stop()
        if comp in known_remote:
            continue
        try:
            frame = load_schedule(data/'metadata'/str(comp)/'schedule.csv', comp)
            d, _ = dates(frame)
            valid = d.dropna()
            if not len(valid):
                progress.warn(f'Competition {comp}: local schedule has no usable dates.')
            if len(valid) and valid.min() <= end and valid.max() >= start:
                candidates.add(comp)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            progress.warn(f'Competition {comp}: local schedule could not be scoped: {exc}')
    return candidates


def active_targets(data, known, progress):
    """Include known editions marked active at the previous catalog collection.

    This covers a cached schedule which ended before the requested date but was
    part of an ongoing edition. Never add an ID absent from the known set.
    """
    path=data/'metadata'/'target_competitions.csv'
    if not path.is_file():
        return set()
    try:
        with path.open(encoding='utf-8-sig',newline='') as f:
            reader=csv.DictReader(f)
            if not {'competition_id','status'} <= set(reader.fieldnames or ()):
                raise ValueError('missing competition_id/status columns')
            return {int(row['competition_id']) for row in reader
                    if str(row.get('status','')).strip().casefold()=='in progress'
                    and str(row.get('competition_id','')).isascii()
                    and str(row.get('competition_id','')).isdigit()
                    and int(row['competition_id']) in known}
    except (OSError,ValueError,csv.Error) as exc:
        progress.warn(f'Could not read previous active competition list: {exc}')
        return set()


def games_in_range(data, comp, start, end, progress, completed_games):
    frame=load_schedule(data/'metadata'/str(comp)/'schedule.csv', comp)
    # 3x3 and other explicitly different disciplines do not use the 5v5
    # reconstruction/analytics rules. The schedule can still be indexed.
    if 'competition_discipline' in frame:
        disciplines=set(frame['competition_discipline'].dropna().str.strip().str.casefold()) - {''}
        if disciplines and disciplines != {'basketball'}:
            progress.warn(f'Competition {comp}: unsupported or mixed discipline {sorted(disciplines)}; no game collection or analytics.')
            return ()
    d, fallback=dates(frame)
    eligible=set(completed_games(data,comp))
    complete_mask=frame.game_id.isin(eligible)
    if (complete_mask & d.isna()).any():
        raise ValueError(f'Competition {comp}: completed games without a usable date; cannot establish update scope.')
    within=complete_mask & d.ge(start) & d.le(end)
    if (within & fallback).any():
        progress.warn(f'Competition {comp}: using local date for some games with missing UTC date.')
    outside=frame.loc[complete_mask & d.lt(start),'game_id']
    missing=[]
    for gid in outside:
        folder=data/'processed'/str(comp)/str(int(gid))
        if not raw_path(data/'raw'/str(comp)/str(int(gid))).is_file() or not all((folder/(n+'.csv')).is_file() for n in INPUT_NAMES):
            missing.append(int(gid))
    if missing and within.any():
        progress.warn(f'Competition {comp}: {len(missing)} earlier completed game(s) lack local inputs; outside date scope. Use a wider date range for full coverage.')
    return tuple(sorted(int(g) for g in frame.loc[within,'game_id']))


def update_range(data, req, progress, *, collect_games, completed_games, run_stage, stop_exception):
    from config import REQUEST_DELAY
    from collectors.competitions import discover_competitions
    from collectors.schedules import get_schedule
    import pyarrow  # fail before collecting if required analytics runtime is absent
    data=Path(data).resolve()
    require(state_path(data).is_file(),'No initialized materialization state.')
    start,end=req.start_date,req.end_date
    progress.write(message=f'Checking competitions for {start} through {end} ({req.date_scope}).',date_phase='discovery')
    progress.check_stop()
    # Freeze the local schedule allowlist before any network request. Discovery
    # may report new IDs, but existing mode must never refresh or collect them.
    known=set(discover(data)) if (data/'metadata').is_dir() else set()
    if req.date_scope=='existing':
        require(bool(known),'No locally known competition schedules to update.')
    remote=set(discover_competitions(start,end))
    time.sleep(REQUEST_DELAY)
    require(all(type(c) is int and 0<c<=2**31-1 for c in remote),'Invalid discovered competition ID.')
    ignored=remote-known if req.date_scope=='existing' else set()
    remote=remote-ignored
    # Both scopes retain known active editions with stale cached schedules.
    # Including newly discovered competitions must extend, not narrow, the
    # existing-competition scope.
    relevant=remote | local_candidates(data,start,end,progress,remote) | active_targets(data,known,progress)
    if req.date_scope=='existing':
        relevant &= known
        require(relevant<=known,'Competition outside existing scope.')
    candidates=sorted(relevant)
    require(len(candidates)<=MAX_COMPETITIONS,f'More than {MAX_COMPETITIONS} candidate competitions; choose a shorter range.')
    print(f'Date range {start} to {end}; scope={req.date_scope}; known={len(known)}; ignored new IDs={sorted(ignored)}; candidates: {candidates}',flush=True)
    progress.write(competition_known=len(known),competition_new_ignored=len(ignored))
    progress.write(competition_total=len(candidates),competition_done=0,current_competition=None,date_phase='schedule')
    failures=[]; updated=0
    for i,comp in enumerate(candidates,1):
        progress.check_stop()
        progress.write(current_competition=comp,date_phase='schedule',game_done=0,game_total=0,message=f'Competition {i}/{len(candidates)}: {comp} — refreshing schedule.')
        print(f'\n=== Competition {i}/{len(candidates)}: {comp} ===',flush=True)
        try:
            single=Request('update',comp,retry_failed=req.retry_failed)
            with writer_lock(data):
                try:
                    get_schedule(comp,overwrite=True)
                finally:
                    time.sleep(REQUEST_DELAY)
                games=games_in_range(data,comp,start,end,progress,completed_games)
                if games:
                    progress.check_stop()
                    progress.write(date_phase='collection',message=f'Competition {comp}: {len(games)} completed games in range.')
                    collect_games(data,single,'collect',progress,game_ids=games)
            if not games:
                print(f'Competition {comp}: no completed games in requested range.',flush=True)
            else:
                # The engine requires a full-competition snapshot, not a date-only
                # or per-game snapshot. Rebuild only qualifying editions, including
                # cached games, so a failed/interrupted previous run can be retried.
                for stage in ('reconstruct','analytics'):
                    progress.check_stop()
                    progress.write(date_phase=stage,message=f'Competition {comp}: {stage}.')
                    run_stage(data,single,stage,progress)
                updated+=1
        except stop_exception:
            raise
        except Exception as exc:
            failures.append(comp)
            traceback.print_exc()
            progress.warn(f'Competition {comp} update failed: {type(exc).__name__}: {exc}')
        progress.write(competition_done=i,competition_updated=updated,competition_failed=len(failures))
    progress.check_stop()
    progress.write(current_competition=None,date_phase=None,game_done=0,game_total=0)
    if failures:
        raise ValueError(f'{len(failures)} competition(s) failed: {failures}. Successful writes retained; catalog not republished. Retry the date update.')
    if not updated:
        print('No completed games in date range; no competition analytics rebuilt.',flush=True)
    print(f'Updated {updated} competition(s); now rebuilding the global catalog.',flush=True)
