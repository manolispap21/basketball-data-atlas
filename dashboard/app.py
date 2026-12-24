"""Dash app factory. Only the CLI starts the local server."""
from pathlib import Path
from branding import APP_NAME, SERVICE_ID
from dash import Dash, Input, Output, State
from dash.exceptions import PreventUpdate
from .services.search_navigation import search_href, query_from_url, tab_from_url
from .config import DashboardConfig
from .layout import render_page, shell
from .components.shell import navigation_items
from .services.catalog_status import CatalogStatusService
from .services.entity_catalog import EntityCatalog
from .components.catalog_browser import register_catalog_callbacks
from .services.queries import QueryService
from .components.analytics_grid import register_grid_callbacks
from .components.interactive_table import register_interactive_callbacks
from .components.competition_overview import register_competition_callbacks
from .components.competition_visuals import register_visual_callbacks
from .components.team_profile import register_team_callbacks
from .components.player_profile import register_player_callbacks
from .components.player_trends import register_player_trends_callbacks
from .components.player_career import register_player_career_callbacks
from .components.player_visuals import register_player_visuals_callbacks
from .components.game_profile import register_game_callbacks
from .components.game_pbp import register_pbp_callbacks
from .components.game_flow import register_game_flow_callbacks
from .components.game_quality import register_game_quality_callbacks
from .components.lineup_explorer import register_lineup_callbacks
from .components.teammates import register_teammate_callbacks
from .components.player_impact import register_impact_callbacks
from .components.rotation import register_rotation_callbacks
from .components.possession_explorer import register_possession_callbacks
from .components.playmaking import register_playmaking_callbacks
from .components.clutch import register_clutch_callbacks
from .components.tactical_splits import register_tactical_callbacks
from .components.reconstruction_detail import register_snapshot_callbacks
from .components.team_trends import register_team_trends_callbacks
from .components.team_opponents import register_team_opponents_callbacks
from .components.team_visuals import register_team_visuals_callbacks
from .components.leaderboards import register_leaderboard_callbacks
from .components.scouting_discovery import register_discovery_callbacks
from .components.player_similarity import register_similarity_callbacks
from .components.comparisons import register_comparison_callbacks
from .components.schedule_strength import register_strength_callbacks
from .components.single_rapm import register_single_rapm_callbacks
from .components.multi_rapm import register_multi_rapm_callbacks
from .components.impact_profiles import register_combined_impact_callbacks
from .services.freshness import FreshnessService
from .components.freshness import register_freshness_callbacks
from .services.update_workflows import WorkflowService
from .components.update_workflows import register_workflow_callbacks
from .services.data_inventory import InventoryService
from .components.data_inventory import register_inventory_callbacks


def create_app(config=None):
    config = config if config is not None else DashboardConfig()
    status = CatalogStatusService(config.data_dir)
    entities = EntityCatalog(config.data_dir)
    app = Dash(__name__, title=APP_NAME, serve_locally=True,
               assets_folder=str(Path(__file__).resolve().parent / 'assets'),
               external_scripts=[], external_stylesheets=[],
               update_title=None, suppress_callback_exceptions=True)
    app.layout = shell
    queries = QueryService(config.data_dir)
    register_grid_callbacks(app, queries, entities)
    register_interactive_callbacks(app)
    register_competition_callbacks(app, queries, entities)
    register_visual_callbacks(app, queries)
    register_team_callbacks(app, queries, entities)
    register_player_callbacks(app, queries, entities)
    register_player_trends_callbacks(app, queries)
    register_player_career_callbacks(app, queries, entities)
    register_player_visuals_callbacks(app, queries)
    register_game_callbacks(app, queries)
    register_pbp_callbacks(app, queries, entities)
    register_game_flow_callbacks(app, queries, entities)
    register_game_quality_callbacks(app, queries)
    register_lineup_callbacks(app, queries, entities)
    register_teammate_callbacks(app, queries, entities)
    register_impact_callbacks(app, queries)
    register_rotation_callbacks(app, queries, entities)
    register_possession_callbacks(app, queries)
    register_playmaking_callbacks(app, queries)
    register_clutch_callbacks(app, queries, entities)
    register_tactical_callbacks(app, queries, entities)
    register_snapshot_callbacks(app, queries, entities)
    register_team_trends_callbacks(app, queries)
    register_team_opponents_callbacks(app, queries)
    register_team_visuals_callbacks(app, queries)
    register_catalog_callbacks(app, entities)
    register_leaderboard_callbacks(app, queries, entities)
    register_discovery_callbacks(app, queries, entities)
    register_similarity_callbacks(app, queries, entities)
    register_comparison_callbacks(app, queries, entities)
    register_strength_callbacks(app, queries, entities)
    register_single_rapm_callbacks(app, queries, entities)
    register_multi_rapm_callbacks(app, queries, entities)
    register_combined_impact_callbacks(app, queries, entities)
    register_inventory_callbacks(app, InventoryService(config.data_dir), entities)
    register_freshness_callbacks(app, FreshnessService(config.data_dir), entities)
    register_workflow_callbacks(app, WorkflowService(config.data_dir, config.enable_updates), entities)

    @app.callback(Output('dashboard-url','href'), Input('header-search-submit','n_clicks'),
                  Input('header-search-query','n_submit'), State('header-search-query','value'),
                  prevent_initial_call=True)
    def header_search(clicks, submits, query):
        href = search_href(query)
        if not (clicks or submits) or href is None:
            raise PreventUpdate
        return href

    @app.callback(Output('page-content', 'children'),
                  Input('dashboard-url', 'pathname'), Input('refresh-catalog', 'n_clicks'),
                  Input('dashboard-url','search'))
    def show_page(path, _refresh, search):
        return render_page(path, status, entities, query=query_from_url(search), tab=tab_from_url(search))

    @app.callback(Output('main-navigation', 'children'), Input('dashboard-url', 'pathname'))
    def show_navigation(path):
        return navigation_items(path)

    # Browser-local preference; no catalog read or server callback on theme changes.
    app.clientside_callback(
        "function(theme) { return theme === 'light' ? 'app theme-light' : 'app theme-dark'; }",
        Output('dashboard-shell', 'className'), Input('theme-choice', 'value'))

    @app.server.get('/healthz')
    def health():
        # Liveness only. No catalog load, dataset check or expensive operation.
        return {'status': 'ok', 'service': SERVICE_ID}

    return app
