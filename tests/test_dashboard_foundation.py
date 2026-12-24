"""Foundation tests; HTTP/callback tests require the optional Dash dependency."""
from contextlib import redirect_stderr
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dashboard.config import DashboardConfig, DEFAULT_DATA_DIR, PROJECT_ROOT
from dashboard.routes import ROUTES, resolve_route
from dashboard.services.catalog_status import CatalogStatusService, SUMMARY_KEYS
from dashboard.__main__ import main


def report(competitions=1, errors=0):
    result = {'schema_version': 1, 'scope': 'ALL', 'created_utc': '2026-12-10T21:49:48+00:00',
              'source_freshness': 'NOT_CHECKED'}
    summary = {k: 0 for k in SUMMARY_KEYS}
    summary.update(competitions=competitions, games=2 if competitions else 0, errors=errors,
                   snapshot_manifests=competitions, multi_rapm_cohorts=1 if competitions else 0)
    for key, n in summary.items():
        if key != 'snapshot_manifests':
            result['multi_rapm' if key == 'multi_rapm_cohorts' else key] = [{} for _ in range(n)]
    result['summary'] = summary
    return result


def publish(service, obj):
    service.path.parent.mkdir(parents=True, exist_ok=True)
    temp = service.path.with_suffix('.tmp')
    temp.write_text(json.dumps(obj), encoding='utf-8')
    temp.replace(service.path)


class DashboardFoundationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.service = CatalogStatusService(self.root)

    def test_default_path_is_project_relative(self):
        self.assertEqual(DEFAULT_DATA_DIR, PROJECT_ROOT / 'data')
        self.assertEqual(DashboardConfig(self.root).data_dir, self.root.resolve())

    def test_routes(self):
        self.assertEqual(len(ROUTES), 10)
        self.assertEqual(len({r.path for r in ROUTES}), len(ROUTES))
        for route in ROUTES:
            self.assertEqual(resolve_route(route.path), route)
            self.assertEqual(resolve_route(route.path + '/'), route)
        self.assertEqual(resolve_route(None).path, '/')
        self.assertIsNone(resolve_route('/missing'))
        self.assertIsNone(resolve_route('https://example.com'))

    def test_invalid_cli_port(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            main(['--port', '0'])
        self.assertEqual(exc.exception.code, 2)

    def test_missing_does_not_create_files(self):
        self.assertEqual(self.service.read().state, 'CATALOG_MISSING')
        self.assertIsNone(self.service.read().count('games'))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_empty_preserves_zero(self):
        publish(self.service, report(0))
        status = self.service.read()
        self.assertEqual(status.state, 'CATALOG_EMPTY')
        self.assertEqual(status.count('games'), 0)
        self.assertIsNone(status.count('unknown'))

    def test_available_summary(self):
        publish(self.service, report())
        status = self.service.read()
        self.assertEqual(status.state, 'CATALOG_AVAILABLE')
        self.assertEqual(status.count('games'), 2)
        self.assertEqual(status.count('multi_rapm_cohorts'), 1)
        self.assertEqual(status.source_freshness, 'NOT_CHECKED')

    def test_warnings_are_not_suppressed(self):
        publish(self.service, report(errors=1))
        self.assertEqual(self.service.read().state, 'CATALOG_WARNINGS')
        self.assertEqual(self.service.read().count('errors'), 1)

    def test_unchanged_snapshot_cache(self):
        publish(self.service, report())
        first = self.service.read()
        with patch('dashboard.services.catalog_status.json.load', side_effect=AssertionError('unexpected reload')):
            self.assertIs(self.service.read(), first)

    def test_atomic_replacement_and_removal_invalidate_cache(self):
        publish(self.service, report())
        self.assertEqual(self.service.read().count('competitions'), 1)
        publish(self.service, report(2))
        self.assertEqual(self.service.read().count('competitions'), 2)
        self.service.path.unlink()
        self.assertEqual(self.service.read().state, 'CATALOG_MISSING')
        publish(self.service, report(3))
        self.assertEqual(self.service.read().count('competitions'), 3)

    def test_invalid_catalog_and_recovery(self):
        publish(self.service, report())
        self.assertEqual(self.service.read().state, 'CATALOG_AVAILABLE')
        self.service.path.write_text('{bad json', encoding='utf-8')
        with self.assertLogs('dashboard.services.catalog_status', level='WARNING'):
            self.assertEqual(self.service.read().state, 'CATALOG_ERROR')
        self.assertIsNone(self.service._cached)
        publish(self.service, report())
        self.assertEqual(self.service.read().state, 'CATALOG_AVAILABLE')

    def test_reject_invalid_contracts(self):
        for field, value in [('schema_version', 2), ('scope', 'FILTERED'), ('created_utc', '2026-12-10'), ('summary', {}), ('games', [])]:
            with self.subTest(field=field):
                bad = report()
                bad[field] = value
                publish(self.service, bad)
                with self.assertLogs('dashboard.services.catalog_status', level='WARNING'):
                    self.assertEqual(self.service.read().state, 'CATALOG_ERROR')

    def test_file_changes_during_read_not_cached(self):
        publish(self.service, report())
        original = json.load
        def changed(stream):
            obj = original(stream)
            # Modify stat signature without requiring replacement of an open Windows file.
            with self.service.path.open('a', encoding='utf-8') as writer:
                writer.write(' ')
            return obj
        with patch('dashboard.services.catalog_status.json.load', side_effect=changed), self.assertLogs('dashboard.services.catalog_status', level='WARNING'):
            self.assertEqual(self.service.read().state, 'CATALOG_ERROR')
        self.assertEqual(self.service.read().state, 'CATALOG_AVAILABLE')


@unittest.skipUnless(importlib.util.find_spec('dash'), 'Optional dashboard dependency Dash is not installed')
class DashboardHTTPTests(unittest.TestCase):
    def setUp(self):
        from dashboard.app import create_app
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.service = CatalogStatusService(self.root)
        self.app = create_app(DashboardConfig(self.root))
        self.client = self.app.server.test_client()

    def page(self, path, clicks=0):
        response = self.client.post('/_dash-update-component', json={
            'output': 'page-content.children',
            'outputs': {'id': 'page-content', 'property': 'children'},
            'inputs': [{'id': 'dashboard-url', 'property': 'pathname', 'value': path},
                       {'id': 'refresh-catalog', 'property': 'n_clicks', 'value': clicks},
                       {'id': 'dashboard-url', 'property': 'search', 'value': ''}],
            'state': [], 'changedPropIds': ['dashboard-url.pathname'],
        })
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_data(as_text=True)

    def test_health_layout_dependencies_and_local_assets(self):
        self.assertEqual(self.client.get('/healthz').get_json()['status'], 'ok')
        index = self.client.get('/').get_data(as_text=True)
        self.assertIn('Basketball Data Atlas', index)
        self.assertIn('/assets/00-foundation.css', index)
        self.assertNotRegex(index, r'(?:src|href)=[\"\']https?://')
        for path in ('/_dash-layout', '/_dash-dependencies', '/assets/00-foundation.css'):
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, 200)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_home_missing_catalog(self):
        body = self.page('/')
        self.assertIn('No published catalog found', body)
        self.assertIn('Player-competition entries', body)

    def test_home_and_data_center_with_catalog(self):
        publish(self.service, report())
        for path in ('/', '/data'):
            body = self.page(path)
            self.assertIn('Published catalog snapshot available', body)
            self.assertIn('NOT_CHECKED', body)
            self.assertIn('NOT_PERFORMED', body)
        publish(self.service, report(errors=1))
        self.assertIn('recorded errors', self.page('/', 1))

    def test_all_routes_and_unknown(self):
        for route in ROUTES:
            self.assertIn(route.label, self.page(route.path))
        self.assertIn('Page not found', self.page('/not-a-route'))
