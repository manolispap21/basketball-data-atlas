"""Bounded local workflow controller. No arbitrary commands or browser paths."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import RLock
import time
import uuid
from ..config import DEFAULT_DATA_DIR, PROJECT_ROOT
from .queries import QueryInputError, QueryBusy
from .grid_queries import competition_id

WORKFLOWS = {
    'date_update': ('Update data by date (selected competition scope)', ('date_update','catalog')),
    'import_competition': ('Import competition by ID (first dataset or new edition)', ('schedule','collect','reconstruct','analytics','catalog')),
    'update': ('Refresh schedule, collect missing games, rebuild and publish', ('schedule','collect','reconstruct','analytics','catalog')),
    'offline_update': ('Rebuild reconstruction and routine analytics (offline)', ('reconstruct','analytics','catalog')),
    'schedule': ('Refresh schedule and catalog', ('schedule','catalog')),
    'collect': ('Collect missing games and process', ('collect','catalog')),
    'refresh_game': ('Re-download one completed game and update its competition', ('refresh_game','reconstruct','analytics','catalog')),
    'reprocess': ('Reprocess local raw games', ('reprocess',)),
    'reconstruct': ('Rebuild competition reconstruction', ('reconstruct',)),
    'analytics': ('Update routine competition analytics', ('analytics','catalog')),
    'rapm': ('Update competition RAPM (and catalog)', ('rapm','catalog')),
    'catalog': ('Rebuild global catalog only', ('catalog',)),
}
NETWORK = {'schedule','collect','refresh_game','date_update'}
COLLECTOR = NETWORK | {'reprocess'}
ACTIVE = {'STARTING','RUNNING'}
TERMINAL = {'SUCCEEDED','COMPLETED_WITH_WARNINGS','FAILED','STOPPED','INTERRUPTED'}
MAX_GAMES=2000
MAX_UPDATE_DAYS=366
GLOBAL_WORKFLOWS={'catalog','date_update'}
DATE_SCOPES={'existing':'Existing competitions only','discovered':'Include newly discovered competitions'}
MAX_HISTORY=30
MAX_LOG_BYTES=48*1024
ID_RE=re.compile(r'[0-9a-f]{32}\Z')
START_GRACE=120


def now(): return datetime.now(timezone.utc).isoformat()


def require(ok,message):
    if not ok: raise QueryInputError(message)


def run_id(value):
    require(isinstance(value,str) and ID_RE.fullmatch(value) is not None,'Invalid workflow ID.')
    return value


@dataclass(frozen=True)
class Request:
    workflow: str
    competition: int | None
    game: int | None = None
    retry_failed: bool = False
    start_date: str | None = None
    end_date: str | None = None
    date_scope: str = 'existing'

    @property
    def stages(self): return WORKFLOWS[self.workflow][1]

    @property
    def can_initialize(self):
        # Only an explicitly scoped first/import operation may create a dataset.
        return self.workflow=='import_competition' or (
            self.workflow=='date_update' and self.date_scope=='discovered')

    def __post_init__(self):
        require(isinstance(self.workflow,str) and self.workflow in WORKFLOWS,'Select a valid workflow.')
        require((self.competition is None if self.workflow in GLOBAL_WORKFLOWS else type(self.competition) is int and 0<self.competition<=2**31-1),'Select one competition (none for global workflows).')
        require((type(self.game) is int and 0<self.game<=2**31-1 if self.workflow=='refresh_game' else self.game is None),'A game ID is required only for a single-game refresh.')
        require(type(self.retry_failed) is bool,'Invalid retry setting.')
        require(not self.retry_failed or bool({'analytics','rapm','date_update'} & set(self.stages)),'Retry applies only to analytics.')
        if self.workflow=='date_update':
            require(isinstance(self.date_scope,str) and self.date_scope in DATE_SCOPES,'Choose a valid competition scope.')
            start,end=parse_date(self.start_date),parse_date(self.end_date)
            require(start<=end<=date.today(),'Choose a start date no later than today.')
            require((end-start).days < MAX_UPDATE_DAYS,'Choose a date range of at most 366 days.')
        else:
            require(self.start_date is None and self.end_date is None and self.date_scope=='existing','Date and scope apply only to date updates.')


def parse_date(value):
    require(isinstance(value,str),'Choose a date.')
    try:
        parsed=date.fromisoformat(value)
    except ValueError:
        raise QueryInputError('Invalid date; use YYYY-MM-DD.') from None
    require(parsed.isoformat()==value,'Invalid date; use YYYY-MM-DD.')
    return parsed


def date_request(start_date,date_scope='existing'):
    # Freeze the end date at launch, not at worker execution or browser time.
    return Request('date_update',None,retry_failed=True,start_date=start_date,end_date=date.today().isoformat(),date_scope=date_scope)


def request_from_ui(workflow, edition, game, retry):
    require(isinstance(workflow,str) and workflow in WORKFLOWS,'Select a valid workflow.')
    require(workflow!='date_update','Use the date update button.')
    comp=None if workflow=='catalog' else competition_id(edition)
    gid=competition_id(game) if workflow=='refresh_game' else None
    return Request(workflow,comp,gid,retry)


def root(data): return Path(data)/'dashboard_updates'


def run_folder(data,rid): return root(data)/run_id(rid)


def read_status(folder):
    path=folder/'status.json'
    with path.open('rb') as f: raw=f.read(128*1024+1)
    require(len(raw)<=128*1024,'Oversized workflow status.')
    r=json.loads(raw)
    require(isinstance(r,dict) and r.get('id')==folder.name and r.get('status') in ACTIVE|TERMINAL,'Invalid workflow status.')
    return r


def save_status(folder,status):
    path=folder/'status.json'; temp=folder/(uuid.uuid4().hex+'.tmp')
    try:
        temp.write_text(json.dumps(status,ensure_ascii=True,allow_nan=False),encoding='utf-8')
        for attempt in range(8):
            try: os.replace(temp,path); break
            except PermissionError:
                if attempt==7: raise
                time.sleep(.025*(attempt+1))
    finally: temp.unlink(missing_ok=True)


@contextmanager
def exclusive(path):
    """OS-held nonblocking lock, independent of the analytics writer lock."""
    with path.open('a+b') as f:
        f.seek(0,os.SEEK_END)
        if f.tell()==0: f.write(b'0');f.flush()
        f.seek(0)
        if os.name=='nt':
            import msvcrt
            lock=lambda:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            unlock=lambda:msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            lock=lambda:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            unlock=lambda:fcntl.flock(f,fcntl.LOCK_UN)
        try: lock()
        except OSError as exc: raise QueryBusy('Another dashboard workflow owns the lock.') from exc
        try: yield
        finally: f.seek(0);unlock()


def observed_status(folder):
    r=read_status(folder)
    if r['status'] not in ACTIVE:return r
    # STARTING can precede child acquisition. Never infer death during this grace period.
    if r['status']=='STARTING' and (datetime.now(timezone.utc)-datetime.fromisoformat(r['created'])).total_seconds()<START_GRACE:return r
    if not (folder/'owner.lock').is_file():
        return dict(r,status='INTERRUPTED',message='No worker lock file found; inspect logs and freshness before retrying.')
    try:
        with exclusive(folder/'owner.lock'):
            r=read_status(folder)
            if r['status']=='RUNNING' or (r['status']=='STARTING' and (datetime.now(timezone.utc)-datetime.fromisoformat(r['created'])).total_seconds()>=START_GRACE):
                # Display-only inference; worker independently rejects expired launches.
                r=dict(r,status='INTERRUPTED',message='No live worker lock found; inspect logs and freshness before retrying.')
    except QueryBusy: pass
    return r


def log_tail(folder):
    try:
        with (folder/'execution.log').open('rb') as f:
            f.seek(0,os.SEEK_END);size=f.tell();f.seek(max(0,size-MAX_LOG_BYTES));raw=f.read(MAX_LOG_BYTES)
        text=raw.decode('utf-8',errors='replace')
        return ('[Earlier output omitted; full log is retained locally.]\n'+(text.partition('\n')[2] if '\n' in text else text)) if size>MAX_LOG_BYTES else text
    except FileNotFoundError:return ''


class WorkflowService:
    def __init__(self,data,enabled=False):
        self.data=Path(data).resolve();self.enabled=enabled;self._mutex=RLock();self._children={}

    def history(self):
        with self._mutex:
            self._children={k:v for k,v in self._children.items() if v.poll() is None}
        base=root(self.data)
        if not base.is_dir():return []
        folders=sorted((p for p in base.iterdir() if p.is_dir() and ID_RE.fullmatch(p.name)),key=lambda p:p.stat().st_mtime_ns,reverse=True)
        result=[]
        for p in folders:
            try: r=observed_status(p)
            except (OSError,ValueError,TypeError,KeyError):continue
            if len(result)<MAX_HISTORY or r['status'] in ACTIVE:result.append(r)
        return result

    def detail(self,rid):
        p=run_folder(self.data,rid);return observed_status(p),log_tail(p)

    def start(self,request,confirmed):
        require(self.enabled,'Updates disabled. Start dashboard with --enable-updates.')
        require(confirmed is True and isinstance(request,Request),'Explicit confirmation required.')
        require(not (set(request.stages)&COLLECTOR) or self.data==DEFAULT_DATA_DIR.resolve(),'Collection and processing use the project default data directory only.')
        if request.can_initialize:
            self.data.mkdir(parents=True,exist_ok=True)
        require(self.data.is_dir(),'Local dataset directory does not exist. Import a competition by ID or include newly discovered competitions first.')
        base=root(self.data);base.mkdir(exist_ok=True)
        with self._mutex,exclusive(base/'launch.lock'):
            self._children={k:v for k,v in self._children.items() if v.poll() is None}
            if self._children or any(r['status'] in ACTIVE for r in self.history()):raise QueryBusy('A workflow is already starting or running.')
            # Detect any worker holding the global lock, even if its status is unreadable.
            with exclusive(base/'workflow.lock'):pass
            rid=uuid.uuid4().hex;p=run_folder(self.data,rid);p.mkdir()
            r=dict(id=rid,status='STARTING',created=now(),updated=now(),workflow=request.workflow,competition=request.competition,game=request.game,retry_failed=request.retry_failed,start_date=request.start_date,end_date=request.end_date,date_scope=request.date_scope,stages=list(request.stages),completed=0,stage=None,game_done=0,game_total=0,message='Launching local worker.',warnings=[])
            save_status(p,r)
            try:
                with (p/'execution.log').open('ab',buffering=0) as log:
                    kwargs={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True}
                    env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
                    child=subprocess.Popen([sys.executable,'-u','-m','dashboard.update_worker','--data-dir',str(self.data),'--run-id',rid],cwd=PROJECT_ROOT,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,env=env,**kwargs)
                self._children[rid]=child
            except Exception as exc:
                r.update(status='FAILED',updated=now(),message=f'Worker launch failed: {exc}');save_status(p,r);raise
            return rid

    def stop(self,rid):
        require(self.enabled,'Updates disabled.')
        p=run_folder(self.data,rid);r=observed_status(p)
        require(r['status'] in ACTIVE,'Workflow is not active.')
        (p/'stop.request').touch(exist_ok=True)
        return 'Stop requested. The current game or stage must finish safely first.'
