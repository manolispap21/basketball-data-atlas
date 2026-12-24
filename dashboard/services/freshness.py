"""Explicit, local-only freshness checks. Never execute a materialization job."""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from analytics.materialization.fingerprints import FileDigests, CompetitionSources
from analytics.materialization.planner import build_plan, state_path
from analytics.materialization.registry import REGISTRY
from analytics.materialization.executor import writer_lock
from collectors.raw_storage import raw_path
from reconstruction.pipeline import INPUT_NAMES, VERSION
from .queries import QueryBusy, QueryInputError, _GATE
from .grid_queries import competition_id
from .reconstruction_detail import metadata

MAX_GAMES=2000
MAX_MANIFEST_BYTES=16*1024*1024
VIEWS={'analytics':'Analytics update plan','games':'Local game inputs & reconstruction freshness'}

@dataclass(frozen=True)
class FreshnessResult:
    checked_utc: str
    headers: tuple
    rows: tuple
    counts: dict
    note: str


def require(ok,message):
    if not ok: raise QueryInputError(message)


def result(headers,rows,status_index,note):
    return FreshnessResult(datetime.now(timezone.utc).isoformat(),headers,tuple(rows),dict(Counter(r[status_index] for r in rows)),note)


def keys_for(job):
    if job=='ALL':return tuple(k for k,v in REGISTRY.items() if v.scope=='competition' and v.strategy!='on_demand')
    require(isinstance(job,str) and job in REGISTRY and REGISTRY[job].scope=='competition' and REGISTRY[job].strategy!='on_demand','Choose a competition analytics job.')
    return (job,)


def analytics_plan(data,comp,job,files):
    tasks=build_plan(data,[comp],keys_for(job),files=files)
    rows=[(t.job,t.status,t.reason,t.completed_games,t.previous_good,t.fingerprint) for t in tasks]
    return result(('Job','Planner status','Reason','Completed games','Previous publication','Current fingerprint'),rows,1,
        'Local planner dry run, including required dependencies. UP_TO_DATE means the current job fingerprint and receipt match; output files are not fully verified. A matching snapshot can itself have outdated inputs: check the reconstruction view separately. No FIBA network check, no execution.')


def game_digest(data,comp,game,files):
    folder=data/'processed'/str(comp)/str(game)
    hashes={n:files.file(folder/(n+'.csv')) for n in INPUT_NAMES}
    raw=files.file(raw_path(data/'raw'/str(comp)/str(game)))
    missing=tuple(n for n,v in hashes.items() if v is None)
    if raw is not None:hashes['raw']=raw
    # Exactly the reconstruction.pipeline.load_game digest, including default JSON spaces.
    return raw is not None,missing,None if missing else hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()


def snapshot_index(data,comp,files):
    root=data/'analytics/reconstruction/partial/parquet/competitions'/str(comp)
    path=root/'manifest.json';attempt=root/'last_attempt.json'
    if not path.is_file():
        require(not root.exists(),'Snapshot directory exists without a published manifest; inspect last attempt.')
        return {},set(),None,'No published snapshot.'
    raw=metadata(path); receipt=hashlib.sha256(raw).hexdigest();meta=json.loads(raw)
    require(meta.get('competition_id')==comp and meta.get('schema_version')=='1.0' and meta.get('format')=='parquet','Unexpected snapshot identity or schema.')
    last=metadata(attempt) if attempt.is_file() else None
    if last is not None:
        a=json.loads(last);require(a.get('status')=='PUBLISHED' and a.get('manifest_sha256')==receipt,'Latest reconstruction attempt does not match the publication.')
    ids=meta.get('game_ids'); excluded=meta.get('excluded_game_ids',[])
    require(isinstance(ids,list) and len(ids)<=MAX_GAMES and all(type(x) is int and x>0 for x in ids) and len(set(ids))==len(ids),'Invalid or oversized snapshot game IDs.')
    require(isinstance(excluded,list) and all(type(x) is int and x in ids for x in excluded),'Invalid excluded game IDs.')
    entry=meta.get('tables',{}).get('game_manifest',{});p=root/'game_manifest.parquet'
    require(entry.get('file')==p.name and p.resolve().is_relative_to(root.resolve()) and p.stat().st_size==entry.get('bytes') and p.stat().st_size<=MAX_MANIFEST_BYTES,'Invalid or oversized game manifest table.')
    require(bool(entry.get('sha256')) and files.file(p)==entry['sha256'],'Game manifest checksum mismatch.')
    import pyarrow.parquet as pq
    cols=['competition_id','game_id','status','source_sha256']
    with pq.ParquetFile(p) as pf:
        require(pf.metadata.num_rows==entry.get('rows')==len(ids) and set(cols)<=set(pf.schema_arrow.names),'Game manifest schema/count mismatch.')
        rows=pf.read(columns=cols).to_pylist()
    index={r['game_id']:r for r in rows}
    require(len(index)==len(rows) and set(index)==set(ids) and all(r['competition_id']==comp and type(r['game_id']) is int for r in rows),'Game manifest identity mismatch.')
    require(files.file(p)==entry['sha256'] and metadata(path)==raw and (metadata(attempt) if attempt.is_file() else None)==last,'Snapshot changed during read.')
    version=meta.get('pipeline_version')
    note=f'Snapshot pipeline version: {version}; current pipeline: {VERSION}. '+('No last-attempt receipt.' if last is None else 'Latest attempt matches manifest.')
    return index,set(excluded),version,note


