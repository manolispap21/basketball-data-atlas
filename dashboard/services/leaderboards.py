"""Verified, edition-scoped statistical leaderboards; no new analytics computation."""
from dataclasses import dataclass
import math
from .queries import PageQuery, QueryInputError
from .grid_queries import competition_id, TEAM_RATING_SOURCES
from .competition_overview import publication_token
from ..player_display import PLAYER_VIEWS, PLAYER_NOTES

@dataclass(frozen=True)
class Metric:
    kind: str
    job: str
    field: str
    label: str
    group: str
    games: str
    samples: tuple = ()  # (column, label); common minimum for each
    minimum: float = 0
    unit: str = ''
    note: str = ''
    ascending: bool = False

    @property
    def table(self):
        return 'player_competition_stats' if self.kind == 'players' else 'team_competition_stats'

METRICS = {}
def add(m):
    key = m.kind + ':' + m.job + ':' + m.field
    if key in METRICS: return  # same estimated STL rate in two views
    METRICS[key] = m

for kind, job in [('players','players_box'),('teams','teams_box')]:
    for field,label in [('points','Points'),('reb_total','Rebounds'),('reb_offensive','Offensive rebounds'),('reb_defensive','Defensive rebounds'),('assists','Assists'),('steals','Steals'),('blocks','Blocks'),('turnovers','Turnovers'),('fg3_made','Three-pointers made')]:
        add(Metric(kind,job,field+'_per_game',label+' / game','Traditional',field+'_games',ascending=field=='turnovers'))
    if kind=='players':
        for field,label in [('efficiency','Efficiency'),('plus_minus','Plus/minus')]:
            add(Metric(kind,job,field+'_per_game',label+' / game','Traditional',field+'_games'))
    else:
        add(Metric(kind,job,'win_pct','Win percentage','Traditional','games_played',unit='%'))
        add(Metric(kind,job,'opp_points_per_game','Opponent points / game','Traditional','opp_points_games',ascending=True))
        for field,label,attempt in [('fg_pct','FG%','fg_attempted'),('fg2_pct','2P%','fg2_attempted'),('fg3_pct','3P%','fg3_attempted'),('ft_pct','FT%','ft_attempted'),('efg_pct','eFG%','fg_attempted'),('ts_pct','TS%','fg_attempted')]:
            add(Metric(kind,job,field,label,'Shooting','games_played',((attempt,'Published attempts'),),30,'%', 'Minimum GP refers to published team games; attempts are published totals, not a separately matched rate denominator.'))
for dataset,(label,job,rates,_) in PLAYER_VIEWS.items():
    for rate in rates:
        field=rate.field
        minimum=1 if dataset=='player_per40' else 20
        if field=='assist_turnover_ratio': minimum=5
        add(Metric('players',job,field,rate.label,label,field+'_games',((field+'_denominator',rate.denominator),),minimum,'%' if rate.formatter=='bdaPercent' else '',PLAYER_NOTES[dataset],field.startswith('turnovers_') or field=='tov_pct'))
for _,(prefix,job,label) in TEAM_RATING_SOURCES.items():
    for suffix,title,sides,asc in [('ortg','Offensive Rating',('possessions',),False),('drtg','Defensive Rating',('opp_possessions',),True),('net_rating','Net Rating',('possessions','opp_possessions'),False)]:
        add(Metric('teams',job,prefix+'_'+suffix,title,label,prefix+'_games',tuple((prefix+'_'+s,'Offensive possessions' if s=='possessions' else 'Defensive possessions') for s in sides),50,'','Published source-specific ratings; no fallback to another method.',asc))


def metric_for(kind,key):
    if not isinstance(key,str) or key not in METRICS or METRICS[key].kind!=kind:
        raise QueryInputError('Select a valid metric for the selected entity type.')
    return METRICS[key]


def options(kind):
    return [{'label':m.group+' · '+m.label,'value':k} for k,m in METRICS.items() if m.kind==kind]


def threshold(value, *, integer=False):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=10_000_000 or (integer and value!=int(value)):
        raise QueryInputError('Enter a nonnegative finite minimum; games must be whole numbers.')
    return int(value) if integer else value


def query(kind,key,comp,games,minimum,limit):
    m=metric_for(kind,key); comp=competition_id(comp)
    games=threshold(games,integer=True)
    if type(limit) is not int or limit not in (25,50,100,200): raise QueryInputError('Select a valid Top N.')
    keys=('organisation_id','player_id') if kind=='players' else ('organisation_id',)
    names=('team_name','first_name','last_name') if kind=='players' else ('team_name',)
    columns=tuple(dict.fromkeys(('competition_id',*keys,*names,'games_played',m.field,m.games,*(s for s,_ in m.samples))))
    filters=[(m.field,'not_null',None),(m.games,'>=',games)]
    if m.samples:
        minimum=threshold(minimum)
        for s,_ in m.samples:
            filters.extend(((s,'>',0),(s,'>=',minimum)))
    return PageQuery(m.job,m.table,(comp,),columns,((m.field,'asc' if m.ascending else 'desc'),*((k,'asc') for k in keys)),tuple(filters),page_size=limit)


def ranked_rows(page,q,m):
    if not publication_token(page): return []
    if page.job!=q.job or page.table!=q.table or page.offset!=0 or len(page.rows)>q.page_size:
        raise QueryInputError('Unexpected leaderboard result.')
    seen=set(); result=[]; prev=None; rank=0
    for i,r in enumerate(page.rows,1):
        ids=(r.get('organisation_id'),r.get('player_id')) if m.kind=='players' else (r.get('organisation_id'),)
        v=r.get(m.field)
        if r.get('competition_id')!=q.competitions[0] or any(type(n) is not int or n<=0 for n in ids) or ids in seen or type(v) not in (int,float) or not math.isfinite(v):
            raise QueryInputError('Invalid or duplicate leaderboard identity/value.')
        if prev is not None and (v<prev if m.ascending else v>prev): raise QueryInputError('Leaderboard order is inconsistent.')
        seen.add(ids)
        if v!=prev: rank=i
        result.append((rank,r)); prev=v
    return result
