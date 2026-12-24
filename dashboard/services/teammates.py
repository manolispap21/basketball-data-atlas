"""Bounded, verified teammate combinations and symmetric pair matrices."""
import json
from dataclasses import replace
from .lineup_explorer import lineup_query, validate_page, positive
from .queries import QueryInputError, MAX_ROWS
from .grid_queries import block_status

METRICS={'net_rating':'Net Rating','ortg':'Offensive Rating','drtg':'Defensive Rating','minutes':'Shared minutes','plus_minus':'Plus/minus'}
MAX_MATRIX_PLAYERS=64


def load_teammates(service, comp, org, player, size, method, minutes, possessions):
    positive(org)
    if player is not None: positive(player)
    if player is None and size!=2: raise QueryInputError('Team heatmaps require pairs.')
    config=dict(scope='teams',org=org,game=0,size=size,method=method,minutes=minutes,possessions=possessions,players=None,period=None)
    q=replace(lineup_query(comp,config,dict(startRow=0,endRow=50)),page_size=MAX_ROWS)
    page=service.complete(q)
    if page.has_more: raise QueryInputError('Incomplete teammate read; narrow the sample.')
    receipt=validate_page(page,q)
    rows=[r for r in page.rows if player is None or player in json.loads(r['players'])] if receipt else []
    return rows,block_status(page),receipt


def matrix(rows, player, method, metric):
    from .lineup_explorer import METHODS, exact_players
    from .queries import QueryInputError
    if method not in METHODS or metric not in METRICS: raise QueryInputError('Invalid heatmap metric or method.')
    field=metric if metric in ('minutes','plus_minus') else method+'_'+metric
    pairs={}; ids=set()
    for r in rows:
        raw=r.get('players')
        try:
            a,b=json.loads(raw)
            if exact_players([a,b],2)!=raw: raise ValueError()
        except (ValueError,TypeError,RecursionError): raise QueryInputError('Invalid pair identity.') from None
        if (a,b) in pairs: raise QueryInputError('Duplicate pair.')
        pairs[a,b]=r; ids.update((a,b))
    if len(ids)>MAX_MATRIX_PLAYERS: raise QueryInputError('Too many players for a heatmap; increase the sample thresholds.')
    x=sorted(ids-{player} if player is not None else ids)
    y=[player] if player is not None and x else x
    z=[]; samples=[]
    for a in y:
        values=[]; detail=[]
        for b in x:
            r=pairs.get(tuple(sorted((a,b)))) if a!=b else None
            values.append(r.get(field) if r else None)
            detail.append([r.get(k) for k in ('minutes',method+'_off_possessions',method+'_def_possessions','games')] if r else [None]*4)
        z.append(values);samples.append(detail)
    return x,y,z,samples
