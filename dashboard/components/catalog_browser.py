"""Catalog discovery and entity workspaces; no access to live basketball statistics."""
from dash import Input, Output, State, ctx, dcc, html
from ..services.entity_catalog import KINDS,PAGE_SIZE,KEYS,FACETS
from ..entity_tabs import ALL, resolve_tab, sections_for, tabs_for
from .common import notice, chip, meta_line

LABELS = {'all':'All entities','competitions':'Competitions','teams':'Teams','players':'Players','games':'Games'}
KIND_NAMES = {'competitions':'Competition','teams':'Team','players':'Player','games':'Game'}
FACET_LABELS = {'competition_family':'Competition','competition_id':'Edition (ID)','zone':'Region','age':'Age category',
                'schedule_status':'Schedule status','snapshot_status':'Snapshot status'}
CHIP_FIELDS = {'competitions':(('season','Season'),('gender','Gender'),('age','Age'),('zone','Region'),('type','Type')),
               'teams':(('team_code','Code'),),
               'players':(('team_name','Team'),('position','Position'),('jersey','#'),('games_played','Indexed GP')),
               'games':(('date','Date'),('status_code','Status'))}


def facet_label(key):
    return FACET_LABELS.get(key,key.replace('_',' ').title())


def browser(kind='all', query=''):
    one_kind = kind != 'all'
    return html.Section([
        html.H2('Global search' if kind=='all' else 'Browse '+LABELS[kind].lower()),
        html.P('Search names, team codes, competition names or IDs. Results come from the local catalog; open one to see its statistics.',className='muted'),
        html.Div([
            html.Label(['Search',dcc.Input(id='catalog-query',type='text',value=query,maxLength=160,debounce=True,placeholder='e.g. EuroBasket 2025, Greece, Antetokounmpo',className='catalog-input')],className='search-field'),
            html.Label(['Entity type',dcc.Dropdown(id='catalog-kind',options=[{'label':LABELS[k],'value':k} for k in ('all',*KINDS)],value=kind,clearable=False,disabled=one_kind,className='catalog-select')],
                       className='type-field',style={'display':'none'} if one_kind else None),
        ],className='catalog-controls search-bar'),
        html.Details([
            html.Summary([html.Span('Filters'),html.Span(id='catalog-filter-summary',className='filter-count'),html.Span('season, gender, age category, region…',className='muted filter-hint')],className='filter-summary'),
            html.Div([html.Label([facet_label(k),dcc.Dropdown(id='catalog-filter-'+k,options=[],value=None,clearable=True,placeholder='Any',className='catalog-select')]) for k in FACETS],className='catalog-facets'),
            html.Div([html.Button('Reset filters',id='catalog-reset-filters',n_clicks=0,type='button',className='button button-secondary')],className='catalog-filter-actions'),
            html.P('Filter choices narrow according to the other selected competition filters. Clear an incompatible selection or reset filters. Search text does not constrain dropdown options.',className='muted'),
            html.P('Competition groups editions by published name and metadata (derived, not an official family ID). Season narrows the group; Edition (ID) is optional and exact. Clear Edition (ID) to browse other seasons.',className='muted'),
        ],className='filters-panel'),
        html.P('Press Enter or leave the search field to apply.',className='muted search-hint'),
        dcc.Store(id='catalog-page',data=0),
        dcc.Loading(html.Div(id='catalog-results'),delay_show=180),
        html.Div([html.Button('Previous',id='catalog-prev',n_clicks=0,disabled=True,className='button'),html.Span(id='catalog-page-label',role='status'),html.Button('Next',id='catalog-next',n_clicks=0,disabled=True,className='button')],className='catalog-pagination')
    ],className='page-section catalog-browser')


def idle_state(result):
    if result.created_utc is None: return notice('Catalog unavailable',result.message)
    return html.Div([html.Strong('Start with a name'),
                     html.P(f'Type a player, team, competition or game above to search {result.total:,} catalog entries, or use the shortcuts below.',className='muted')],className='empty-state')


