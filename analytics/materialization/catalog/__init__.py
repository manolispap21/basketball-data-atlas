"""Global metadata and quality index over verified materialization publications.

No reconstruction, analytics computation or source fingerprint scan. Offline build.
"""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

from analytics.rapm_inventory import load_schedule, metadata, dates
from .. import checkpoints, storage, multi_rapm
from ..executor import writer_lock
from ..fingerprints import FileDigests
from ..planner import discover
from ..registry import REGISTRY

VERSION = 1


def catalog_path(data):
    return Path(data)/'materialized'/'catalog'/'global_catalog.json'


def _scalar(v):
    if pd.isna(v):
        return None
    if hasattr(v, 'item'):
        v = v.item()
    return v if isinstance(v, (str, int, float, bool)) else str(v)


def _id(v):
    # No name-based identity merging or guessed IDs.
    if pd.isna(v) or isinstance(v, bool):
        return None
    try:
        n = int(v)
        return n if n > 0 and (str(v) == str(n) or v == n) else None
    except (ValueError, TypeError, OverflowError):
        return None


def _counts(series):
    return [{'value': _scalar(k), 'rows': int(n)} for k,n in series.value_counts(dropna=False).items()]


def _schedule(data, comp):
    row = {'competition_id':comp, 'schedule_status':'NOT_FOUND', 'snapshot_status':'NOT_FOUND',
           'source_freshness':'NOT_CHECKED'}
    games = []
    path = data/'metadata'/str(comp)/'schedule.csv'
    if path.is_file():
        try:
            s = load_schedule(path, comp)
            completed = s.status_code.isin(('VALID','CLOS'))
            d, fallback = dates(s)
            row.update(metadata(s), schedule_status='OK', scheduled_games=len(s), completed_games=int(completed.sum()),
                       schedule_status_counts=_counts(s.status_code), first_date=min(d.dropna(),default=None),
                       last_date=max(d.dropna(),default=None))
            for i, g in s.iterrows():
                item = {'competition_id':comp,'game_id':int(g.game_id),'date':_scalar(d.loc[i]),
                        'local_date_fallback':bool(fallback.loc[i]),'status_code':_scalar(g.status_code)}
                for name in ('game_play_by_play_status_code','game_statistics_status_code','team_a_organisation_id','team_b_organisation_id','team_a_team_id','team_b_team_id','team_a_code','team_b_code'):
                    item[name] = _scalar(g.get(name))
                games.append(item)
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            row.update(schedule_status='INVALID',schedule_error=str(exc)); games=[]
    path = data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)/'manifest.json'
    if path.is_file():
        try:
            m=json.loads(path.read_text(encoding='utf-8'))
            if m['competition_id']!=comp or m['schema_version']!='1.0' or m['format']!='parquet':
                raise ValueError('Snapshot identity mismatch')
            ids=m['game_ids']; counts=m['status_counts']
            if not isinstance(ids,list) or any(type(g) is not int or g<=0 for g in ids) or len(set(ids))!=len(ids) or not isinstance(counts,dict) or any(type(n) is not int or n<0 for n in counts.values()) or sum(counts.values())!=len(ids):
                raise ValueError('Invalid snapshot metadata')
            row.update(snapshot_status='MANIFEST_ONLY', snapshot_games=len(ids), snapshot_status_counts=counts,
                       snapshot_created_utc=m.get('created_utc'))
        except (OSError,ValueError,KeyError,TypeError) as exc:
            row.update(snapshot_status='INVALID',snapshot_error=str(exc))
    return row,games


def _read(pub, name):
    meta=pub.receipt['tables'][name]
    df=checkpoints._read_table(pub.path.parent/meta['file'])
    if len(df)!=meta['rows'] or list(df.columns)!=meta['columns'] or (len(df) and ('competition_id' not in df or not df.competition_id.eq(pub.record.competition_id).fillna(False).all())):
        raise storage.StorageError('Catalog table count/schema/identity mismatch: '+name)
    return df


