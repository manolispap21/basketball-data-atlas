"""Stable top-level routes; entity routes arrive with the catalog pages."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    path: str
    label: str
    description: str
    milestone: str


ROUTES = (
    Route('/', 'Home', 'Search players, teams, competitions and games, or pick a place to start.', '5.3'),
    Route('/competitions', 'Competitions', 'Find a tournament or league season, then explore its teams, games and leaders.', '5.3–5.4'),
    Route('/teams', 'Teams', 'Open a team to see how it performs and why.', '5.3–5.5'),
    Route('/players', 'Players', 'Look up a player’s statistics, game log, career and impact.', '5.3–5.6'),
    Route('/games', 'Games', 'Box scores, play-by-play, game flow, lineups and possessions.', '5.3–5.7'),
    Route('/leaders', 'Leaders', 'Who leads a competition in any statistic.', '5.9'),
    Route('/scouting', 'Scouting', 'Discover players by criteria, find similar players and check schedule strength.', '5.9'),
    Route('/compare', 'Compare', 'Put two to four players or teams side by side.', '5.9'),
    Route('/rapm', 'Player impact', 'RAPM: who helps their team win, with uncertainty and reliability checks.', '5.10'),
    Route('/data', 'Data Center', 'Check what data is available and how fresh it is; manage updates.', '5.11'),
)
_BY_PATH = {r.path: r for r in ROUTES}


def resolve_route(path):
    if path is None or path == '':
        path = '/'
    if not isinstance(path, str) or not path.startswith('/'):
        return None
    base = _BY_PATH.get(path.rstrip('/') or '/')
    if base is not None:
        return base
    from .services.entity_catalog import parse_detail
    detail = parse_detail(path)
    return _BY_PATH.get('/' + detail[0]) if detail else None
