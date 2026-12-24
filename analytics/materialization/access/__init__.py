"""Read-only analytical queries over verified current Parquet publications.

No arbitrary SQL, no glob scans, no computation or implicit fallback across jobs.
"""
from dataclasses import dataclass
from pathlib import Path
from contextlib import contextmanager
import math

import pandas as pd

from .. import catalog, storage, multi_rapm
from ..executor import writer_lock
from ..fingerprints import FileDigests
from ..planner import discover
from ..registry import REGISTRY


class AccessError(ValueError):
    pass


@dataclass
class QueryResult:
    frame: pd.DataFrame
    coverage: list[dict]
    job: str
    table: str
    source_freshness: str = 'NOT_CHECKED'

    @property
    def summary(self):
        from collections import Counter
        return dict(Counter(r['availability'] for r in self.coverage))


def _contract(job, table, diagnostics):
    spec = REGISTRY.get(job)
    if spec is None or spec.scope != 'competition' or table not in spec.outputs:
        raise AccessError('Unknown competition job/table')
    if table in spec.quality_tables and not diagnostics:
        raise AccessError('Diagnostic table requires diagnostics=True')
    return spec


def _scope(data, records, competitions):
    if competitions is not None:
        ids = tuple(competitions)
        if not ids or any(type(c) is not int or c <= 0 for c in ids):
            raise AccessError('Explicit positive competition IDs required')
        return sorted(set(ids))
    ids = {c for c, _ in records}
    if (data/'metadata').is_dir():
        ids.update(discover(data))
    # Catalog also covers snapshot-only competitions. Its paths are never used.
    if catalog.catalog_path(data).is_file():
        ids.update(r['competition_id'] for r in catalog.load(data)['competitions'])
    if not ids:
        raise AccessError('No competitions found')
    return sorted(ids)


def _select(data, records, ids, job, table, spec, files, verified):
    coverage, paths, schemas = [], [], []
    diagnostic = table in spec.quality_tables
    for comp in ids:
        r = records.get((comp, job))
        item = dict(competition_id=comp, availability='NOT_MATERIALIZED', rows=None,
                    attempt_status=r.status if r else None, publication_status=None,
                    receipt_sha256=None, reason=r.detail if r else None, missing_columns=[])
        coverage.append(item)
        if r is None:
            continue
        if not r.receipt_path:
            item['availability'] = 'INVALID_PUBLICATION' if r.status == 'COMPLETE' else r.status
            continue
        key = (comp, job)
        try:
            if key not in verified:
                verified[key] = storage._verify(data, r, files)
            pub = verified[key]
            item.update(publication_status=pub.receipt['status'], receipt_sha256=r.receipt_sha256)
            if not pub.latest_attempt_matches:
                item['availability'] = 'PREVIOUS_ONLY'
                continue
            meta = pub.receipt['tables'][table]
            item.update(rows=meta['rows'], reason=pub.receipt['reason'])
            if pub.receipt['status'] == 'UNAVAILABLE' and not diagnostic:
                item['availability'] = 'UNAVAILABLE'
                continue
            if not meta['rows']:
                item['availability'] = 'EMPTY'
                schemas.append(meta['columns'])
                continue
            path = pub.path.parent/meta['file']
            if any(c in str(path) for c in '*?[]'):
                raise AccessError('Glob characters in local path are unsupported')
            item['availability'] = 'DIAGNOSTIC' if diagnostic else 'AVAILABLE'
            paths.append((path, meta, item))
            schemas.append(meta['columns'])
        except (storage.StorageError, AccessError) as exc:
            item.update(availability='INVALID_PUBLICATION', reason=str(exc))
    return coverage, paths, schemas


def _quote(name):
    if not isinstance(name, str) or not name or '\x00' in name:
        raise AccessError('Invalid column name')
    return '"'+name.replace('"','""')+'"'


def _unique_columns(schemas):
    names = list(dict.fromkeys(c for schema in schemas for c in schema))
    if len({c.casefold() for c in names}) != len(names):
        raise AccessError('Case-insensitive column collision across publications')
    return names


def _clauses(names, columns, filters, order_by, limit, offset):
    if isinstance(columns, str):
        raise AccessError('columns must be a sequence, not a string')
    selected = list(names if columns is None else columns)
    if columns is not None and (not selected or len(set(selected)) != len(selected)):
        raise AccessError('Select distinct columns')
    def col(name):
        q = _quote(name)
        if name not in names:
            raise AccessError('Unknown column: '+name)
        return q
    projection = ', '.join(col(c) for c in selected) or '*'
    clauses, params, used = [], [], set(selected if columns is not None else ())
    for name, op, value in filters:
        q = col(name); used.add(name)
        if op in ('is_null','not_null'):
            if value is not None:
                raise AccessError('Null predicates take None')
            clauses.append(q+(' IS NULL' if op=='is_null' else ' IS NOT NULL'))
        elif op in ('=','!=','<','<=','>','>='):
            if type(value) not in (str,int,float,bool) or (type(value) is float and not math.isfinite(value)):
                raise AccessError('Use a finite scalar filter value or an explicit null predicate')
            clauses.append(q+' '+op+' ?'); params.append(value)
        else:
            raise AccessError('Unsupported filter operator')
    order = []
    for name, direction in order_by:
        q=col(name); used.add(name)
        if direction not in ('asc','desc'):
            raise AccessError('Sort direction must be asc or desc')
        order.append(q+' '+direction.upper()+' NULLS LAST')
    if limit is not None and (type(limit) is not int or limit <= 0):
        raise AccessError('limit must be a positive integer or None')
    if type(offset) is not int or offset < 0 or (offset and not order):
        raise AccessError('offset must be nonnegative and requires explicit order_by')
    tail = (' WHERE '+' AND '.join(clauses) if clauses else '')
    tail += (' ORDER BY '+', '.join(order) if order else '')
    if limit is not None:
        tail += ' LIMIT ?'; params.append(limit)
    if offset:
        tail += ' OFFSET ?'; params.append(offset)
    return projection, tail, params, used, selected


