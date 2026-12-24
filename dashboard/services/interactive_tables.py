"""Bounded complete scopes for client-side interactive tables (no partial ranking)."""
from dataclasses import replace, dataclass
import math
from .queries import QueryInputError, MAX_ROWS

MAX_TABLE_ROWS = 2000


def collect_pages(request, read, *, limit=MAX_TABLE_ROWS):
    """Called within ONE verified session. The last query detects overflow."""
    if request.offset != 0 or type(limit) is not int or not 1 <= limit <= MAX_TABLE_ROWS:
        raise QueryInputError('Invalid complete-table request.')
    from .competition_overview import publication_token
    first = None
    rows = []
    offset = 0
    query_ms = serialization_ms = 0.0
    while True:
        p = read(replace(request, offset=offset, page_size=min(MAX_ROWS, limit-offset)))
        token = publication_token(p)
        if first is None:
            first = p
            if not token:
                return replace(p, rows=[], has_more=False)
        elif token != publication_token(first):
            raise QueryInputError('Publication changed during table read. Reload the view.')
        rows.extend(p.rows)
        query_ms += p.query_ms
        serialization_ms += p.serialization_ms
        if len(rows) > limit or (p.has_more and len(rows) == limit):
            raise QueryInputError(f'More than {limit:,} rows in this view. No partial table displayed.')
        if not p.has_more:
            return replace(first, rows=rows, has_more=False, query_ms=query_ms, serialization_ms=serialization_ms)
        if len(p.rows) != p.page_size:
            raise QueryInputError('Incomplete table page. Reload the view.')
        offset = len(rows)


class CompleteRead:
    """Adapter retaining existing per-view validation and query contracts."""
    def __init__(self, service):
        self.service = service

    def page(self, request):
        return self.service.complete(request)


def complete_members(members):
    if len(members) > MAX_TABLE_ROWS:
        raise QueryInputError(f'More than {MAX_TABLE_ROWS:,} indexed entries. No partial table displayed.')
    return tuple(members)


@dataclass(frozen=True)
class NumericCell:
    raw: object
    label: str


def num(raw, label):
    """Raw numeric sort/filter value, distinct from formatted cell label."""
    if isinstance(raw, str):  # catalog metadata uses scalar strings
        try:
            raw = float(raw)
        except (ValueError, OverflowError):
            raw = None
    if type(raw) not in (int,float) or not math.isfinite(raw):
        raw = None
    return NumericCell(raw, str(label))


