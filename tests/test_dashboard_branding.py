"""Release identity and asset coverage; provider references remain legitimate."""
import json
from importlib.util import find_spec
from pathlib import Path
import re
import struct
import unittest

from branding import APP_NAME, SERVICE_ID

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'dashboard' / 'assets'
STEM = 'Basketball_Data_Atlas'
LAUNCHERS = tuple(ROOT / f'Start_{STEM}_{mode}.cmd' for mode in ('Updates', 'Demo'))


class BrandingTests(unittest.TestCase):
    def test_identity_and_launcher_assets(self):
        self.assertEqual(APP_NAME, 'Basketball Data Atlas')
        self.assertEqual(SERVICE_ID, 'basketball-data-atlas')
        for path, port in zip(LAUNCHERS, (8050, 8051)):
            text = path.read_text(encoding='ascii')
            self.assertIn(APP_NAME, text)
            self.assertIn(SERVICE_ID, text)
            self.assertIn(f'127.0.0.1:{port}/healthz', text)
        self.assertTrue((ROOT / f'{STEM}_Logo.png').is_file())
        self.assertTrue((ASSETS / 'brand-icon.png').is_file())
        icon = (ROOT / f'{STEM}_Icon.ico').read_bytes()
        self.assertEqual(icon, (ASSETS / 'favicon.ico').read_bytes())
        reserved, kind, count = struct.unpack_from('<HHH', icon)
        self.assertEqual((reserved, kind, count), (0, 1, 7))
        widths = {icon[6 + 16*i] or 256 for i in range(count)}
        self.assertEqual(widths, {16, 24, 32, 48, 64, 128, 256})

    def test_old_application_identity_absent_from_source(self):
        # Build expressions from fragments so the test itself does not contain
        # the retired names. Real provider references, e.g. IDs, remain allowed.
        legacy = 'fi' + 'ba'
        old_brand = re.compile(legacy + r'[ _-]*analytics', re.I)
        old_ui = re.compile(legacy + r'-(?:dashboard|ui|grid|theme)|' + legacy
                            + r'(?:Text|Decimal|Percent|Signed|Integer|ThreeDecimals|Profile)', re.I)
        paths = [ROOT / name for name in ('README.md', 'main.py', 'config.py',
                                         'branding.py', 'requirements.txt',
                                         'requirements-dashboard.txt',
                                         'constraints-windows-py311.txt')]
        paths.extend(LAUNCHERS)
        for directory in ('dashboard', 'tests', 'docs', 'scripts', 'analytics',
                          'collectors', 'processing', 'reconstruction'):
            paths.extend(p for p in (ROOT / directory).rglob('*')
                         if p.is_file() and '__pycache__' not in p.parts
                         and p.relative_to(ROOT).parts[:3] != ('scripts', 'recovery', 'plans'))
        # Explicitly catch accidentally retained assets without inspecting
        # arbitrary local backups, generated datasets or user files.
        for filename in (f'{legacy.upper()}_Analytics_Icon.ico',
                         f'{legacy.upper()}_Analytics_Logo.png',
                         f'Start_{legacy.upper()}_Analytics_Updates.cmd',
                         f'Start_{legacy.upper()}_Analytics_Demo.cmd'):
            self.assertFalse((ROOT / filename).exists(), filename)
        for path in paths:
            relative = path.relative_to(ROOT).as_posix()
            with self.subTest(path=relative):
                self.assertIsNone(old_brand.search(relative))
                self.assertIsNone(old_ui.search(relative))
                if path.suffix.lower() not in ('.md','.py','.js','.css','.cmd','.json','.txt','.csv'):
                    continue
                text = path.read_text(encoding='utf-8-sig')
                self.assertIsNone(old_brand.search(text))
                self.assertIsNone(old_ui.search(text))

    def test_grid_js_formatters_and_components_agree(self):
        functions = (ASSETS / 'dashAgGridFunctions.js').read_text(encoding='utf-8')
        component = (ASSETS / 'dashAgGridComponentFunctions.js').read_text(encoding='utf-8')
        dashboard = '\n'.join(p.read_text(encoding='utf-8') for p in (ROOT/'dashboard').rglob('*.py'))
        names = set(re.findall(r'\bbda(?:Text|Integer|Decimal|ThreeDecimals|Percent|SignedInteger|SignedDecimal|ProfileLabel)\b', dashboard))
        for name in names:
            self.assertRegex(functions, r'\.' + name + r'\s*=\s*function\b')
        self.assertIn('BdaProfileCell', dashboard)
        self.assertIn('c.BdaProfileCell = function', component)
        self.assertIn('.bda-grid', (ASSETS / '11-data.css').read_text(encoding='utf-8'))

    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid') and find_spec('plotly'),
                         'Dash dependencies absent')
    def test_app_serves_new_identity_and_brand_image(self):
        from dashboard.app import create_app
        app = create_app()
        client = app.server.test_client()
        self.assertIn(APP_NAME, client.get('/').get_data(as_text=True))
        self.assertEqual(client.get('/healthz').get_json(), {'status': 'ok', 'service': SERVICE_ID})
        with client.get('/assets/brand-icon.png') as response:
            self.assertEqual(response.status_code, 200)
        layout = json.dumps(client.get('/_dash-layout').get_json())
        self.assertIn(APP_NAME, layout)
        self.assertIn('/assets/brand-icon.png', layout)


if __name__ == '__main__':
    unittest.main()