def _connect():
    try:
        import duckdb
    except ImportError as exc:
        raise AccessError('DuckDB not installed; run python -m pip install duckdb') from exc
    return duckdb.connect(':memory:', config={'threads':2})


def _check_parquet(paths):
    """Check footer schema/count and reject incompatible non-null column types.

    Arrow null columns (common with missing metrics) may join concrete columns.
    Numeric int/float widening is permitted; text/numeric mixtures are not.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq
    kinds = {}
    for path, meta, item in paths:
        pf = pq.ParquetFile(path)
        try:
            schema = pf.schema_arrow
            if pf.metadata.num_rows != meta['rows'] or schema.names != meta['columns']:
                raise AccessError('Parquet footer mismatch: '+str(path))
            for field in schema:
                t = field.type
                if pa.types.is_null(t): continue
                if pa.types.is_dictionary(t): t=t.value_type
                kind = ('numeric' if pa.types.is_integer(t) or pa.types.is_floating(t) else
                        'string' if pa.types.is_string(t) or pa.types.is_large_string(t) else str(t))
                if field.name in kinds and kinds[field.name] != kind:
                    raise AccessError('Incompatible Parquet types for '+field.name+'; query smaller scopes')
                kinds[field.name] = kind
        finally:
            pf.close()


class AccessSession:
    """Short, exclusive read session; protects pointers against writes/pruning.

    Reuses verification within one session only. Do not retain across UI requests.
    Source data and catalog freshness are not verified; no external mutations allowed.
    """
    def __init__(self, data='data'):
        self.data = Path(data).resolve()
        self.active = False
        self.connection = None

    @contextmanager
    def open(self):
        if self.active:
            raise AccessError('Session already open')
        if not self.data.is_dir():
            raise AccessError('Data directory not found')
        with writer_lock(self.data):
            self.records=storage._records(self.data)
            self.files=FileDigests(); self.verified={}; self.all_ids=None; self.catalog_snapshot=None; self.active=True
            try:
                yield self
            finally:
                try:
                    if self.connection is not None: self.connection.close()
                finally:
                    self.connection=None; self.active=False; self.verified.clear(); self.catalog_snapshot=None; self.all_ids=None

    def multi_rapm(self, cohort, player_id):
        """Retrospective player ratings from an explicitly registered cohort."""
        if not self.active: raise AccessError('Use an open AccessSession')
        return multi_rapm.player(self.data, cohort, player_id)

    def query(self, job, table, *, competitions=None, columns=None, filters=(),
              order_by=(), limit=1000, offset=0, diagnostics=False, require_all=False):
        if not self.active:
            raise AccessError('Use with AccessSession(data).open() as session')
        spec=_contract(job, table, diagnostics)
        if competitions is None:
            if self.all_ids is None: self.all_ids=_scope(self.data,self.records,None)
            ids=self.all_ids
        else: ids=_scope(self.data,self.records,competitions)
        coverage,paths,schemas=_select(self.data,self.records,ids,job,table,spec,self.files,self.verified)
        names=_unique_columns(schemas)
        # No eligible files: still return explicit coverage, not fabricated statistics.
        # Without a known schema, requested column names cannot be validated.
        validation_names=names or list(columns or ()) + [x[0] for x in filters] + [x[0] for x in order_by]
        projection,tail,params,used,selected=_clauses(validation_names,columns,filters,order_by,limit,offset)
        for path,meta,item in paths:
            item['missing_columns']=sorted(used-set(meta['columns']))
        if require_all and any(r['availability'] not in ('AVAILABLE','DIAGNOSTIC','EMPTY') or r['missing_columns'] for r in coverage):
            raise AccessError('Incomplete coverage; inspect query without require_all')
        if not paths:
            return QueryResult(pd.DataFrame(columns=selected),coverage,job,table)
        _check_parquet(paths)
        # Exclude zero-row files from scanning. If an explicitly requested field
        # exists only in those schemas, fail rather than silently omit it.
        live_names=_unique_columns([m['columns'] for _,m,_ in paths])
        absent=set(names)-set(live_names)
        if absent & used or (columns is None and absent):
            raise AccessError('Requested column exists only in empty publications')
        if self.connection is None: self.connection=_connect()
        sql='SELECT '+projection+' FROM read_parquet(?, union_by_name=true, hive_partitioning=false)'+tail
        frame=self.connection.execute(sql,[[str(p) for p,_,_ in paths],*params]).fetchdf()
        return QueryResult(frame,coverage,job,table)

    def catalog_rows(self, index, *, competitions=None):
        """Metadata snapshot, not live coverage. Return (rows, created_utc)."""
        if not self.active: raise AccessError('Session is not open')
        if index not in ('competitions','games','jobs','tables','quality','teams','players','errors','multi_rapm'):
            raise AccessError('Unknown catalog index')
        if self.catalog_snapshot is None: self.catalog_snapshot=catalog.load(self.data)
        report=self.catalog_snapshot
        if index=='multi_rapm' and competitions is not None:
            raise AccessError('Multi-RAPM index is cohort-scoped, not competition-scoped')
        ids=None if competitions is None else set(_scope(self.data,self.records,competitions))
        return pd.DataFrame([r for r in report.get(index,[]) if ids is None or r.get('competition_id') in ids]),report['created_utc']


def query_table(data, job, table, **kwargs):
    with AccessSession(data).open() as session:
        return session.query(job,table,**kwargs)
