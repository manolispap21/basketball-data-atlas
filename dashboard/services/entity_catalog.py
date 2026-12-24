"""Read-only bounded discovery over the published metadata snapshot.

No live analytics verification is implied. Retain only projected entity records,
not the raw catalog or analytics rows. Keep compact table coverage metadata.
"""
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
import json
import logging
import unicodedata
from .catalog_status import _parse_summary, _signature
from .competition_families import project_families

LOG = logging.getLogger(__name__)
KINDS = ('competitions', 'teams', 'players', 'games')
PAGE_SIZE = 25
FACETS = ('competition_family','season','competition_id','gender','age','zone','type','schedule_status','snapshot_status')
KEYS = {'competitions': ('competition_id',), 'teams': ('competition_id','organisation_id'),
        'players': ('competition_id','organisation_id','player_id'), 'games': ('competition_id','game_id')}
FIELDS = {'competitions': ('name','code','season','gender','age','type','zone','category_name','schedule_status','snapshot_status','scheduled_games','completed_games'),
          'teams': ('team_name','team_code','games_played'),
          'players': ('first_name','last_name','team_name','team_code','position','jersey','games_played'),
          'games': ('date','status_code','team_a_code','team_b_code','game_statistics_status_code','game_play_by_play_status_code','team_a_organisation_id','team_b_organisation_id')}


def normalize(value):
    value = str(value or '').casefold()
    if value.isascii(): return ' '.join(value.split())
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', value) if not unicodedata.combining(c)).split())


def text(value):
    return str(value) if type(value) in (str,int,float) else ''


def identity(row, kind):
    ids = tuple(row[k] for k in KEYS[kind])
    if any(type(n) is not int or n <= 0 for n in ids):
        raise ValueError('Invalid catalog identity')
    return ids


@dataclass(frozen=True, slots=True)
class Entry:
    kind: str
    ids: tuple
    title: str
    competition: str
    fields: tuple
    search: str

    @property
    def path(self):
        return '/' + self.kind + '/' + '/'.join(map(str,self.ids))


@dataclass(frozen=True, slots=True)
class SearchPage:
    state: str
    message: str
    created_utc: str | None = None
    freshness: str | None = None
    entries: tuple = ()
    total: int = 0
    page: int = 0
    facets: tuple = ()
    competition_choices: tuple = ()
    family_choices: tuple = ()


def _project(report):
    competitions = {}
    result = {}
    for kind in KINDS:
        rows = []
        seen = set()
        for row in report[kind]:
            ids = identity(row, kind)
            if ids in seen: raise ValueError('Duplicate catalog identity')
            seen.add(ids)
            fields = tuple((k,v) for k in FIELDS[kind] if (v:=text(row.get(k))))
            if kind == 'competitions':
                title = text(row.get('name')) or text(row.get('code')) or f'Competition {ids[0]}'
                context = ' · '.join(filter(None, (title,text(row.get('season')),text(row.get('gender')),text(row.get('age')))))
                competitions[ids[0]] = context
            else:
                if ids[0] not in competitions: raise ValueError('Unknown competition reference')
                context = competitions[ids[0]]
                if kind == 'teams': title = text(row.get('team_name')) or text(row.get('team_code'))
                elif kind == 'players': title = ' '.join(filter(None,(text(row.get('first_name')),text(row.get('last_name')))))
                else: title = ' vs '.join(text(row.get(k)) or 'Unknown team' for k in ('team_a_code','team_b_code'))
                title = title or f'{kind[:-1].title()} {ids[-1]}'
            search = normalize(' '.join([title,context,*(v for _,v in fields)]))
            rows.append(Entry(kind,ids,title,context,fields,search))
        result[kind] = tuple(sorted(rows,key=lambda r:(normalize(r.title),r.ids)))
    result["by_id"] = {kind: {r.ids:r for r in result[kind]} for kind in KINDS}
    result["competition_fields"] = {r.ids[0]:dict(r.fields, competition_id=str(r.ids[0])) for r in result["competitions"]}
    # Preserve the source identity; family is only a derived discovery facet.
    for row in report['competitions']:
        f = result['competition_fields'][row['competition_id']]
        f['discipline'] = text(row.get('discipline'))
        if any(k.endswith('_conflicting_values') and v for k,v in row.items()):
            f['_family_conflict'] = True
    family_by_id, result['family_choices'] = project_families(result['competition_fields'], normalize)
    for cid, family in family_by_id.items():
        result['competition_fields'][cid]['competition_family'] = family
    result["facets"] = tuple((k,tuple(sorted({f[k] for f in result["competition_fields"].values() if f.get(k)}, key=lambda v:(normalize(v),v)))) for k in FACETS)
    result["competition_choices"] = tuple((str(r.ids[0]),f"{r.title} · {r.ids[0]}") for r in result["competitions"])
    from .competition_visuals import coverage_projection
    result['table_coverage'] = coverage_projection(report['tables'])
    return result