def render_results(result):
    if result.created_utc is None: return notice('Catalog unavailable',result.message)
    items=[]
    for row in result.entries:
        f=dict(row.fields)
        detail = {'competitions':f.get('schedule_status',''), 'teams':f.get('team_code',''), 'players':' · '.join(filter(None,(f.get('team_name'),f.get('position')))), 'games':' · '.join(filter(None,(f.get('date'),f.get('status_code'))))}[row.kind]
        items.append(html.Li(dcc.Link([html.Div([html.Strong(row.title),html.Span(LABELS[row.kind],className='catalog-kind-tag')],className='catalog-result-heading'),html.Div(row.competition,className='muted'),html.Div(' · '.join(filter(None,(detail,'IDs: '+ ' / '.join(map(str,row.ids))))),className='muted catalog-id')],href=row.path,className='catalog-result')))
    return html.Div([html.P(f'{result.total:,} matching entries · Snapshot: {result.created_utc} · Source freshness: {result.freshness}. Live publication verification: NOT_PERFORMED.',className='meta',role='status'),html.P(result.message,className='muted') if result.state=='CATALOG_WARNINGS' else None,html.Ul(items,className='catalog-results') if items else notice('No matching entries','Try different search terms, clear an incompatible filter or reset filters.')])


def section_builders(service,row):
    """Ordered ``(key, heading, builder)`` triples for one entity. Builders are lazy: a tab only constructs its own panels."""
    from .analytics_grid import preview
    from .competition_overview import panel
    from .competition_visuals import panel as comparisons
    from .team_profile import panel as team_panel
    from .team_trends import panel as trends_panel
    from .team_opponents import panel as opponents_panel
    from .team_visuals import panel as visuals_panel
    from .competition_visuals import coverage_panel
    from .lineup_explorer import panel as lineup_panel
    from .teammates import panel as teammates_panel
    from .player_impact import panel as impact_panel
    from .rotation import panel as rotation_panel
    from .possession_explorer import panel as possession_panel
    from .playmaking import panel as playmaking_panel
    from .clutch import panel as clutch_panel
    from .tactical_splits import panel as tactical_panel
    from .reconstruction_detail import panel as snapshot_panel
    from .schedule_strength import panel as strength_panel
    from .single_rapm import panel as rapm_panel
    from .impact_profiles import panel as combined_impact_panel
    kind=row.kind
    if kind=='competitions':
        return [('competition-overview','Competition overview',lambda:panel(row)),
                ('competition-statistics','Statistics tables',lambda:preview(row.ids[0])),
                ('competition-comparisons','Comparisons & coverage',lambda:comparisons(row.ids[0],service)),
                ('competition-lineups','Lineup combinations',lambda:lineup_panel(row,service)),
                ('competition-matchups','Lineup matchups',lambda:lineup_panel(row,service,matchup=True)),
                ('competition-possessions','Possessions',lambda:possession_panel(row)),
                ('competition-playmaking','Playmaking',lambda:playmaking_panel(row)),
                ('competition-clutch','Clutch',lambda:clutch_panel(row)),
                ('competition-strength','Opponent context',lambda:strength_panel(row)),
                ('competition-rapm','RAPM & APM',lambda:rapm_panel(row))]
    if kind=='games':
        from .game_profile import panel as game_panel
        from .game_pbp import panel as pbp_panel
        from .game_flow import panel as flow_panel
        from .game_quality import panel as quality_panel
        return [('game-box','Box scores',lambda:game_panel(row)),
                ('game-pbp','Play-by-play',lambda:pbp_panel(row)),
                ('game-flow','Game flow & shots',lambda:flow_panel(row)),
                ('game-quality','Quality checks',lambda:quality_panel(row)),
                ('game-lineups','Lineup combinations',lambda:html.Div([lineup_panel(row,service),lineup_panel(row,service,matchup=True)])),
                ('game-impact','On/Off & on-court',lambda:impact_panel(row)),
                ('game-rotation','Rotations',lambda:rotation_panel(row)),
                ('game-possessions','Possessions',lambda:possession_panel(row)),
                ('game-playmaking','Playmaking',lambda:playmaking_panel(row)),
                ('game-clutch','Clutch',lambda:clutch_panel(row)),
                ('game-snapshot','Reconstruction details',lambda:snapshot_panel(row)),
                ('game-strength','Opponent context',lambda:strength_panel(row))]
    if kind=='players':
        from .player_profile import panel as player_panel
        from .player_trends import panel as player_trends_panel
        from .player_career import panel as career_panel
        from .player_visuals import panel as player_visuals_panel
        from .player_similarity import panel as similarity_panel
        return [('player-summary','Profile & game log',lambda:player_panel(row)),
                ('player-trends','Advanced statistics & trends',lambda:player_trends_panel(row)),
                ('player-career','Career analytics & development',lambda:career_panel(row,service)),
                ('player-visuals','Player visualizations',lambda:player_visuals_panel(row)),
                ('player-teammates','Teammates',lambda:teammates_panel(row)),
                ('player-impact','On/Off & on-court',lambda:impact_panel(row)),
                ('player-rotation','Rotations',lambda:rotation_panel(row)),
                ('player-playmaking','Playmaking',lambda:playmaking_panel(row)),
                ('player-clutch','Clutch',lambda:clutch_panel(row)),
                ('player-tactical','W/L splits',lambda:tactical_panel(row,service)),
                ('player-similarity','Player similarity',lambda:similarity_panel(row)),
                ('player-strength','Opponent-adjusted shooting',lambda:strength_panel(row)),
                ('player-rapm','RAPM & APM',lambda:rapm_panel(row)),
                ('player-combined-impact','Combined impact',lambda:combined_impact_panel(row)),
                ('player-coverage','Data coverage',lambda:html.Div([html.P('Competition-wide catalog coverage (not player-specific).',className='muted'),coverage_panel(service,row.ids[0])]))]
    return [('team-summary','Profile & game log',lambda:team_panel(row)),
            ('team-trends','Advanced statistics & trends',lambda:trends_panel(row)),
            ('team-opponents','Opponent & tactical analysis',lambda:opponents_panel(row)),
            ('team-comparisons','Team comparisons',lambda:visuals_panel(row)),
            ('team-lineups','Lineup combinations',lambda:html.Div([lineup_panel(row,service),lineup_panel(row,service,matchup=True),teammates_panel(row)])),
            ('team-impact','On/Off & on-court',lambda:impact_panel(row)),
            ('team-rotation','Rotations',lambda:rotation_panel(row)),
            ('team-possessions','Possessions',lambda:possession_panel(row)),
            ('team-playmaking','Playmaking',lambda:playmaking_panel(row)),
            ('team-clutch','Clutch',lambda:clutch_panel(row)),
            ('team-tactical','Tactical splits',lambda:tactical_panel(row,service)),
            ('team-strength','Schedule strength',lambda:strength_panel(row)),
            ('team-coverage','Data coverage',lambda:html.Div([html.P('Competition-wide catalog coverage (not team-specific).',className='muted'),coverage_panel(service,row.ids[0])]))]


