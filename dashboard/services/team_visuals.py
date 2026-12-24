"""One bounded, verified batch for team opponent/tactical/shot charts."""
from dataclasses import replace
from .queries import MAX_ROWS, QueryInputError
from .team_opponents import DIMENSIONS, opponent_query
from .competition_overview import publication_token
from ..metric_display import coverage_message

POSITION_VIEWS = ('position_group', 'position_declared')
TACTICAL_VIEWS = ('tactical_event', 'tactical_possession')
TACTICS = {'declared_center': 'Declared center', 'two_bigs': 'Two bigs', 'three_guards': 'Three guards'}
POSITION_METRICS = {'points_per_covered_game': 'PTS / covered GP', 'reb_total_per_covered_game': 'REB / covered GP', 'assists_per_covered_game': 'AST / covered GP', 'fg3_pct': '3P%', 'efg_pct': 'eFG%', 'ts_pct': 'TS%'}
SHOT_METRICS = {'attempt_share_pct': 'Attempt share %', 'efg_pct': 'eFG%', 'points_per_shot': 'Points per shot', 'fga': 'Attempts'}


def visual_queries(comp, org, dimension):
    if not isinstance(dimension, str) or dimension not in DIMENSIONS:
        raise QueryInputError('Unknown shot dimension.')
    views = (*POSITION_VIEWS, *TACTICAL_VIEWS, 'shots_OFF_'+dimension, 'shots_DEF_'+dimension)
    return tuple((v, replace(opponent_query(comp, org, v), page_size=MAX_ROWS)) for v in views)


def load_visuals(service, comp, org, dimension):
    specs = visual_queries(comp, org, dimension)
    batch = service.batch(tuple(q for _, q in specs))
    if len(batch.pages) != len(specs):
        raise QueryInputError('Incomplete team comparison response.')
    datasets = {}; receipts = {}
    for (view, q), page in zip(specs, batch.pages):
        token = publication_token(page)
        msg = coverage_message(page.summary, page.source_freshness, page.coverage)
        if token:
            if q.job in receipts and receipts[q.job] != token:
                raise QueryInputError('Inconsistent job publications; reload team comparisons.')
            receipts[q.job] = token
        if page.has_more:
            msg += ' More than 200 rows; chart omitted rather than truncated.'
        rows = page.rows if token and not page.has_more else []
        seen = set()
        for r in rows:
            if r.get('competition_id') != q.competitions[0] or any(r.get(k) != v for k, _, v in q.filters):
                raise QueryInputError('Unexpected team or filter in comparison response.')
            key = tuple(r.get(k) for k, _ in q.order_by)
            if key in seen:
                raise QueryInputError('Duplicate team comparison identity.')
            seen.add(key)
        datasets[view] = {'rows': rows, 'receipt': token, 'message': msg}
    return {'competition': specs[0][1].competitions[0], 'organisation': org,
            'dimension': dimension, 'datasets': datasets, 'wall_ms': round(batch.total_ms, 1)}