def _facet_choices(index, filters):
    """Disjunctive facets over competition metadata (exclude the facet itself).

    Keep an incompatible selected value visible so it can be cleared; never
    silently change the user's constraints. No analytics or entity scan.
    """
    if not filters:
        return index['facets'], index['competition_choices'], index['family_choices']
    available = {k: set() for k in FACETS}
    for f in index['competition_fields'].values():
        mismatches = [k for k, v in filters.items() if f.get(k) != v]
        if len(mismatches) > 1:
            continue
        for k in (mismatches if mismatches else FACETS):
            if f.get(k):
                available[k].add(f[k])
    # Selected stale or incompatible values must remain clearable.
    for k, v in filters.items():
        available[k].add(v)
    facets = tuple((k, tuple(sorted(available[k], key=lambda v: (normalize(v), v)))) for k in FACETS)
    def choices(key, kind):
        known = dict(index[key])
        return tuple(sorted(((v, known.get(v, 'Unavailable selection')) for v in available[kind]), key=lambda x: (normalize(x[1]), x[0])))
    return facets, choices('competition_choices', 'competition_id'), choices('family_choices', 'competition_family')


def parse_detail(path):
    if not isinstance(path,str) or not path.startswith('/'): return None
    parts = path.strip('/').split('/')
    if parts[0] not in KEYS or len(parts) != len(KEYS[parts[0]])+1: return None
    if any(not p.isascii() or not p.isdecimal() or len(p)>18 or int(p)<=0 or str(int(p))!=p for p in parts[1:]): return None
    return parts[0], tuple(map(int,parts[1:]))


def schedule_organisation_id(value):
    """Catalog scalar IDs may be integral float strings (CSV nullable columns)."""
    if not isinstance(value,str): return None
    if value.endswith('.0'): value=value[:-2]
    if not value.isascii() or not value.isdecimal() or len(value)>18: return None
    n=int(value)
    return n if n>0 and str(n)==value else None


