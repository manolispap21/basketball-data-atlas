"""Read selected game from existing competition snapshot, never rebuild it."""
import hashlib
import json
import os
from pathlib import Path
from contextlib import nullcontext
from .queries import QueryInputError, QueryBusy, _GATE
from .lineup_explorer import positive
from .game_pbp import _sig

MAX_FILE_BYTES=512*1024*1024
MAX_ROWS=2000
MAX_META=8*1024*1024
TABLES={
 'game_manifest':('status','lineup_status','possession_status','stints','possessions','segments','source_sha256'),
 'stints':('period_number','stint_id','start_elapsed','end_elapsed','duration_seconds','lineup_a','lineup_b','status_a','status_b','points_a','points_b','first_event_index','last_event_index'),
 'possessions':('period_number','possession_id','offense_team_side','start_elapsed','end_elapsed','duration_seconds','points','start_reason','end_reason','confidence','first_event_index','last_event_index','flags'),
 'possession_stints':('period_number','possession_id','stint_id','offense_team_side','start_elapsed','end_elapsed','duration_seconds','lineup_a','lineup_b','status_a','status_b','offense_points','linked_events','terminal_event_link','both_lineups_known'),
}


def metadata(path):
    with path.open('rb') as f:
        raw=f.read(MAX_META+1)
    if len(raw)>MAX_META:raise QueryInputError('Snapshot metadata exceeds limit.')
    return raw


def read_table(root,meta,name,comp,game):
    import pyarrow.parquet as pq
    import pyarrow.compute as pc
    path=root/(name+'.parquet');entry=meta.get('tables',{}).get(name,{})
    if entry.get('file')!=path.name or not path.resolve().is_relative_to(root):raise QueryInputError('Invalid snapshot table path.')
    cols=('competition_id','game_id')+TABLES[name]
    with path.open('rb') as f:
        sig=_sig(os.fstat(f.fileno()))
        if sig[2]>MAX_FILE_BYTES or sig[2]!=entry.get('bytes'):raise QueryInputError('Snapshot table size mismatch or exceeds 512 MiB.')
        digest=hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024),b''):digest.update(chunk)
        if digest.hexdigest()!=entry.get('sha256'):raise QueryInputError('Snapshot table checksum mismatch: '+name)
        f.seek(0);pf=pq.ParquetFile(f)
        if pf.metadata.num_rows!=entry.get('rows') or not set(cols)<=set(pf.schema_arrow.names):raise QueryInputError('Snapshot table schema/count mismatch: '+name)
        rows=[]
        for batch in pf.iter_batches(batch_size=8192,columns=list(cols)):
            if not pc.all(pc.fill_null(pc.equal(batch.column(batch.schema.get_field_index('competition_id')),comp),False)).as_py():raise QueryInputError('Snapshot competition identity mismatch.')
            selected=batch.filter(pc.fill_null(pc.equal(batch.column(batch.schema.get_field_index('game_id')),game),False))
            if len(rows)+selected.num_rows>MAX_ROWS:raise QueryInputError('More than 2,000 selected snapshot rows; no partial display.')
            rows.extend(selected.to_pylist())
        if sig!=_sig(os.fstat(f.fileno())) or sig!=_sig(path.stat()):raise QueryInputError('Snapshot table changed during read.')
    return rows,(path,sig)


def lineup(raw):
    if raw is None:return ()
    try:
        ids=json.loads(raw)
        if not isinstance(ids,list):raise ValueError()
        if not ids:return ()
        if len(ids)!=5 or len({positive(x) for x in ids})!=5:raise ValueError()
        return tuple(ids)
    except (ValueError,TypeError):raise QueryInputError('Malformed snapshot lineup.') from None


