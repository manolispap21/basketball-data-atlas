"""Local subprocess for explicit dashboard updates; existing engine APIs only."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import traceback
from .services.update_workflows import (Request, root, run_folder, read_status, save_status, exclusive, now, require, COLLECTOR, MAX_GAMES, START_GRACE)
from .config import DEFAULT_DATA_DIR
from analytics.materialization.executor import writer_lock
from reconstruction.pipeline import INPUT_NAMES


class StopRequested(Exception): pass


class Progress:
    def __init__(self,folder,status):self.folder=folder;self.status=status
    def write(self,**changes):
        self.status.update(changes,updated=now());save_status(self.folder,self.status)
    def check_stop(self):
        if (self.folder/'stop.request').exists():raise StopRequested('Stopped at a safe boundary; completed writes retained.')
    def warn(self,message):
        print('WARNING:',message,flush=True)
        self.status['warnings']=(self.status['warnings']+[str(message)[:500]])[-20:]
        self.write()


def completed(data,comp):
    from analytics.materialization.fingerprints import completed_games
    import pandas as pd
    path=data/'metadata'/str(comp)/'schedule.csv'
    games=completed_games(path)
    # Match the collection API's requirement for two known scores, not just status.
    frame=pd.read_csv(path)
    eligible=tuple(sorted(int(g) for g in frame.loc[frame.status_code.isin(["VALID","CLOS"]) & frame.team_a_score.notna() & frame.team_b_score.notna(),"game_id"]))
    require(set(eligible)<=set(games),'Schedule eligibility mismatch.')
    require(len(eligible)<=MAX_GAMES,'Too many completed games; no partial collection.')
    return eligible


def collect(data,req,stage,progress,*,game_ids=None):
    from collectors.games import download_game
    from collectors.raw_storage import raw_path
    from processing.parsers import process_game
    games=completed(data,req.competition)
    if game_ids is not None:
        require(stage=='collect' and set(game_ids)<=set(games),'Selected games are not completed in the current schedule.')
        games=tuple(sorted(set(game_ids)))
    if stage=='refresh_game':
        require(req.game in games,'Game is not a completed game in the local schedule. Refresh schedule first.')
        games=(req.game,)
    progress.write(game_total=len(games),game_done=0)
    errors=[];skipped=0
    for i,g in enumerate(games,1):
        progress.check_stop();comp=req.competition
        raw=raw_path(data/'raw'/str(comp)/str(g));folder=data/'processed'/str(comp)/str(g)
        complete=all((folder/(n+'.csv')).is_file() for n in INPUT_NAMES)
        print(f'[{i}/{len(games)}] Game {g}',flush=True)
        try:
            if stage=='collect' and raw.is_file() and complete:
                skipped+=1;print('Existing raw and processed files; not refreshed.',flush=True)
            else:
                if stage=='reprocess':
                    if not raw.is_file():raise ValueError('Missing local raw file')
                else:download_game(comp,g,overwrite=stage=='refresh_game')
                tables=process_game(comp,g)
                if any(t.empty for t in tables.values()):progress.warn(f'Game {g}: one or more processed tables are empty; historical data may be unavailable.')
        except Exception as exc:
            errors.append(g);print(f'ERROR game {g}: {type(exc).__name__}: {exc}',flush=True);traceback.print_exc()
        progress.write(game_done=i,message=f'Games examined: {i}/{len(games)}; skipped {skipped}; errors {len(errors)}.')
    if errors:raise ValueError(f'{len(errors)} game(s) failed; downstream stages not started. See log.')
    if not games:progress.warn('No completed games with scores in schedule.')


def initialize_dataset(data,req):
    """Only explicit import/discovery can create an absent job database."""
    from analytics.materialization.planner import state_path
    from analytics.materialization.state import State
    if not req.can_initialize:
        return
    import pyarrow  # verify runtime before any import requests
    with writer_lock(data):
        state=state_path(data)
        if state.is_file():
            return
        # A missing state database alongside published materialization is a
        # recovery problem, not an empty installation. Never reset that state.
        existing=any(p.is_file() and p!=state.parent/'executor.lock'
                     for p in (data/'materialized').rglob('*'))
        require(not existing,'Materialized files exist without a job state database. Restore the existing state before importing.')
        with State(state):
            pass
        print('Initialized local materialization state.',flush=True)


def validate_import_schedule(frame,comp):
    if 'competition_discipline' in frame:
        disciplines=set(frame['competition_discipline'].dropna().astype(str).str.strip().str.casefold())-{''}
        require(not disciplines or disciplines=={'basketball'},'Import supports standard 5v5 basketball only.')
    if 'competition_competition_id' in frame:
        import pandas as pd
        ids=pd.to_numeric(frame['competition_competition_id'].dropna(),errors='raise')
        require(ids.eq(comp).all(),'Schedule competition ID does not match the requested ID.')


def execute_stage(data,req,stage,progress):
    comp=req.competition
    if stage=='date_update':
        require(data==DEFAULT_DATA_DIR.resolve(),'Collection and processing require default data directory.')
        from .date_update import update_range
        update_range(data,req,progress,collect_games=collect,completed_games=completed,run_stage=execute_stage,stop_exception=StopRequested)
    elif stage in COLLECTOR:
        require(data==DEFAULT_DATA_DIR.resolve(),'Collection and processing require default data directory.')
        with writer_lock(data):
            if stage=='schedule':
                from collectors.schedules import get_schedule
                old_path=data/'metadata'/str(comp)/'schedule.csv'
                old=None
                if old_path.is_file():
                    try:old=set(completed(data,comp))
                    except (ValueError,OSError,KeyError) as exc:progress.warn(f'Previous schedule could not be compared: {exc}')
                frame=get_schedule(comp,overwrite=True);print(f'Schedule rows: {len(frame)}',flush=True)
                if req.workflow=='import_competition':
                    validate_import_schedule(frame,comp)
                fresh=set(completed(data,comp))
                if req.workflow=='import_competition':
                    require(bool(fresh),'No completed games with scores; choose a completed competition.')
                print(f'Completed games with scores: {len(fresh)}',flush=True)
                if old is not None:print(f'Newly completed game IDs: {sorted(fresh-old)}',flush=True)
            else:collect(data,req,stage,progress)
    elif stage=='reconstruct':
        from reconstruction.pipeline import run_batch,discover_games
        with writer_lock(data):
            games=discover_games(data/'processed',data/'raw',comp)
            require(0<len(games)<=MAX_GAMES,'Reconstruction requires 1–2,000 local games.')
            rc=run_batch(comp,allow_partial=True,processed_root=data/'processed',raw_root=data/'raw',output_root=data/'analytics/reconstruction')
            if rc:raise ValueError('Reconstruction failed; inspect last attempt.')
            import json
            p=data/'analytics/reconstruction/partial/parquet/competitions'/str(comp)/'manifest.json'
            meta=json.loads(p.read_text(encoding='utf-8'))
            if meta.get('possession_only_game_ids'):progress.warn(f"Reconstruction contains {len(meta['possession_only_game_ids'])} possession-only game(s).")
            if meta.get('excluded_game_ids'):progress.warn(f"Reconstruction published with {len(meta['excluded_game_ids'])} excluded game(s).")
    elif stage in ('analytics','rapm'):
        from analytics.materialization.executor import run
        from analytics.materialization.planner import state_path
        import pyarrow  # fail before execution
        require(state_path(data).is_file(),'No initialized materialization state.')
        # Never fit RAPM implicitly, and never force all checkpoints.
        statuses=run(data,[comp],['rapm'] if stage=='rapm' else None,retry_failed=req.retry_failed,allow_selective=stage=='rapm')
        if any(s in ('FAILED','BLOCKED','RUNNING','PENDING','STALE') for s in statuses.values()):raise ValueError('One or more analytics jobs failed or are blocked; inspect log and planner.')
        if any(s=='UNAVAILABLE' for s in statuses.values()):progress.warn('Some analytics jobs are unavailable; inspect coverage.')
    elif stage=='catalog':
        from analytics.materialization.catalog import build
        if req.workflow=='date_update' and req.date_scope=='discovered':
            from analytics.materialization.planner import discover
            from analytics.materialization.catalog import catalog_path
            if (not (data/'metadata').is_dir() or not discover(data)) and not catalog_path(data).is_file():
                progress.warn('No competition schedules discovered; no catalog published. Choose a different date range or import one competition by ID.')
                return
        report=build(data,write=True)
        print('Published global catalog:',report['summary'],flush=True)
        if report['summary']['errors']:progress.warn(f"Catalog contains {report['summary']['errors']} recorded index errors.")
    else:raise ValueError('Unknown stage')


def run_worker(data,rid):
    data=Path(data).resolve();folder=run_folder(data,rid)
    with exclusive(folder/'owner.lock'):
        status=read_status(folder)
        require(status['status']=='STARTING','Worker already started or completed.')
        p=Progress(folder,status)
        try:
            with exclusive(root(data)/'workflow.lock'):
                require((datetime.now(timezone.utc)-datetime.fromisoformat(status['created'])).total_seconds()<START_GRACE,'Worker start expired; launch a new explicit request.')
                req=Request(status['workflow'],status['competition'],status['game'],status['retry_failed'],status.get('start_date'),status.get('end_date'),status.get('date_scope','existing'))
                require(list(req.stages)==status['stages'],'Workflow stage mismatch.')
                require(not (set(req.stages)&COLLECTOR) or data==DEFAULT_DATA_DIR.resolve(),'Default data directory required.')
                p.write(status='RUNNING',message='Worker started.')
                p.check_stop()
                initialize_dataset(data,req)
                for i,stage in enumerate(req.stages):
                    p.check_stop();p.write(stage=stage,game_done=0,game_total=0,message=f'Stage {i+1}/{len(req.stages)}: {stage}')
                    print(f'\n=== Stage {i+1}/{len(req.stages)}: {stage} ===',flush=True)
                    execute_stage(data,req,stage,p)
                    p.write(completed=i+1,message=f'Completed stage {stage}.')
                p.write(status='COMPLETED_WITH_WARNINGS' if status['warnings'] else 'SUCCEEDED',stage=None,message='Workflow finished. Refresh catalog view if published.')
                return 0
        except StopRequested as exc:p.write(status='STOPPED',message=str(exc));print(str(exc),flush=True);return 2
        except Exception as exc:
            traceback.print_exc();p.write(status='FAILED',message=f'{type(exc).__name__}: {exc}'[:2000]);return 1


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data-dir',type=Path,required=True);p.add_argument('--run-id',required=True);a=p.parse_args(argv)
    return run_worker(a.data_dir,a.run_id)


if __name__=='__main__':raise SystemExit(main())