class EntityCatalog:
    def __init__(self,data_dir):
        self.path=Path(data_dir)/'materialized'/'catalog'/'global_catalog.json'
        self._lock=Lock()
        self._key=None
        self._index=None
        self._status=None

    def _read(self):
        try:
            before=_signature(self.path.stat())
            if self._key == before and self._index is not None: return self._status,self._index
            with self.path.open(encoding='utf-8') as stream: raw=json.load(stream)
            status=_parse_summary(raw)
            index=_project(raw)
            if before != _signature(self.path.stat()): raise OSError('Catalog changed during read')
        except FileNotFoundError:
            self._key=self._index=self._status=None
            return SearchPage('CATALOG_MISSING','No published catalog found.'),None
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError):
            self._key=self._index=self._status=None
            LOG.warning('Could not read entity catalog',exc_info=True)
            return SearchPage('CATALOG_ERROR','Catalog unavailable or invalid; retry after checking the local log.'),None
        self._key,self._index,self._status=before,index,SearchPage(status.state,status.message,status.created_utc,status.source_freshness)
        return self._status,self._index

    def search(self,query='',kind='all',page=0,filters=None):
        if kind not in (*KINDS,'all') or not isinstance(query,str) or len(query)>160 or type(page) is not int or page<0:
            raise ValueError('Invalid search parameters')
        filters = {} if filters is None else filters
        if not isinstance(filters,dict) or any(k not in FACETS or not isinstance(v,str) or not v or len(v)>160 for k,v in filters.items()):
            raise ValueError('Invalid catalog filters')
        tokens=normalize(query).split()
        if len(tokens)>12: raise ValueError('Use at most 12 search terms')
        numeric=tuple((int(t) if t.isascii() and len(t)<=18 and str(int(t))==t else None, ' '+t+' ') for t in tokens if t.isdecimal())
        words=tuple(t for t in tokens if not t.isdecimal())
        with self._lock:
            status,index=self._read()
        if index is None: return status
        allowed = {cid for cid,f in index['competition_fields'].items() if all(f.get(k)==v for k,v in filters.items())} if filters else None
        def matches(row):
            if allowed is not None and row.ids[0] not in allowed: return False
            if numeric and not all((n is not None and n in row.ids) or term in ' '+row.search+' ' for n,term in numeric): return False
            return all(t in row.search for t in words)
        kinds = KINDS if kind=='all' else (kind,)
        if not tokens and not filters and kind!='all':
            entries=index[kind]; total=len(entries)
            if page*PAGE_SIZE>=total: page=0
            return SearchPage(status.state,status.message,status.created_utc,status.freshness,entries[page*PAGE_SIZE:(page+1)*PAGE_SIZE],total,page,index['facets'],index['competition_choices'],index['family_choices'])
        facets, editions, families = _facet_choices(index, filters)
        total=0; selected=[]; first=[]; start=page*PAGE_SIZE
        for k in kinds:
            for row in index[k]:
                if (tokens or filters) and not matches(row): continue
                if total<PAGE_SIZE: first.append(row)
                if start<=total<start+PAGE_SIZE: selected.append(row)
                total+=1
        if page and start>=total: page,selected=0,first
        return SearchPage(status.state,status.message,status.created_utc,status.freshness,tuple(selected),total,page,facets,editions,families)

    def detail(self,kind,ids):
        with self._lock:
            status,index=self._read()
        if index is None: return status,None
        return status,index['by_id'].get(kind,{}).get(ids)

    def edition_choices(self):
        """All exact edition choices with season/gender/age context, one snapshot."""
        with self._lock:
            status,index=self._read()
        if index is None:
            return status, ()
        return status, tuple((str(r.ids[0]), f'{r.competition} · ID {r.ids[0]}') for r in index['competitions'])

    def competition_members(self, competition, kind, offset=0, limit=50, *, complete=False):
        """One metadata snapshot, exact competition match; never text-search IDs."""
        if (type(competition) is not int or competition <= 0 or kind not in ('teams','games')
                or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200):
            raise ValueError('Invalid competition membership request')
        with self._lock:
            status,index=self._read()
        if index is None:
            return status, (), 0
        members = [r for r in index[kind] if r.ids[0] == competition]
        if kind == 'games':
            def key(row):
                date = dict(row.fields).get('date','')
                return (not bool(date), date, row.ids[-1])
            members.sort(key=key)
        if complete:
            from .interactive_tables import complete_members
            if offset: raise ValueError('Complete catalog views start at zero')
            return status, complete_members(members), len(members)
        return status, tuple(members[offset:offset+limit]), len(members)

    def team_members(self, competition, organisation, kind, offset=0, limit=50, *, complete=False):
        """Catalog-only player directory or schedule; exact edition and organisation IDs."""
        if (type(competition) is not int or competition <= 0 or type(organisation) is not int or organisation <= 0
                or kind not in ('players','games') or type(offset) is not int or offset < 0
                or type(limit) is not int or not 1 <= limit <= 200):
            raise ValueError('Invalid team membership request')
        with self._lock:
            status,index=self._read()
        if index is None: return status, (), 0
        if kind == 'players':
            members=[r for r in index[kind] if r.ids[:2]==(competition,organisation)]
        else:
            members=[]
            for r in index['games']:
                if r.ids[0] != competition: continue
                fields=dict(r.fields)
                if organisation in (schedule_organisation_id(fields.get('team_a_organisation_id')),
                                    schedule_organisation_id(fields.get('team_b_organisation_id'))):
                    members.append(r)
            members.sort(key=lambda r:(not bool(dict(r.fields).get('date')),dict(r.fields).get('date',''),r.ids[-1]))
        if complete:
            from .interactive_tables import complete_members
            if offset: raise ValueError('Complete catalog views start at zero')
            return status, complete_members(members), len(members)
        return status,tuple(members[offset:offset+limit]),len(members)

    def player_career(self, player, offset=0, limit=50, *, complete=False):
        """Indexed entries sharing an exact FIBA player ID; never match names."""
        if (type(player) is not int or not 1 <= player < 10**18 or type(offset) is not int or offset < 0
                or type(limit) is not int or not 1 <= limit <= 200):
            raise ValueError('Invalid player career request')
        with self._lock:
            status,index=self._read()
        if index is None: return status, (), 0
        members=[r for r in index['players'] if r.ids[-1]==player]
        # Catalog season is a string label, not a birth date or an inferred year.
        members.sort(key=lambda r:(index['competition_fields'][r.ids[0]].get('season',''),r.ids),reverse=True)
        if complete:
            from .interactive_tables import complete_members
            if offset: raise ValueError('Complete catalog views start at zero')
            return status, complete_members(members), len(members)
        return status,tuple(members[offset:offset+limit]),len(members)

    def player_career_context(self, player):
        """One catalog snapshot for exact player entries and competition facets."""
        if type(player) is not int or not 1 <= player < 10**18:
            raise ValueError('Invalid player career request')
        with self._lock:
            status,index=self._read()
        if index is None: return status, ()
        from .interactive_tables import complete_members
        members=complete_members([r for r in index['players'] if r.ids[-1]==player])
        return status, tuple((r,dict(index['competition_fields'][r.ids[0]])) for r in members)

    def competition_coverage(self, competition):
        if type(competition) is not int or competition <= 0:
            raise ValueError('Invalid competition ID')
        with self._lock:
            status,index=self._read()
        return status, index['table_coverage'].get(competition, ()) if index is not None else ()

    def lineup_labels(self,competition,rows):
        """Display metadata only. One snapshot for the whole block; never change IDs."""
        with self._lock:
            status,index=self._read()
        names = index['by_id']['players'] if index is not None else {}
        from .lineup_labels import label_rows
        return status,label_rows(competition,rows,names,index['by_id']['teams'] if index is not None else {})

    def player_names(self, players):
        """Catalog labels only, exact ID; no implied edition or team link."""
        ids=set(players)
        if len(ids)>200 or any(type(p) is not int or p<=0 for p in ids):
            raise ValueError('Invalid player label request')
        with self._lock:
            _,index=self._read()
        labels={}
        if index is not None:
            for row in index['players']:
                pid=row.ids[-1]
                if pid in ids: labels.setdefault(pid,set()).add(row.title)
        return {p:' / '.join(sorted(names)) for p,names in labels.items()}
