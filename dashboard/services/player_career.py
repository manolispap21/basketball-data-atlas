"""Bounded career comparison of exact FIBA identities and verified edition rows."""
import re
from ..player_display import PLAYER_VIEWS, PlayerRate
from ..metric_display import coverage_message
from .queries import PageQuery, QueryInputError, MAX_COMPETITIONS, MAX_ROWS

IDENTITY=('competition_id','organisation_id','player_id')
FACETS=('season','gender','age','type')
UNKNOWN='(Unknown)'
# Counting rates have their own non-null game counts, not necessarily played GP.
BASIC=(('minutes_per_game','MIN/G','seconds_played_games'),('points_per_game','PTS/G','points_games'),
       ('reb_total_per_game','REB/G','reb_total_games'),('assists_per_game','AST/G','assists_games'),
       ('steals_per_game','STL/G','steals_games'),('blocks_per_game','BLK/G','blocks_games'),
       ('turnovers_per_game','TOV/G','turnovers_games'))
BASE=IDENTITY+('games_played','listed_games','team_player_box_coverage_pct')+tuple(k for f,_,g in BASIC for k in (f,g))


def season_key(row):
    s=row['season']; match=re.match(r'^(\d{4})(?!\d)',s)
    return (match is None,int(match.group(1)) if match else 0,s,row['competition_id'],row['organisation_id'])


def context(catalog,pid):
    status,entries=catalog.player_career_context(pid)
    rows=[]
    for r,comp in entries:
        fields=dict(r.fields)
        rows.append(dict(zip(IDENTITY,r.ids),competition=comp.get('name') or r.competition,
                         player=r.title,team=fields.get('team_name') or fields.get('team_code') or UNKNOWN,
                         position=fields.get('position') or UNKNOWN,
                         **{k:comp.get(k) or UNKNOWN for k in FACETS}))
    return status,sorted(rows,key=season_key)


def select(rows,filters,editions=None):
    if set(filters)-set(FACETS) or any(v is not None and not isinstance(v,str) for v in filters.values()):
        raise QueryInputError('Invalid career filters.')
    if editions is not None and (not isinstance(editions,list) or any(type(i) is not int or i<=0 for i in editions)):
        raise QueryInputError('Invalid edition selection.')
    ids=set(editions or [])
    if ids-set(r['competition_id'] for r in rows): raise QueryInputError('Selected edition is no longer indexed. Reopen profile.')
    return [r for r in rows if (not ids or r['competition_id'] in ids) and all(v is None or r[k]==v for k,v in filters.items())]


def queries(pid,rows,view):
    if type(pid) is not int or pid<=0 or view not in PLAYER_VIEWS:
        raise QueryInputError('Invalid player or career rate family.')
    ids=tuple(sorted({r['competition_id'] for r in rows}))
    if not ids or len(ids)>MAX_COMPETITIONS or len(rows)>MAX_ROWS:
        raise QueryInputError(f'Select 1–{MAX_COMPETITIONS} editions and at most {MAX_ROWS} player entries; no partial career rankings.')
    if any(r['player_id']!=pid for r in rows): raise QueryInputError('Unexpected career identity.')
    _,job,rates,_=PLAYER_VIEWS[view]
    advanced=IDENTITY+tuple(r.field+s for r in rates for s in ('','_games','_denominator'))
    def q(job,cols):
        return PageQuery(job,'player_competition_stats',ids,cols,(('competition_id','asc'),('organisation_id','asc'),('player_id','asc')),(('player_id','=',pid),),page_size=MAX_ROWS)
    # Same-job columns fit under 64 and can be verified/read together.
    if job=='players_box': return (q(job,tuple(dict.fromkeys(BASE+advanced))),)
    return (q('players_box',BASE),q(job,advanced))


def validate(page,expected,competitions):
    if page.has_more: raise QueryInputError('Career result exceeds row limit. Narrow the scope.')
    coverage={}
    for c in page.coverage:
        cid=c.get('competition_id')
        if cid not in competitions or cid in coverage: raise QueryInputError('Unexpected career coverage.')
        state=c.get('availability') or 'UNKNOWN'
        if c.get('missing_columns'): state='MISSING_COLUMNS'
        elif state in ('AVAILABLE','EMPTY') and not c.get('receipt_sha256'): state='UNVERIFIED'
        coverage[cid]=state
    if set(coverage)!=competitions: raise QueryInputError('Incomplete edition coverage.')
    verified={}
    seen=set()
    for r in page.rows:
        key=tuple(r.get(k) for k in IDENTITY)
        if key not in expected or key in seen: raise QueryInputError('Unexpected or duplicate career entry. Refresh catalog and retry.')
        seen.add(key)
        if coverage[key[0]]=='AVAILABLE': verified[key]=r
    return coverage,verified


def load(service,catalog,pid,view,filters,editions=None):
    if view not in PLAYER_VIEWS: raise QueryInputError('Unknown career view.')
    status,all_rows=context(catalog,pid)
    if status.created_utc is None: raise QueryInputError(status.message)
    rows=select(all_rows,filters,editions)
    result=dict(player_id=pid,view=view,rows=[],indexed=len(all_rows),selected=len(rows),message=f'Catalog: {status.created_utc} · Catalog freshness: {status.freshness}')
    if not rows:return result
    qs=queries(pid,rows,view)
    expected={tuple(r[k] for k in IDENTITY) for r in rows}; ids=set(qs[0].competitions)
    pages=service.batch(qs).pages
    if len(pages)!=len(qs): raise QueryInputError('Incomplete career query response.')
    bc,b=validate(pages[0],expected,ids)
    ac,a=validate(pages[-1],expected,ids) if len(pages)>1 else (bc,b)
    rates=PLAYER_VIEWS[view][2]
    for r in rows:
        key=tuple(r[k] for k in IDENTITY);cid=key[0]
        # Don't overwrite catalog identity/context with arbitrary publication fields.
        base=b.get(key,{}); adv=a.get(key,{})
        r.update({k:base.get(k) for k in BASE if k not in IDENTITY})
        r.update({rate.field+s:adv.get(rate.field+s) for rate in rates for s in ('','_games','_denominator')})
        r['box_status']='VERIFIED_ROW' if key in b else ('NO_PLAYER_ROW' if bc[cid]=='AVAILABLE' else bc[cid])
        r['rate_status']='VERIFIED_ROW' if key in a else ('NO_PLAYER_ROW' if ac[cid]=='AVAILABLE' else ac[cid])
    result['rows']=rows
    result['message']+=' · '+ ' · '.join(q.job+': '+coverage_message(p.summary,p.source_freshness,p.coverage) for q,p in zip(qs,pages))
    return result


def metrics(view):
    return [(f,l,g,None) for f,l,g in BASIC]+[(r.field,r.label,r.field+'_games',r.field+'_denominator') for r in PLAYER_VIEWS[view][2]]