def entity_header(row,status,links):
    chips=[]
    fields=dict(row.fields)
    for key,label in CHIP_FIELDS[row.kind]:
        if fields.get(key): chips.append(chip(label,fields[key]))
    return html.Header([
        html.Div([html.Div(KIND_NAMES[row.kind],className='eyebrow'),html.H1(row.title),html.P(row.competition,className='page-description')],className='page-heading'),
        html.Div(chips,className='chips') if chips else None,
        html.Div(links,className='page-actions')],className='page-header entity-header')


def entity_tabs(row,active,base):
    """URL-driven tabs: every tab is a plain link, so the browser's Back button and shared links keep working.
    The current tab is flagged with aria-current on its list item (the same pattern as the sidebar navigation)."""
    def item(label,key,blurb,*,extra=''):
        current=key==active
        link=dcc.Link(label,href=f'{base}?tab={key}',className='tab'+extra+(' is-active' if current else ''))
        return html.Li(link,title=blurb,className='tab-item'+(' tab-item-all' if extra else ''),**({'aria-current':'page'} if current else {}))
    items=[item(tab.label,tab.key,tab.blurb) for tab in tabs_for(row.kind)]
    items.append(item('All sections',ALL,'Show every section on one long page',extra=' tab-all'))
    return html.Nav(html.Ul(items),className='tabs',**{'aria-label':KIND_NAMES[row.kind]+' sections'})


def _open_first(node):
    """Open the first disclosure panel on a focused tab so it never starts as a wall of closed accordions.
    Opening only shows controls: every analytical panel still loads on an explicit click."""
    if isinstance(node,html.Details):
        node.open=True
        return True
    children=getattr(node,'children',None)
    for child in (children if isinstance(children,(list,tuple)) else [children]):
        if child is not None and not isinstance(child,(str,int,float)) and _open_first(child):
            return True
    return False


