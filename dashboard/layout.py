"""Presentation only: no reads or computations of basketball statistics."""
from branding import APP_NAME
from dash import dcc, html
from .routes import resolve_route
from .design import NAV_GROUPS, catalog_state, format_count
from .components.common import metric_card, status_badge, notice, page_header, page_nav, anchored, meta_line
from .components.shell import breadcrumbs, icon, shell
from .components.leaderboards import panel as leaderboard_panel
from .components.scouting_discovery import panel as discovery_panel
from .components.player_similarity import panel as similarity_panel
from .components.comparisons import panel as comparison_panel
from .components.schedule_strength import panel as strength_panel
from .components.single_rapm import panel as rapm_panel
from .components.multi_rapm import panel as multi_rapm_panel
from .components.data_inventory import panel as inventory_panel
from .components.freshness import panel as freshness_panel
from .components.update_workflows import panel as workflow_panel
from .components.catalog_browser import browser, detail_view
from .entity_tabs import resolve_tab
from .services.entity_catalog import KINDS, parse_detail

METRICS = (
    ('competitions', 'Indexed competitions'), ('games', 'Indexed games'),
    ('players', 'Player-competition entries'), ('teams', 'Team-competition entries'),
    ('snapshot_manifests', 'Reconstruction manifests'), ('multi_rapm_cohorts', 'Multi-RAPM cohorts'),
    ('jobs', 'Indexed job entries'), ('tables', 'Indexed table entries'),
)

# Start-from-a-question entries on Home: (path, icon, task, one-line promise).
JOURNEYS = (
    ('/competitions', 'trophy', 'Follow a competition', 'Teams, results and statistical leaders for a season.'),
    ('/players', 'player', 'Look up a player', 'Averages, game log, career and impact in one place.'),
    ('/teams', 'team', 'Understand a team', 'Why it wins or loses: opponents, lineups, rotations.'),
    ('/games', 'calendar', 'Review a game', 'Box score, shot chart, game flow and possessions.'),
    ('/leaders', 'leaders', 'See who leads', 'Rank players or teams on any statistic.'),
    ('/scouting', 'search', 'Discover talent', 'Filter by age, minutes and skills; find similar players.'),
    ('/compare', 'compare', 'Compare side by side', 'Two to four players or teams on the same metrics.'),
    ('/rapm', 'impact', 'Measure player impact', 'RAPM with uncertainty and reliability checks.'),
    ('/data', 'database', 'Check the data', 'What is available, how fresh it is, how to update.'),
)

PAGE_SECTIONS = {
    '/scouting': (('section-discovery', 'Player discovery'), ('section-similarity', 'Player similarity'),
                  ('section-strength', 'Schedule strength')),
    '/rapm': (('section-rapm-single', 'Single competition'), ('section-rapm-multi', 'Multi-competition')),
    '/data': (('section-status', 'Catalog status'), ('section-inventory', 'Inventory'),
              ('section-freshness', 'Freshness'), ('section-updates', 'Updates')),
}


def group_label(path):
    return next((label for label, paths in NAV_GROUPS if path in paths), APP_NAME)


def catalog_panel(status):
    """Full catalog status for the Data Center: state first, counts as a stat strip, provenance last."""
    label, tone = catalog_state(status.state)
    counts = [metric_card(title, status.count(key)) for key, title in METRICS]
    details = [html.P(status.message)]
    if status.created_utc is not None:
        details.extend([meta_line(f'Snapshot: {status.created_utc}',
                                  f'Source freshness: {status.source_freshness}',
                                  'Live publication verification: NOT_PERFORMED',
                                  f"Recorded catalog errors: {status.count('errors'):,}")])
    details.append(html.P('Catalog counts describe indexed entries, not unique career entities or verified live analytics.', className='muted'))
    return html.Section([
        html.Div([html.H2('Local data catalog'), status_badge(label, tone)], className='section-heading'),
        html.Div(counts, className='metrics'),
        html.Div(details, className='status status-' + status.state.lower(), role='status'),
    ], className='page-section')


def status_strip(status):
    """Home: one quiet line (is data available, how much) with the full catalog status one click away."""
    label, tone = catalog_state(status.state)
    if status.created_utc is None:
        summary = status.message
    else:
        summary = ' · '.join(f'{format_count(status.count(key))} {noun}' for key, noun in
                             (('competitions', 'competitions'), ('games', 'games'), ('players', 'player entries')))
    return html.Section([
        html.Div([status_badge(label, tone), html.Span(summary, className='status-summary'),
                  dcc.Link('Data Center', href='/data', className='status-link')], className='status-strip', role='status'),
        html.Details([html.Summary('Catalog details'), catalog_panel(status)], className='catalog-info'),
    ], className='status-block')


def home_shortcuts():
    return html.Section([html.H2('Or start from a question'),
        html.Div([dcc.Link([html.Span(icon(symbol), className='shortcut-icon'),
                            html.Div([html.Strong(title), html.P(description)]),
                            html.Span('›', className='shortcut-arrow', **{'aria-hidden': 'true'})],
                           href=path, className='shortcut') for path, symbol, title, description in JOURNEYS], className='shortcuts'),
    ], className='page-section')


def panels(route_path):
    """Analytical panels of the multi-panel pages, each addressable by an in-page anchor."""
    if route_path == '/leaders':
        return [leaderboard_panel()]
    if route_path == '/compare':
        return [comparison_panel()]
    if route_path == '/scouting':
        return [anchored('section-discovery', discovery_panel()), anchored('section-similarity', similarity_panel()),
                anchored('section-strength', strength_panel())]
    if route_path == '/rapm':
        return [anchored('section-rapm-single', rapm_panel()), anchored('section-rapm-multi', multi_rapm_panel())]
    return []


def render_page(path, status_service, entity_service=None, *, query="", tab=None):
    route = resolve_route(path)
    if route is None:
        return html.Section([breadcrumbs(None), page_header('Page not found', eyebrow=APP_NAME),
                             notice('Route unavailable', 'This route is not available.'),
                             dcc.Link('Return to Home', href='/', className='button button-secondary')], className='page')
    detail = parse_detail(path)
    if detail and entity_service is not None:
        # Entity workspace: one tab of panels at a time (``?tab=all`` shows everything).
        _, row = entity_service.detail(*detail)
        crumb = row.title if row is not None else 'Not available'
        return html.Section([breadcrumbs(route, crumb),
                             detail_view(entity_service, detail, tab=resolve_tab(detail[0], tab))], className='page page-entity')
    is_home = route.path == '/'
    body = [breadcrumbs(route),
            page_header('Explore basketball' if is_home else route.label, route.description,
                        eyebrow=APP_NAME if is_home else group_label(route.path))]
    if entity_service is not None:
        if is_home:
            body.append(browser(query=query))
        elif route.path[1:] in KINDS:
            body.append(browser(route.path[1:]))
    if is_home:
        body.extend([home_shortcuts(), status_strip(status_service.read())])
    if route.path in PAGE_SECTIONS:
        body.insert(2, page_nav(PAGE_SECTIONS[route.path]))
    if route.path == '/data':
        body.extend([anchored('section-status', catalog_panel(status_service.read())),
                     anchored('section-inventory', inventory_panel()),
                     anchored('section-freshness', freshness_panel()),
                     anchored('section-updates', workflow_panel())])
    else:
        body.extend(panels(route.path))
    return html.Section(body, className='page')
