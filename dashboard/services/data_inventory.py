"""Read-only inventory of the *published* metadata catalog, not live facts."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
from threading import Lock
from .catalog_status import _parse_summary, _signature
from .grid_queries import competition_id
from .queries import QueryInputError, QueryBusy
from .interactive_tables import MAX_TABLE_ROWS

MAX_CATALOG_BYTES = 256 * 1024 * 1024
_GATE = Lock()
VIEWS = {'editions':'Competition coverage', 'jobs':'Job coverage', 'tables':'Table coverage',
         'job_detail':'Publication details', 'table_detail':'Table details',
         'quality':'Quality indicators', 'schedule':'Schedule availability',
         'errors':'Recorded catalog errors', 'cohorts':'Multi-competition RAPM inventory'}

@dataclass(frozen=True)
class Inventory:
    created: str
    freshness: str
    headers: tuple
    rows: tuple
    note: str


def require(ok, message):
    if not ok: raise QueryInputError(message)


def count(v):
    require(type(v) is int and v >= 0, 'Invalid catalog count.')
    return v


def counts_label(c):
    return ' · '.join(f'{k if k is not None else "(null)"}: {n:,}' for k,n in sorted(c.items(), key=lambda p:str(p[0]))) or '—'


def status(r, key='availability'):
    v = r.get(key)
    require(isinstance(v,str) and bool(v), 'Invalid catalog status.')
    return v


def text(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(dict,list)) else '(null)' if v is None else str(v)


def selection(view, edition, job):
    from analytics.materialization.registry import REGISTRY
    require(view in VIEWS, 'Unknown inventory view.')
    comp = None if edition in (None,'ALL','') else competition_id(edition)
    job = None if job in (None,'ALL','') else job
    require(job is None or isinstance(job,str) and job in REGISTRY and REGISTRY[job].scope=='competition','Unknown competition job.')
    require(view not in ('job_detail','table_detail','quality') or comp is not None,'Select one competition for detailed publications or quality.')
    require(view!='quality' or job is not None,'Select a job for quality indicators.')
    require(view!='cohorts' or (comp is None and job is None),'Cohorts are global. Select all competitions and all jobs.')
    require(view not in ('schedule','editions') or job is None,'Select all jobs for this view.')
    return comp,job


def build(report, view, edition=None, job=None):
    comp,job = selection(view,edition,job)
    meta = _parse_summary(report)
    editions = {r['competition_id']:r for r in report['competitions']}
    require(len(editions)==len(report['competitions']) and all(type(c) is int and c>0 for c in editions),'Invalid competition identity.')
    require(comp is None or comp in editions,'Competition is not indexed in this snapshot.')
    def scope(rows, *, use_job=True):
        return (r for r in rows if (comp is None or r.get('competition_id')==comp) and (not use_job or job is None or r.get('job')==job))
    def name(c):
        r=editions.get(c,{})
        return r.get('name') or f'Competition {c}'
    rows=[]
    if view=='editions':
        jobs=defaultdict(Counter); tables=defaultdict(Counter); entities=defaultdict(Counter)
        for r in scope(report['jobs']): jobs[r['competition_id']][status(r)]+=1
        for r in scope(report['tables']): tables[r['competition_id']][status(r)]+=1
        for k in ('teams','players'):
            for r in scope(report[k]): entities[r['competition_id']][k]+=1
        headers=('Competition ID','Competition','Season','Gender','Age','Schedule status','Scheduled games','Completed games','Snapshot status','Snapshot games','Snapshot statuses','Team entries','Player entries','Job statuses','Table statuses')
        for c,r in sorted(editions.items()):
            if comp is not None and c!=comp:continue
            rows.append((c,name(c),r.get('season'),r.get('gender'),r.get('age'),r['schedule_status'],r.get('scheduled_games'),r.get('completed_games'),r['snapshot_status'],r.get('snapshot_games'),counts_label(r.get('snapshot_status_counts',{})),entities[c]['teams'],entities[c]['players'],counts_label(jobs[c]),counts_label(tables[c])))
        note='Schedule and reconstruction counts are indexed metadata. Snapshot status MANIFEST_ONLY is not verification of the snapshot files. Entity entries are not unique careers.'
    elif view in ('jobs','tables'):
        grouped=defaultdict(Counter); available=Counter(); diagnostic=Counter(); previous=Counter(); published=Counter()
        for r in scope(report[view]):
            k=(r['job'],r['table']) if view=='tables' else (r['job'],)
            s=status(r);grouped[k][s]+=1
            if view=='tables':
                n=r.get('rows'); require(n is None or type(n) is int and n>=0,'Invalid table row count.')
                if s in ('AVAILABLE','EMPTY','DIAGNOSTIC','PREVIOUS_ONLY'): require(n is not None,'Published table missing row count.')
                if s=='AVAILABLE': available[k]+=n
                elif s=='DIAGNOSTIC':diagnostic[k]+=n
                elif s=='PREVIOUS_ONLY':previous[k]+=n
                if n is not None:published[k]+=1
        headers=('Job','Table') if view=='tables' else ('Job',)
        headers+=('Indexed entries','Status counts')
        if view=='tables': headers+=('Entries with row metadata','Available fact rows','Diagnostic rows','Previous-only rows')
        for k,c in sorted(grouped.items()):
            row=(*k,sum(c.values()),counts_label(c))
            if view=='tables':row+=(published[k],available[k],diagnostic[k],previous[k])
            rows.append(row)
        note='Counts are per indexed job/table entry, not games. Available fact rows exclude diagnostics, previous-only and unavailable publications. Row totals across different tables would double-count entities/events.'
    elif view=='job_detail':
        headers=('Job','Availability','Latest attempt','Publication','Latest attempt matches','Reason','Publication reason','Recorded error','Receipt SHA-256')
        rows=[(r['job'],status(r),r.get('attempt_status'),r.get('publication_status'),r.get('latest_attempt_matches'),r.get('reason'),r.get('publication_reason'),r.get('error'),r.get('receipt_sha256')) for r in scope(report['jobs'])]
        note='PREVIOUS_ONLY is an older publication that does not match the latest attempt. Receipt identifiers describe the indexed snapshot, not a new verification.'
    elif view=='table_detail':
        headers=('Job','Table','Availability','Diagnostic','Indexed rows','Column count','Index error')
        rows=[(r['job'],r['table'],status(r),r['diagnostic'],r.get('rows'),len(r['columns']) if isinstance(r.get('columns'),list) else None,r.get('index_error')) for r in scope(report['tables'])]
        note='Indexed rows can refer to an older or unavailable publication; consult Availability. Missing counts remain blank.'
    elif view=='quality':
        headers=('Job','Table','Indicator','Value','Rows','Indicator total','Share (%)')
        for r in scope(report['quality']):
            total=count(r['total_rows']); parts=r['counts']; require(isinstance(parts,list),'Invalid quality counts.')
            require(sum(count(p['rows']) for p in parts)==total,'Quality count mismatch.')
            for p in parts:
                n=p['rows']; rows.append((r['job'],r['table'],r['column'],text(p['value']),n,total,100*n/total if total else None))
        note='Each indicator partitions rows at its own table grain. Do not sum across indicators or interpret all rows as games. Null values remain distinct from false or zero.'
    elif view=='schedule':
        headers=('Competition ID','Competition','Completed','Schedule status','Statistics status','Play-by-play status','Games')
        grouped=Counter((r['competition_id'],r.get('status_code') in ('VALID','CLOS'),text(r.get('status_code')),text(r.get('game_statistics_status_code')),text(r.get('game_play_by_play_status_code'))) for r in scope(report['games']))
        rows=[(c,name(c),done,s,stats,pbp,n) for (c,done,s,stats,pbp),n in sorted(grouped.items())]
        note='FIBA schedule status and advertised statistics/PBP availability only; this does not prove that box scores or play-by-play are downloaded locally.'
    elif view=='errors':
        headers=('Competition ID','Source','Job','Table','Cohort','Error')
        rows=[(r.get('competition_id'),r.get('source'),r.get('job'),r.get('table'),text(r['cohort']) if 'cohort' in r else None,r.get('error')) for r in scope(report['errors'])]
        note='Only errors recorded during catalog generation. A zero count is not proof of current data integrity.'
    else:
        headers=('Cohort','Availability','Competitions','Games','Possessions','Primary window','As of exclusive','Bootstrap repetitions')
        rows=[(' · '.join(str(r['cohort'].get(k,'')) for k in ('gender','age','type','discipline','official')),status(r),r.get('competitions'),r.get('games'),r.get('possessions'),r.get('primary_window'),r.get('as_of_exclusive'),r.get('bootstrap_repeats')) for r in report['multi_rapm']]
        note='Registered cohorts only. Coverage may overlap; do not sum as unique games or possessions. Models are retrospective.'
    require(len(rows)<=MAX_TABLE_ROWS,f'More than {MAX_TABLE_ROWS:,} rows; select a competition or job. No partial table displayed.')
    return Inventory(meta.created_utc,meta.source_freshness,headers,tuple(rows),note)


class InventoryService:
    def __init__(self,data_dir):
        self.path=Path(data_dir)/'materialized/catalog/global_catalog.json'
    def read(self,view,edition=None,job=None):
        selection(view,edition,job)
        if not _GATE.acquire(timeout=3):raise QueryBusy('Inventory read in progress. Retry.')
        try:
            before=_signature(self.path.stat())
            require(before[2]<=MAX_CATALOG_BYTES,'Catalog exceeds the inventory read limit.')
            with self.path.open('rb') as f:raw=f.read(MAX_CATALOG_BYTES+1)
            require(len(raw)<=MAX_CATALOG_BYTES,'Catalog exceeds the inventory read limit.')
            report=json.loads(raw);del raw
            result=build(report,view,edition,job)
            require(before==_signature(self.path.stat()),'Catalog changed during read. Retry.')
            return result
        finally:_GATE.release()