def detail_view(service,detail,tab=None):
    """Entity workspace. ``tab=None`` renders every section (complete page); a tab key renders only that tab's panels."""
    status,row=service.detail(*detail)
    if row is None: return notice('Entry unavailable',status.message if status.created_utc is None else 'This identity is not in the published catalog.')
    links=[dcc.Link('Back to '+LABELS[row.kind],href='/'+row.kind,className='button button-secondary')]
    if row.kind!='competitions': links.append(dcc.Link('Open competition',href=f'/competitions/{row.ids[0]}',className='button button-secondary'))
    if row.kind=='players': links.append(dcc.Link('Open team',href=f'/teams/{row.ids[0]}/{row.ids[1]}',className='button button-secondary'))
    builders=section_builders(service,row)
    labels={key:label for key,label,_ in builders}
    make={key:build for key,_,build in builders}
    tabbed=tab is not None
    active=resolve_tab(row.kind,tab) if tabbed else ALL
    shown=[key for key,_,_ in builders] if active==ALL else list(sections_for(row.kind,active))
    base=f'/{row.kind}/'+'/'.join(map(str,row.ids))
    body=[]
    if tabbed:
        body.append(entity_tabs(row,active,base))
        current=next((t for t in tabs_for(row.kind) if t.key==active),None)
        if current is not None: body.append(html.P(current.blurb,className='tab-blurb muted'))
    elif row.kind!='competitions':
        body.append(html.Nav([html.A(labels[k],href='#'+k,className='button button-secondary') for k in shown],className='team-section-nav',**{'aria-label':KIND_NAMES[row.kind]+' sections'}))
    for index,k in enumerate(k for k in shown if k in make):
        content=make[k]()
        if tabbed and active!=ALL and index==0: _open_first(content)
        body.append(html.Div(content,id=k,className='team-section-anchor entity-section'))
    catalog_details=html.Details([html.Summary('Catalog details & identifiers'),
        meta_line(f'Snapshot: {status.created_utc}',f'Source freshness: {status.freshness}','Live publication verification: NOT_PERFORMED'),
        html.Dl([x for k,v in zip(KEYS[row.kind],row.ids) for x in (html.Dt(k.replace('_',' ').title()),html.Dd(str(v)))]+[x for k,v in row.fields for x in (html.Dt(k.replace('_',' ').title()),html.Dd(v))],className='catalog-detail')],className='catalog-info')
    return html.Section([entity_header(row,status,links),*body,catalog_details],className='page-section entity-page')


def register_catalog_callbacks(app,service):
    @app.callback(*[Output('catalog-filter-'+k,'value') for k in FACETS],
                  Input('catalog-reset-filters','n_clicks'), prevent_initial_call=True)
    def reset_filters(clicks):
        from dash.exceptions import PreventUpdate
        if not clicks:
            raise PreventUpdate
        return [None] * len(FACETS)

    # Browser-only: count active filters for the collapsed "Filters" summary.
    app.clientside_callback(
        "function() { var n = 0; for (var i = 0; i < arguments.length; i++) { var v = arguments[i]; if (v !== null && v !== undefined && v !== '') n++; } return n ? ' · ' + n + ' active' : ''; }",
        Output('catalog-filter-summary','children'), *[Input('catalog-filter-'+k,'value') for k in FACETS])

    @app.callback(Output('catalog-results','children'),Output('catalog-page','data'),Output('catalog-page-label','children'),Output('catalog-prev','disabled'),Output('catalog-next','disabled'),*[Output('catalog-filter-'+k,'options') for k in FACETS],Input('catalog-query','value'),Input('catalog-kind','value'),Input('catalog-prev','n_clicks'),Input('catalog-next','n_clicks'),*[Input('catalog-filter-'+k,'value') for k in FACETS],State('catalog-page','data'))
    def search(query,kind,_prev,_next,*args):
        *values,current=args
        filters={k:v for k,v in zip(FACETS,values) if v is not None}
        page=current if type(current) is int and current>=0 else 0
        trigger=ctx.triggered_id
        page=max(0,page-1) if trigger=='catalog-prev' else page+1 if trigger=='catalog-next' else 0
        try:
            result=service.search(query or '',kind,page,filters)
        except ValueError as exc:
            return notice('Invalid search',str(exc)),0,'No results',True,True,*([[]]*len(FACETS))
        options=dict(result.facets)
        choices=[([{'label':label,'value':value} for value,label in (result.family_choices if k=='competition_family' else result.competition_choices)] if k in ('competition_family','competition_id') else [{'label':v,'value':v} for v in options.get(k,())]) for k in FACETS]
        if kind=='all' and not (query or '').strip() and not filters:
            # Home with nothing typed: invite a search instead of listing the first catalog entries alphabetically.
            return idle_state(result),0,'',True,True,*choices
        label=f'Page {result.page+1} of {(result.total+PAGE_SIZE-1)//PAGE_SIZE}' if result.total else 'No results'
        return render_results(result),result.page,label,result.page==0,(result.page+1)*PAGE_SIZE>=result.total,*choices
