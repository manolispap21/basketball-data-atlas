"""Design contracts and Dash integration; no real data required."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from dashboard.config import DashboardConfig
from dashboard.design import NAV_GROUPS, ICONS, navigation_model, catalog_state, format_count
from dashboard.routes import ROUTES

ASSETS = Path(__file__).resolve().parents[1] / 'dashboard' / 'assets'


class DashboardDesignTests(unittest.TestCase):
    def test_every_route_appears_exactly_once(self):
        paths = [path for _, group in NAV_GROUPS for path in group]
        self.assertCountEqual(paths, [r.path for r in ROUTES])
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(set(paths), set(ICONS))

    def test_active_navigation_including_trailing_slash(self):
        for route in ROUTES:
            for path in (route.path, route.path.rstrip('/') + '/'):
                with self.subTest(path=path):
                    active = [r for _, items in navigation_model(path) for r, _, selected in items if selected]
                    self.assertEqual(active, [route])
        self.assertFalse(any(selected for _, items in navigation_model('/unknown') for _, _, selected in items))
        self.assertTrue(navigation_model(None)[0][1][0][2])

    def test_count_format_distinguishes_zero_and_missing(self):
        self.assertEqual(format_count(None), '—')
        self.assertEqual(format_count(0), '0')
        self.assertEqual(format_count(72631), '72,631')

    def test_catalog_state_tones(self):
        self.assertEqual(catalog_state('CATALOG_AVAILABLE')[1], 'success')
        for state in ('CATALOG_EMPTY', 'CATALOG_MISSING', 'CATALOG_WARNINGS', 'UNKNOWN'):
            self.assertEqual(catalog_state(state)[1], 'warning')
        self.assertEqual(catalog_state('CATALOG_ERROR')[1], 'danger')

    def test_assets_and_themes_are_local(self):
        css = (ASSETS / '00-foundation.css').read_text(encoding='utf-8')
        self.assertIn('.app.theme-light', css)
        self.assertIn('--accent:', css)
        self.assertIn('prefers-reduced-motion', css)
        self.assertNotIn('@import', css)
        self.assertNotIn('https://', css)
        self.assertNotIn('http://', css)
        for name in set(ICONS.values()) | {'basketball', 'refresh'}:
            path = ASSETS / 'icons' / f'{name}.svg'
            self.assertTrue(path.is_file())
            self.assertTrue(ET.parse(path).getroot().tag.endswith('svg'))
            self.assertIn(f'url("icons/{name}.svg")', css)


def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from walk(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from walk(value)


@unittest.skipUnless(importlib.util.find_spec('dash'), 'Optional dashboard dependency Dash is not installed')
class DashboardShellHTTPTests(unittest.TestCase):
    def setUp(self):
        from dashboard.app import create_app
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = create_app(DashboardConfig(self.root))
        self.client = self.app.server.test_client()

    def test_theme_picker_is_persistent_and_clientside(self):
        layout = self.client.get('/_dash-layout').get_json()
        theme = next(o['props'] for o in walk(layout) if o.get('props', {}).get('id') == 'theme-choice')
        self.assertEqual(theme['value'], 'dark')
        self.assertEqual(theme['persistence_type'], 'local')
        self.assertEqual({o['value'] for o in theme['options']}, {'dark', 'light'})
        self.assertTrue(theme['persistence'])
        dependencies = self.client.get('/_dash-dependencies').get_json()
        cb = next(d for d in dependencies if d['output'] == 'dashboard-shell.className')
        self.assertTrue(cb['clientside_function'])
        self.assertEqual(cb['inputs'], [{'id': 'theme-choice', 'property': 'value'}])

    def test_navigation_callback_marks_current_route(self):
        for path, expected in (('/players/', '/players'), ('/missing', None), ('/', '/')):
            response = self.client.post('/_dash-update-component', json={
                'output': 'main-navigation.children',
                'outputs': {'id': 'main-navigation', 'property': 'children'},
                'inputs': [{'id': 'dashboard-url', 'property': 'pathname', 'value': path}],
                'state': [], 'changedPropIds': ['dashboard-url.pathname'],
            })
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            active = [o['props']['href'] for o in walk(response.get_json())
                      if 'is-active' in o.get('props', {}).get('className', '').split()]
            self.assertEqual(active, [expected] if expected else [])

    def test_breadcrumbs_and_missing_catalog(self):
        from dashboard.layout import render_page
        from dashboard.services.catalog_status import CatalogStatusService
        service = CatalogStatusService(self.root)
        # Dash's JSON encoder serializes nested components; check the real tree.
        from plotly.utils import PlotlyJSONEncoder
        result = json.loads(json.dumps(render_page('/data', service), cls=PlotlyJSONEncoder))
        crumbs = [o for o in walk(result) if o.get('props', {}).get('aria-label') == 'Breadcrumb']
        self.assertEqual(len(crumbs), 1)
        self.assertIn('Data Center', json.dumps(crumbs))
        self.assertIn('No published catalog found', json.dumps(result))
        self.assertIn('tone-warning', json.dumps(result))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_local_icon_assets(self):
        for name in set(ICONS.values()) | {'basketball', 'refresh'}:
            response = self.client.get(f'/assets/icons/{name}.svg')
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'<svg', response.data)
            response.close()