def validate(rows):
    m=rows['game_manifest']
    if len(m)!=1:raise QueryInputError('Missing or duplicate game manifest row.')
    m=m[0];ss=rows.get('stints',[]);ps=rows.get('possessions',[]);segments=rows.get('possession_stints',[])
    for key,rs in [('stints',ss),('possessions',ps),('segments',segments)]:
        if len(rs)!=m[key]:raise QueryInputError('Game manifest count mismatch: '+key)
    def bounds(r):
        a,b,d,p=(r.get(k) for k in ('start_elapsed','end_elapsed','duration_seconds','period_number'))
        if any(type(x) is not int for x in (a,b,d,p)) or not 1<=p<=100:raise QueryInputError('Invalid snapshot time.')
        lo=(p-1)*600 if p<=4 else 2400+(p-5)*300;hi=lo+(600 if p<=4 else 300)
        if not lo<=a<=b<=hi or b-a!=d:raise QueryInputError('Invalid snapshot interval.')
    st={};poss={}
    for r in ss:
        bounds(r);i=positive(r['stint_id'])
        if i in st:raise QueryInputError('Duplicate stint ID.')
        st[i]=r;a,b=lineup(r['lineup_a']),lineup(r['lineup_b'])
        if set(a)&set(b):raise QueryInputError('Overlapping team lineups.')
        if any(type(r[k]) is not int or r[k]<0 for k in ('points_a','points_b')):raise QueryInputError('Invalid stint scoring.')
    for p in {r['period_number'] for r in ss}:
        group=sorted((r for r in ss if r['period_number']==p),key=lambda r:(r['start_elapsed'],r['stint_id']))
        lo=(p-1)*600 if p<=4 else 2400+(p-5)*300;hi=lo+(600 if p<=4 else 300)
        if group[0]['start_elapsed']!=lo or group[-1]['end_elapsed']!=hi or any(a['end_elapsed']!=b['start_elapsed'] for a,b in zip(group,group[1:])):raise QueryInputError('Stint time gap or overlap.')
    for r in ps:
        bounds(r);i=positive(r['possession_id'])
        if i in poss or r['offense_team_side'] not in ('A','B'):raise QueryInputError('Invalid possession identity.')
        poss[i]=r
    linked={}
    for r in segments:
        bounds(r);p=poss.get(r['possession_id']);s=st.get(r['stint_id'])
        if p is None or s is None or r['period_number']!=p['period_number'] or r['period_number']!=s['period_number'] or r['offense_team_side']!=p['offense_team_side']:raise QueryInputError('Invalid possession-stint link.')
        pair=(r['possession_id'],r['stint_id'])
        if pair in linked:raise QueryInputError('Duplicate possession-stint link.')
        linked[pair]=r
        if not s['start_elapsed']<=r['start_elapsed']<=r['end_elapsed']<=s['end_elapsed']:raise QueryInputError('Segment outside stint.')
        if type(r.get('terminal_event_link')) is not bool or type(r.get('both_lineups_known')) is not bool or r['both_lineups_known']!=bool(lineup(r['lineup_a']) and lineup(r['lineup_b'])):raise QueryInputError('Invalid segment flags.')
        # Segment lineup is the original published attribution, not inferred.
        for side in ('a','b'):
            if lineup(r['lineup_'+side])!=lineup(s['lineup_'+side]):raise QueryInputError('Segment lineup differs from linked stint.')
    if segments:
        from collections import defaultdict
        by=defaultdict(list)
        for r in segments:by[r['possession_id']].append(r)
        for i,p in poss.items():
            rs=by[i]
            if sum(r['duration_seconds'] for r in rs)!=p['duration_seconds'] or sum(r['offense_points'] for r in rs)!=p['points'] or sum(r['terminal_event_link'] for r in rs)>1:raise QueryInputError('Possession-segment totals mismatch.')
    return rows


def load(data,comp,game,wait_seconds=5):
    positive(comp);positive(game);data=Path(data).resolve();root=data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)
    if not root.resolve().is_relative_to(data):raise QueryInputError('Snapshot path outside dataset.')
    root=root.resolve();path=root/'manifest.json';attempt=root/'last_attempt.json'
    if not _GATE.acquire(timeout=wait_seconds):raise QueryBusy('Dataset request queue busy; retry.')
    try:
        from analytics.materialization.planner import state_path
        from analytics.materialization.executor import writer_lock
        lock=writer_lock(data) if state_path(data).is_file() else nullcontext()
        with lock:
            if not path.is_file():return dict(rows={},message='No published competition reconstruction snapshot.',receipt=None)
            raw=metadata(path);meta=json.loads(raw);receipt=hashlib.sha256(raw).hexdigest()
            last=metadata(attempt) if attempt.is_file() else None
            if last is not None:
                a=json.loads(last)
                if a.get('status')!='PUBLISHED' or a.get('manifest_sha256')!=receipt:raise QueryInputError('Latest reconstruction attempt is not the published snapshot.')
            if meta.get('competition_id')!=comp or meta.get('schema_version')!='1.0' or meta.get('format')!='parquet':raise QueryInputError('Invalid snapshot identity/schema.')
            if game not in meta.get('game_ids',[]) or game in meta.get('excluded_game_ids',[]):return dict(rows={},message='Game missing or excluded from snapshot.',receipt=receipt)
            rows={};sigs=[]
            for name in TABLES:
                rows[name],sig=read_table(root,meta,name,comp,game);sigs.append(sig)
            if metadata(path)!=raw or (metadata(attempt) if attempt.is_file() else None)!=last or any(_sig(p.stat())!=s for p,s in sigs):raise QueryInputError('Snapshot changed during read; retry.')
            validate(rows)
            return dict(rows=rows,receipt=receipt,message='Verified selected table hashes and manifest; source freshness NOT_CHECKED. '+('No last-attempt receipt available.' if last is None else 'Latest attempt matches manifest.'))
    except FileNotFoundError as e:raise QueryInputError('Snapshot changed or a table is missing.') from e
    except ValueError as e:
        if str(e)=='Another materialization executor holds the writer lock':raise QueryBusy('Dataset locked; retry.') from e
        raise
    finally:_GATE.release()
