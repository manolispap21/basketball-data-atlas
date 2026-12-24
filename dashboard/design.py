"""Presentation metadata shared by the shell and future pages; no Dash dependency."""
from .routes import resolve_route

NAV_GROUPS = (
    ('Browse', ('/', '/competitions', '/teams', '/players', '/games')),
    ('Analyze', ('/leaders', '/scouting', '/compare', '/rapm')),
    ('Data', ('/data',)),
)
ICONS = {
    '/': 'home', '/competitions': 'trophy', '/teams': 'team', '/players': 'player',
    '/games': 'calendar', '/leaders': 'leaders', '/scouting': 'search',
    '/compare': 'compare', '/rapm': 'impact', '/data': 'database',
}
CATALOG_STATES = {
    'CATALOG_AVAILABLE': ('Snapshot available', 'success'),
    'CATALOG_WARNINGS': ('Catalog warnings', 'warning'),
    'CATALOG_EMPTY': ('Empty catalog', 'warning'),
    'CATALOG_MISSING': ('No local catalog', 'warning'),
    'CATALOG_ERROR': ('Catalog error', 'danger'),
}


def navigation_model(path):
    active = resolve_route(path)
    return tuple((label, tuple((resolve_route(p), ICONS[p], resolve_route(p) == active)
                               for p in paths)) for label, paths in NAV_GROUPS)


def catalog_state(state):
    return CATALOG_STATES.get(state, ('Unknown catalog state', 'warning'))


def format_count(value):
    return '—' if value is None else f'{value:,}'
