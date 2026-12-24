"""Bounded read-only dashboard adapter for the existing similarity engine."""
from dataclasses import dataclass
import json
from analytics.player_similarity import FEATURES, RESULT, DETAIL
from .queries import QueryInputError
from .grid_queries import competition_id

MAX_EDITIONS = 16
TOP = (10, 25, 50)
COVERAGE = (.8, .9, 1.)


def player_id(value):
    if isinstance(value, str) and 1 <= len(value) <= 18 and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 1 <= value < 10**18:
        raise QueryInputError('Invalid player ID.')
    return value


@dataclass(frozen=True)
class SimilarityQuery:
    competition: int
    player: int
    editions: tuple
    mode: str
    position: str
    top: int
    coverage: float


def request(target, extra, mode, position, top, coverage):
    if not isinstance(target, str) or len(target) > 40 or target.count(':') != 1:
        raise QueryInputError('Select a target player-edition entry.')
    c, p = target.split(':')
    c, p = competition_id(c), player_id(p)
    if extra is None: extra = []
    if not isinstance(extra, (tuple,list)) or len(extra) > MAX_EDITIONS:
        raise QueryInputError('Select at most 16 editions including the target.')
    ids = tuple(sorted({c, *(competition_id(x) for x in extra)}))
    if len(ids) > MAX_EDITIONS:
        raise QueryInputError('Select at most 16 editions including the target.')
    if not isinstance(mode, str) or mode not in FEATURES or position not in ('family','exact','any'):
        raise QueryInputError('Invalid similarity mode or position filter.')
    if type(top) is not int or top not in TOP or type(coverage) not in (int,float) or coverage not in COVERAGE:
        raise QueryInputError('Invalid result limit or feature coverage.')
    return SimilarityQuery(c,p,ids,mode,position,top,float(coverage))


def target_options(entries):
    """Catalog-only options. A player with two teams is one edition profile."""
    result = {}
    for r in entries:
        c, _, p = r.ids
        key = f'{c}:{p}'
        result.setdefault(key,dict(label=f'{r.title} · {r.competition} · ID {p}',value=key))
    return list(result.values())


def load(service, q):
    from analytics.materialization.search import SearchSession
    if not isinstance(q, SimilarityQuery): raise QueryInputError('Invalid similarity request.')
    # Revalidate even direct construction of the dataclass.
    checked = request(f'{q.competition}:{q.player}',q.editions,q.mode,q.position,q.top,q.coverage)
    if checked != q: raise QueryInputError('Invalid normalized similarity request.')
    def read(session):
        a,d,meta = session.similarity(q.competition,q.player,competitions=q.editions,
                                    mode=q.mode,position=q.position,top=q.top,min_coverage=q.coverage)
        if tuple(a.columns)!=RESULT or tuple(d.columns)!=DETAIL or len(a)>q.top or len(d)!=len(a)*len(FEATURES[q.mode]):
            raise QueryInputError('Unexpected similarity result schema or size.')
        rows=json.loads(a.to_json(orient='records',double_precision=15))
        details=json.loads(d.to_json(orient='records',double_precision=15))
        if any(r['player_id']==q.player or r['competition_id'] not in q.editions for r in rows):
            raise QueryInputError('Unexpected candidate identity.')
        expected={(r['competition_id'],r['player_id'],f) for r in rows for f in FEATURES[q.mode]}
        if len(expected)!=len(details) or expected!={(r['competition_id'],r['player_id'],r['metric']) for r in details}:
            raise QueryInputError('Unexpected feature details.')
        if set(map(int,meta['receipt_sha256'])) | set(map(int,meta['skipped_competitions'])) != set(q.editions):
            raise QueryInputError('Incomplete edition coverage.')
        return dict(rows=rows,details=details,meta=meta)
    result,_,_,_=service._run(read,session_type=SearchSession)
    return result