def _entities(df, comp, player):
    result=[]
    keys=('organisation_id','player_id') if player else ('organisation_id',)
    fields=('team_id','team_code','team_name','games_played') + (('first_name','last_name','position','jersey') if player else ())
    if len(df) and not set(keys)<=set(df):
        raise storage.StorageError('Entity keys missing')
    seen=set()
    for r in df[[k for k in keys+fields if k in df]].to_dict('records'):
        identity=tuple(_id(r.get(k)) for k in keys)
        if None in identity or identity in seen:
            raise storage.StorageError('Invalid/duplicate entity identity')
        seen.add(identity)
        result.append(dict(competition_id=comp, **dict(zip(keys,identity)), **{k:_scalar(r.get(k)) for k in fields}))
    return result


def _quality(df, comp, job, name):
    # Row counts are specific to the table grain; never sum across tables as games.
    out=[]
    for c in df.columns:
        if c=='reason' or c.endswith(('_reason','_status','_eligible','_valid','_available','_reference_checked')) or c=='status' or pd.api.types.is_bool_dtype(df[c]):
            out.append({'competition_id':comp,'job':job,'table':name,'column':c,
                        'total_rows':len(df),'counts':_counts(df[c])})
    return out


def _build(data, competitions):
    records=storage._records(data)
    try:
        ids=set(discover(data))
    except ValueError:
        ids=set()
    ids.update(c for c,j in records)
    root=data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'
    if root.is_dir():
        ids.update(int(p.name) for p in root.iterdir() if p.is_dir() and p.name.isascii() and p.name.isdecimal() and int(p.name)>0 and str(int(p.name))==p.name)
    if competitions is not None:
        if not competitions or any(type(c) is not int or c<=0 for c in competitions):
            raise ValueError('Invalid competition filter')
        if set(competitions)-ids:
            raise ValueError('Unknown competition filter')
        ids=set(competitions)
    report={'schema_version':VERSION,'created_utc':datetime.now(timezone.utc).isoformat(),
            'source_freshness':'NOT_CHECKED','scope':'ALL' if competitions is None else 'FILTERED',
            'competitions':[],'games':[],'jobs':[],'tables':[],'quality':[],'teams':[],'players':[],'errors':[]}
    files=FileDigests()
    for comp in sorted(ids):
        row,games=_schedule(data,comp); report['competitions'].append(row); report['games'].extend(games)
        for kind in ('schedule','snapshot'):
            if row[kind+'_status']=='INVALID':
                report['errors'].append({'competition_id':comp,'source':kind,'error':row[kind+'_error']})
        for job in REGISTRY.values():
            if job.scope!='competition': continue
            rec=records.get((comp,job.key)); pub=None
            entry={'competition_id':comp,'job':job.key,'strategy':job.strategy,
                   'attempt_status':rec.status if rec else None,'publication_status':None,'latest_attempt_matches':False,
                   'receipt_path':None,'receipt_sha256':None,'reason':rec.detail if rec else None,
                   'availability':'NOT_MATERIALIZED' if rec is None else rec.status,'source_freshness':'NOT_CHECKED'}
            if rec and rec.receipt_path:
                try:
                    pub=storage._verify(data,rec,files)
                    entry.update(publication_status=pub.receipt['status'],latest_attempt_matches=pub.latest_attempt_matches,
                                 receipt_path=rec.receipt_path,receipt_sha256=rec.receipt_sha256,
                                 publication_reason=pub.receipt['reason'],
                                 availability=pub.receipt['status'] if pub.latest_attempt_matches else 'PREVIOUS_ONLY')
                except storage.StorageError as exc:
                    entry.update(availability='INVALID_PUBLICATION',error=str(exc))
                    report['errors'].append({'competition_id':comp,'job':job.key,'error':str(exc)})
            elif rec and rec.status=='COMPLETE':
                entry['availability']='INVALID_PUBLICATION'
                report['errors'].append({'competition_id':comp,'job':job.key,'error':'Missing publication pointer'})
            report['jobs'].append(entry)
            for name in job.outputs:
                m=pub.receipt['tables'][name] if pub else None
                diagnostic=name in job.quality_tables
                table_status=(('PREVIOUS_ONLY' if not pub.latest_attempt_matches else
                              'DIAGNOSTIC' if diagnostic else 'AVAILABLE' if m['rows'] else 'EMPTY') if pub else entry['availability'])
                if pub and pub.latest_attempt_matches and pub.receipt['status']=='UNAVAILABLE' and not diagnostic:
                    table_status='UNAVAILABLE'
                table_entry={'competition_id':comp,'job':job.key,'table':name,'diagnostic':diagnostic,
                                        'availability':table_status,'rows':m['rows'] if m else None,
                                        'columns':m['columns'] if m else None,'file':str((pub.path.parent/m['file']).relative_to(data)) if m else None}
                report['tables'].append(table_entry)
                if not pub or not pub.latest_attempt_matches: continue
                if diagnostic or (entry['availability']=='COMPLETE' and (job.key,name) in (('teams_box','team_competition_stats'),('players_box','player_competition_stats'))):
                    try:
                        frame=_read(pub,name)
                        if diagnostic: report['quality'].extend(_quality(frame,comp,job.key,name))
                        else: report['players' if job.key=='players_box' else 'teams'].extend(_entities(frame,comp,job.key=='players_box'))
                    except (OSError,ValueError,KeyError,TypeError) as exc:
                        table_entry['index_error']=str(exc)
                        report['errors'].append({'competition_id':comp,'job':job.key,'table':name,'error':str(exc)})
    report['multi_rapm']=[]
    if multi_rapm.index_path(data).is_file():
        try:
            for entry in multi_rapm.load(data)['entries']:
                try:
                    multi_rapm.verify(data,entry)
                    report['multi_rapm'].append(dict(entry,availability='AVAILABLE'))
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    report['errors'].append(dict(source='multi_rapm',cohort=entry.get('cohort'),error=str(exc)))
        except (OSError,ValueError,KeyError,TypeError) as exc:
            report['errors'].append(dict(source='multi_rapm',error=str(exc)))
    report['summary']={k:len(report[k]) for k in ('competitions','games','jobs','tables','quality','teams','players','errors')}
    report['summary']['multi_rapm_cohorts']=len(report['multi_rapm'])
    report['summary']['job_availability']=dict(Counter(r['availability'] for r in report['jobs']))
    report['summary']['table_availability']=dict(Counter(r['availability'] for r in report['tables']))
    report['summary']['snapshot_manifests']=sum(r['snapshot_status']=='MANIFEST_ONLY' for r in report['competitions'])
    return report