def classify(record,excluded,missing,current):
    if missing:return 'MISSING_PROCESSED_INPUTS'
    if record is None:return 'NOT_RECONSTRUCTED'
    if excluded or record.get('status') in ('ERROR','FAIL'):return 'EXCLUDED_OR_FAILED'
    old=record.get('source_sha256')
    if not isinstance(old,str) or len(old)!=64 or any(c not in '0123456789abcdef' for c in old):return 'NO_SOURCE_HASH'
    return 'MATCHING_INPUTS' if old==current else 'INPUTS_CHANGED'


def game_check(data,comp,files):
    src=CompetitionSources(data,comp,files);schedule_hash,games=src.schedule_inputs()
    require(schedule_hash is not None,'No local schedule; cannot determine completed games.')
    require(len(games)<=MAX_GAMES,'More than 2,000 completed games; no partial display.')
    index,excluded,version,note=snapshot_index(data,comp,files)
    all_games=sorted(set(games)|set(index));require(len(all_games)<=MAX_GAMES,'More than 2,000 games; no partial display.')
    completed=set(games);rows=[]
    for game in all_games:
        raw,missing,digest=game_digest(data,comp,game,files);rec=index.get(game)
        status=classify(rec,game in excluded,missing,digest)
        rows.append((game,game in completed,raw,' · '.join(missing) or '—',rec.get('status') if rec else None,status,rec.get('source_sha256') if rec else None,digest))
    require(files.file(src.schedule)==schedule_hash,'Schedule changed during check; retry.')
    return result(('Game ID','Completed in schedule','Raw file present','Missing processed files','Snapshot game status','Input freshness','Snapshot input SHA-256','Current input SHA-256'),rows,5,
        note+' MATCHING_INPUTS means only source bytes match the recorded game digest, not that reconstruction is fully valid, current code matches, or processed files match raw data. Includes completed schedule games and published snapshot games. Missing raw is allowed by the reconstruction engine. No remote availability check.')


class FreshnessService:
    def __init__(self,data):self.data=Path(data).resolve()
    def read(self,view,edition,job='ALL'):
        comp=competition_id(edition);require(view in VIEWS,'Unknown freshness view.')
        require(view!='games' or job=='ALL','Choose All jobs for game input checks.')
        if view=='analytics':keys_for(job)
        require(state_path(self.data).is_file(),'No materialization state found; install or initialize the dataset first.')
        if not _GATE.acquire(timeout=5):raise QueryBusy('Dataset request queue busy; retry.')
        try:
            with writer_lock(self.data):
                files=FileDigests()
                return analytics_plan(self.data,comp,job,files) if view=='analytics' else game_check(self.data,comp,files)
        except ValueError as exc:
            if str(exc)=='Another materialization executor holds the writer lock':raise QueryBusy('Dataset locked; retry.') from exc
            raise
        finally:_GATE.release()
