"""Application chrome. No data access and no external assets."""
from dash import dcc, html
from branding import APP_NAME
from ..design import navigation_model
from ..glossary import grouped


def icon(name):
    return html.Span(className='ui-icon icon-' + name, **{'aria-hidden': 'true'})


def navigation_items(path):
    return [html.Div([
        html.Div(group, className='nav-heading'),
        html.Ul([
            html.Li(dcc.Link([icon(symbol), html.Span(route.label)], href=route.path,
                             className='nav-link' + (' is-active' if active else '')),
                    **({'aria-current': 'page'} if active else {}))
            for route, symbol, active in entries
        ], className='nav-list'),
    ], className='nav-group') for group, entries in navigation_model(path)]


def breadcrumbs(route, current=None):
    """Home / Section / Current page. ``current`` names an entity page (player, team, game…)."""
    if route is not None and route.path == '/':
        children = [html.Span('Home', **{'aria-current': 'page'})]
    elif route is not None and current:
        children = [dcc.Link('Home', href='/'), html.Span('/', className='crumb-divider', **{'aria-hidden': 'true'}),
                    dcc.Link(route.label, href=route.path), html.Span('/', className='crumb-divider', **{'aria-hidden': 'true'}),
                    html.Span(current, **{'aria-current': 'page'})]
    else:
        children = [dcc.Link('Home', href='/'), html.Span('/', className='crumb-divider', **{'aria-hidden': 'true'}),
                    html.Span(route.label if route else 'Not found', **{'aria-current': 'page'})]
    return html.Nav(children, className='breadcrumbs', **{'aria-label': 'Breadcrumb'})


def theme_picker():
    return html.Fieldset([
        html.Legend('Appearance', className='sr-only'),
        dcc.RadioItems(id='theme-choice', options=[{'label': 'Dark', 'value': 'dark'}, {'label': 'Light', 'value': 'light'}],
                       value='dark', persistence='bda-theme-v1', persistence_type='local',
                       className='theme-options', labelClassName='theme-option', inputClassName='theme-radio'),
    ], className='theme-picker')


def glossary_drawer():
    """Definitions available from every page. Static HTML: open/close and filtering need no server callback."""
    groups = []
    for group, terms in grouped():
        groups.append(html.Section([
            html.H3(group),
            html.Dl([html.Div([html.Dt([html.Strong(t.label), html.Span(t.summary, className='glossary-summary')]),
                               html.Dd(t.detail)], className='glossary-item',
                              **{'data-glossary-text': ' '.join((t.label, t.summary, t.detail, *t.aliases)).casefold()})
                     for t in terms])], className='glossary-group'))
    return html.Details([
        html.Summary([icon('help'), html.Span('Glossary')], className='button button-ghost',
                     title='What do Net Rating, TS%, On/Off or RAPM mean?'),
        html.Div([
            html.Div([html.H2('Glossary'), html.P('Plain-language definitions of the statistics used in this app.', className='muted')],
                     className='glossary-head'),
            html.Label([html.Span('Find a term', className='sr-only'),
                        dcc.Input(id='glossary-filter', type='search', placeholder='Find a term, e.g. “Net Rating”', maxLength=60,
                                  className='catalog-input')], **{'data-glossary-filter': 'true'}),
            html.P('No matching term.', className='muted glossary-empty', hidden=True),
            html.Div(groups, className='glossary-groups')], className='glossary-panel')],
        className='glossary')


def shell():
    return html.Div([
        dcc.Location(id='dashboard-url', refresh='callback-nav'),
        html.A('Skip to content', href='#main-content', className='skip-link'),
        html.Header([
            dcc.Link([html.Img(src='/assets/brand-icon.png', alt='', className='brand-mark'),
                      html.Span([html.Span(APP_NAME, className='brand-title'),
                                 html.Span('Independent analytics', className='brand-subtitle')], className='brand-text')],
                     href='/', className='brand'),
            html.Div([html.Label('Search players, teams, competitions and games', htmlFor='header-search-query', className='sr-only'),
                      dcc.Input(id='header-search-query', type='search', maxLength=160, placeholder='Search players, teams, competitions, games…',
                                className='catalog-input'),
                      html.Button([icon('find'), html.Span('Search')], id='header-search-submit', n_clicks=0, type='button', className='button button-primary',
                                  title='Search competitions, teams, players and games')],
                     className='header-search', role='search', **{'aria-label': 'Global search'}),
            html.Div([glossary_drawer(), theme_picker(),
                      html.Button([icon('refresh'), html.Span('Refresh catalog', className='sr-only')], id='refresh-catalog', n_clicks=0, type='button',
                                  className='button button-ghost button-icon', title='Reload catalog metadata if changed; does not collect or recompute data',
                                  **{'aria-label': 'Refresh catalog'})], className='header-actions'),
        ], className='header'),
        html.Div([
            html.Aside(html.Nav(navigation_items('/'), id='main-navigation', className='navigation',
                                **{'aria-label': 'Main navigation'}), className='sidebar'),
            html.Main(dcc.Loading(html.Div(id='page-content'), type='default', color='#ff8a3d', delay_show=180),
                      className='content', id='main-content', tabIndex=-1),
        ], className='workspace'),
        html.Footer([html.Span([html.Span(className='local-dot'), 'Local workspace · works offline']),
                     html.Span('Independent research software. Supports FIBA data; not affiliated with or endorsed by FIBA.', className='muted')], className='footer'),
    ], id='dashboard-shell', className='app theme-dark')
