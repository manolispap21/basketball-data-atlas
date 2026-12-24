"""Bounded, verified charts and exports for the current grid selection."""
import csv
import io
from dataclasses import dataclass, replace
from .grid_queries import SPECS, grid_query
from .queries import QueryInputError, MAX_ROWS

EXPORT_LIMIT = 1000
CHART_LIMIT = 15


@dataclass(frozen=True)
class Selection:
    rows: list
    coverage: list
    source_freshness: str
    receipt: str
    has_more: bool


def _verify(page, receipt):
    if not isinstance(receipt, str) or not receipt:
        raise QueryInputError('Load a verified table before creating outputs.')
    if (len(page.coverage) != 1 or page.coverage[0].get('receipt_sha256') != receipt
            or page.coverage[0].get('availability') not in ('AVAILABLE', 'EMPTY')
            or page.coverage[0].get('missing_columns')):
        raise QueryInputError('Publication changed, unavailable or incomplete. Reload the table.')


def _base(dataset, competition, request, receipt):
    if not isinstance(receipt, str) or not receipt or request is None:
        raise QueryInputError('Load a verified table before creating outputs.')
    return grid_query(dataset, competition, request)


def numeric_fields(dataset):
    return tuple(c.field for c in SPECS[dataset].columns if c.kind in ('number', 'integer'))


def chart_selection(service, dataset, competition, request, receipt, metric):
    base = _base(dataset, competition, request, receipt)
    if metric not in numeric_fields(dataset):
        raise QueryInputError('Choose a numeric chart metric.')
    order = ((metric, 'desc'),) + tuple((k, 'asc') for k in SPECS[dataset].keys if k != metric)
    # Exclude NULL from ranking, preserving all user filters including blank.
    q = replace(base, offset=0, page_size=CHART_LIMIT, order_by=order,
                filters=base.filters + ((metric, 'not_null', None),))
    page = service.page(q)
    _verify(page, receipt)
    return Selection(page.rows, page.coverage, page.source_freshness, receipt, page.has_more)


def export_selection(service, dataset, competition, request, receipt):
    base = _base(dataset, competition, request, receipt)
    # One verified AccessSession under the original lock, never combine independent sessions.
    queries = tuple(replace(base, offset=start, page_size=MAX_ROWS)
                    for start in range(0, EXPORT_LIMIT, MAX_ROWS))
    pages = service.batch(queries).pages
    if len(pages) != len(queries):
        raise QueryInputError('Incomplete export response.')
    rows = []
    for i, (q, page) in enumerate(zip(queries, pages)):
        _verify(page, receipt)
        if (page.offset != q.offset or len(page.rows) > q.page_size
                or (page.has_more and len(page.rows) != q.page_size)):
            raise QueryInputError('Unexpected export page bounds.')
        if i and ((not pages[i-1].has_more and page.rows)
                  or (pages[i-1].has_more and not page.rows)):
            raise QueryInputError('Inconsistent export pages.')
        rows.extend(page.rows)
    if pages[-1].has_more:
        raise QueryInputError(f'More than {EXPORT_LIMIT:,} matching rows. Narrow the filters; no partial file was exported.')
    return Selection(rows, pages[0].coverage, pages[0].source_freshness, receipt, False)


def _csv_cell(value):
    # CSV formula injection: protect untrusted text; preserve signed numeric values.
    if isinstance(value, str) and (value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n'))):
        return "'" + value
    return value


def csv_content(dataset, competition, selection):
    fields = [c.field for c in SPECS[dataset].columns]
    extra = ['competition_id', 'publication_receipt_sha256', 'source_freshness']
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(extra + fields)
    for row in selection.rows:
        writer.writerow([competition, selection.receipt, selection.source_freshness]
                        + [_csv_cell(row.get(field)) for field in fields])
    # UTF-8 BOM helps Excel recognize Greek and other international names.
    return '\ufeff' + out.getvalue()