def build(data, competitions=None, *, write=False):
    """Rebuild metadata index; atomically replace catalog only for full builds.

    Source schedules must be quiescent. No input freshness/eligibility scan. The
    executor lock excludes materialization and pruning during publication reads.
    """
    data=Path(data).resolve()
    if not data.is_dir(): raise ValueError('Data directory not found')
    if write and competitions is not None: raise ValueError('Cannot publish a filtered catalog')
    with writer_lock(data):
        report=_build(data,competitions)
        if write:
            if not report['competitions']: raise ValueError('No competitions; refusing to publish empty catalog')
            target=catalog_path(data); temp=None
            try:
                with NamedTemporaryFile(mode='w',encoding='utf-8',dir=target.parent,prefix='.catalog-',delete=False) as f:
                    temp=Path(f.name); json.dump(report,f,ensure_ascii=False,allow_nan=False,separators=(',',':')); f.flush(); os.fsync(f.fileno())
                os.replace(temp,target)
            finally:
                if temp is not None and temp.exists(): temp.unlink()
    return report


def load(data):
    """Read the last catalog snapshot; does not establish current publication pointers."""
    report=json.loads(catalog_path(data).read_text(encoding='utf-8'))
    if report.get('schema_version')!=VERSION or report.get('scope')!='ALL':
        raise ValueError('Invalid catalog schema/scope')
    return report
