"""Bounded, Dash-independent analytics reads via the existing verified API."""
from dataclasses import dataclass
import json
import math
from pathlib import Path
from threading import Lock
from time import perf_counter

# One coordinator per process, deliberately conservative. Cross-process safety
# is still provided by AccessSession's OS writer lock, never by this mutex.
_GATE = Lock()
MAX_ROWS = 200
MAX_COLUMNS = 64
MAX_COMPETITIONS = 32
MAX_BATCH = 8


class QueryInputError(ValueError):
    pass


class QueryBusy(RuntimeError):
    pass


def _names(values):
    return all(isinstance(v, str) and v and '\x00' not in v and len(v) <= 256 for v in values)


@dataclass(frozen=True)
class PageQuery:
    job: str
    table: str
    competitions: tuple[int, ...]
    columns: tuple[str, ...]
    order_by: tuple[tuple[str, str], ...]
    filters: tuple[tuple[str, str, object], ...] = ()
    page_size: int = 50
    offset: int = 0
    diagnostics: bool = False
    require_all: bool = False

    def __post_init__(self):
        from analytics.materialization.registry import REGISTRY
        if not _names((self.job, self.table)):
            raise QueryInputError('Invalid job or table')
        spec = REGISTRY.get(self.job)
        if spec is None or spec.scope != 'competition' or self.table not in spec.outputs:
            raise QueryInputError('Unknown competition job/table')
        if type(self.diagnostics) is not bool or type(self.require_all) is not bool:
            raise QueryInputError('Invalid diagnostic/coverage switch')
        if self.table in spec.quality_tables and not self.diagnostics:
            raise QueryInputError('Diagnostic table requires explicit permission')
        if not isinstance(self.competitions, tuple) or not 1 <= len(self.competitions) <= MAX_COMPETITIONS or any(type(c) is not int or c <= 0 for c in self.competitions):
            raise QueryInputError('Use 1–32 explicit positive competition IDs')
        object.__setattr__(self, 'competitions', tuple(sorted(set(self.competitions))))
        if not isinstance(self.columns, tuple) or not 1 <= len(self.columns) <= MAX_COLUMNS or not _names(self.columns) or len(set(self.columns)) != len(self.columns):
            raise QueryInputError('Use 1–64 distinct explicit columns')
        if not isinstance(self.order_by, tuple) or not 1 <= len(self.order_by) <= 12:
            raise QueryInputError('Explicit ordering is required for pagination')
        for entry in self.order_by:
            if not isinstance(entry, tuple) or len(entry) != 2 or not _names(entry[:1]) or entry[1] not in ('asc', 'desc'):
                raise QueryInputError('Invalid ordering')
        if len({c for c, _ in self.order_by}) != len(self.order_by):
            raise QueryInputError('Duplicate sort column')
        if not isinstance(self.filters, tuple) or len(self.filters) > 24:
            raise QueryInputError('At most 24 scalar filters')
        for entry in self.filters:
            if not isinstance(entry, tuple) or len(entry) != 3 or not _names(entry[:1]):
                raise QueryInputError('Invalid filter')
            _, op, value = entry
            if op in ('is_null', 'not_null'):
                valid = value is None
            else:
                valid = op in ('=', '!=', '<', '<=', '>', '>=') and type(value) in (str, int, float, bool)
                valid = valid and (type(value) is not float or math.isfinite(value)) and (type(value) is not str or len(value) <= 1024)
            if not valid:
                raise QueryInputError('Invalid filter operator or value')
        if type(self.page_size) is not int or not 1 <= self.page_size <= MAX_ROWS or type(self.offset) is not int or not 0 <= self.offset <= 10_000_000:
            raise QueryInputError('Invalid page size or offset')


@dataclass(frozen=True)
class PageResult:
    rows: list[dict]
    coverage: list[dict]
    summary: dict
    job: str
    table: str
    source_freshness: str
    offset: int
    page_size: int
    has_more: bool
    query_ms: float
    serialization_ms: float


@dataclass(frozen=True)
class BatchResult:
    pages: tuple[PageResult, ...]
    queue_ms: float
    session_open_ms: float
    total_ms: float


class QueryService:
    def __init__(self, data_dir, *, wait_seconds=5.0):
        self.data = Path(data_dir).resolve()
        if not math.isfinite(wait_seconds) or not 0 <= wait_seconds <= 60:
            raise QueryInputError('Invalid queue timeout')
        self.wait_seconds = wait_seconds

    def page(self, request):
        return self.batch((request,)).pages[0]

    def batch(self, requests):
        if not isinstance(requests, (tuple, list)) or not 1 <= len(requests) <= MAX_BATCH or any(not isinstance(q, PageQuery) for q in requests):
            raise QueryInputError('Use 1–8 validated page requests')
        pages, queue_ms, opened_ms, total_ms = self._run(lambda session: tuple(self._read(session, q) for q in requests))
        return BatchResult(pages, queue_ms, opened_ms, total_ms)

    def complete(self, request):
        if not isinstance(request, PageQuery):
            raise QueryInputError('Use a validated page request')
        from .interactive_tables import collect_pages
        result, _, _, _ = self._run(lambda session: collect_pages(request, lambda q: self._read(session, q)))
        return result

    def _run(self, operation, *, session_type=None):
        from analytics.materialization.access import AccessSession, AccessError
        from analytics.materialization.planner import state_path
        start = perf_counter()
        if not _GATE.acquire(timeout=self.wait_seconds):
            raise QueryBusy('Analytics request queue is busy; retry shortly.')
        acquired = perf_counter()
        try:
            # Never create a directory or lock for an uninstalled dataset.
            if not state_path(self.data).is_file():
                raise AccessError('No materialization state found; install or build a local dataset.')
            try:
                with (session_type or AccessSession)(self.data).open() as session:
                    opened = perf_counter()
                    result = operation(session)
            except ValueError as exc:
                if str(exc) == 'Another materialization executor holds the writer lock':
                    raise QueryBusy('Dataset is locked by another reader or update; retry shortly.') from exc
                raise
            return result, (acquired-start)*1000, (opened-acquired)*1000, (perf_counter()-start)*1000
        finally:
            _GATE.release()

    @staticmethod
    def _read(session, q):
        start = perf_counter()
        result = session.query(q.job, q.table, competitions=q.competitions,
                               columns=q.columns, filters=q.filters, order_by=q.order_by,
                               limit=q.page_size+1, offset=q.offset,
                               diagnostics=q.diagnostics, require_all=q.require_all)
        queried = perf_counter()
        # JSON-compatible records; pandas null/NaN/NaT -> null, not zero.
        rows = json.loads(result.frame.iloc[:q.page_size].to_json(
            orient='records', date_format='iso', double_precision=15))
        return PageResult(rows, result.coverage, result.summary, result.job, result.table,
                          result.source_freshness, q.offset, q.page_size,
                          len(result.frame) > q.page_size, (queried-start)*1000,
                          (perf_counter()-queried)*1000)
