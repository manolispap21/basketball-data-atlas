"""UI redesign contracts: design tokens, accessibility, workspace tabs, glossary and URL state.

Most tests are pure Python and need no Dash. Tests that build component trees are skipped when the
optional Dash dependency is not installed, like the other dashboard tests."""
import importlib.util
import json
from pathlib import Path
import re
import tempfile
import unittest

from dashboard.charts.palette import DARK, LIGHT, SERIES, palette
from dashboard.entity_tabs import ALL, ENTITY_TABS, all_section_keys, default_tab, resolve_tab, sections_for, tabs_for
from dashboard.glossary import GROUPS, TERMS, find, grouped, tooltip
from dashboard.routes import ROUTES
from dashboard.services.search_navigation import query_from_url, tab_from_url

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'dashboard' / 'assets'
FOUNDATION = (ASSETS / '00-foundation.css').read_text(encoding='utf-8')
HAS_DASH = importlib.util.find_spec('dash') is not None


def theme_tokens():
    """Colour tokens for the dark default (.app) and the light override (.app.theme-light)."""
    def block(selector):
        start = FOUNDATION.index(selector + ' {')
        return dict(re.findall(r'--([\w-]+):\s*([^;]+);', FOUNDATION[start:FOUNDATION.index('}', start)]))
    dark = block('.app')
    return {'dark': dark, 'light': {**dark, **block('.app.theme-light')}}


def luminance(color):
    color = color.strip().lstrip('#')
    if len(color) == 3:
        color = ''.join(c * 2 for c in color)
    channels = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


class ContrastTests(unittest.TestCase):
    TEXT_PAIRS = (('text', 'bg'), ('text', 'surface'), ('muted', 'bg'), ('muted', 'surface'), ('muted', 'surface-raised'),
                  ('muted', 'surface-sunken'), ('subtle', 'bg'), ('subtle', 'surface'), ('subtle', 'surface-sunken'),
                  ('accent-text', 'bg'), ('accent-text', 'surface'), ('accent-text', 'accent-soft'), ('on-accent', 'accent'),
                  ('on-accent', 'accent-strong'), ('success', 'success-bg'), ('warning', 'warning-bg'),
                  ('danger', 'danger-bg'), ('info', 'info-bg'), ('text', 'accent-soft'), ('muted', 'accent-soft'))
    NON_TEXT_PAIRS = (('focus', 'bg'), ('focus', 'surface'), ('control-border', 'surface'), ('control-border', 'surface-sunken'),
                      ('control-border', 'bg'))

    def test_text_tokens_meet_wcag_aa_in_both_themes(self):
        for theme, tokens in theme_tokens().items():
            for foreground, background in self.TEXT_PAIRS:
                with self.subTest(theme=theme, pair=f'{foreground} on {background}'):
                    self.assertGreaterEqual(contrast(tokens[foreground], tokens[background]), 4.5)

    def test_focus_ring_and_control_borders_meet_non_text_contrast(self):
        for theme, tokens in theme_tokens().items():
            for foreground, background in self.NON_TEXT_PAIRS:
                with self.subTest(theme=theme, pair=f'{foreground} on {background}'):
                    self.assertGreaterEqual(contrast(tokens[foreground], tokens[background]), 3.0)

    def test_chart_palette_matches_css_tokens(self):
        for theme, colors in (('dark', DARK), ('light', LIGHT)):
            tokens = theme_tokens()[theme]
            with self.subTest(theme=theme):
                self.assertEqual(palette(theme), colors)
                for field, token in (('surface', 'surface'), ('text', 'text'), ('muted', 'muted'), ('grid', 'chart-grid'),
                                     ('positive', 'accent'), ('negative', 'danger')):
                    self.assertEqual(getattr(colors, field).lower(), tokens[token].lower(), f'{theme}: {field} vs --{token}')

    def test_chart_text_is_readable_on_chart_surface(self):
        for colors in (DARK, LIGHT):
            self.assertGreaterEqual(contrast(colors.text, colors.surface), 4.5)
            self.assertGreaterEqual(contrast(colors.muted, colors.surface), 4.5)
            self.assertGreaterEqual(contrast(colors.positive, colors.surface), 3.0)
            self.assertGreaterEqual(contrast(colors.negative, colors.surface), 3.0)
        for color in SERIES:
            self.assertGreaterEqual(contrast(color, DARK.surface), 3.0)

    def test_unknown_theme_defaults_to_dark(self):
        self.assertEqual(palette(None), DARK)
        self.assertEqual(palette('light'), LIGHT)


class StylesheetHygieneTests(unittest.TestCase):
    def css_files(self):
        return sorted(ASSETS.glob('*.css'))

    def test_stylesheets_are_local_and_balanced(self):
        self.assertGreaterEqual(len(self.css_files()), 3)
        for path in self.css_files():
            text = re.sub(r'/\*.*?\*/', '', path.read_text(encoding='utf-8'), flags=re.S)
            with self.subTest(file=path.name):
                self.assertEqual(text.count('{'), text.count('}'))
                self.assertNotIn('@import', text)
                self.assertNotRegex(text, r'https?://')

    def test_every_custom_property_is_defined(self):
        css = ''.join(p.read_text(encoding='utf-8') for p in self.css_files())
        defined = set(re.findall(r'--([\w-]+)\s*:', css))
        used = set(re.findall(r'var\(--([\w-]+)', css))
        self.assertEqual(sorted(used - defined), [])

    def test_reduced_motion_and_focus_are_respected(self):
        self.assertIn('prefers-reduced-motion', FOUNDATION)
        self.assertIn(':focus-visible', FOUNDATION)
        self.assertIn('.skip-link', FOUNDATION)

    HOOK_ONLY = {'catalog-browser', 'competition-overview', 'game-pbp', 'page-entity', 'player-career-analytics', 'player-trends',
                 'team-opponents', 'team-trends', 'theme-dark', 'status-', 'tone-', 'icon-'}

    def test_every_component_class_is_styled_or_a_known_hook(self):
        css = ''.join(p.read_text(encoding='utf-8') for p in self.css_files())
        styled = set(re.findall(r'\.([a-zA-Z][\w-]*)', css))
        used = set()
        for path in (ROOT / 'dashboard').rglob('*.py'):
            for match in re.finditer(r"""[cC]lass[nN]ame\s*=\s*f?(['"])(.*?)\1""", path.read_text(encoding='utf-8')):
                used.update(c for c in match.group(2).split() if re.fullmatch(r'[a-z][a-z0-9_-]*', c))
        self.assertEqual(sorted(used - styled - self.HOOK_ONLY), [])

    def test_legacy_ag_grid_scripts_are_untouched_assets(self):
        for name in ('dashAgGridFunctions.js', 'dashAgGridComponentFunctions.js'):
            self.assertTrue((ASSETS / name).is_file())
        script = (ASSETS / 'bda-ui.js').read_text(encoding='utf-8')
        for forbidden in ('fetch(', 'XMLHttpRequest', 'innerHTML', 'eval(', 'http://', 'https://'):
            self.assertNotIn(forbidden, script)


class WorkspaceTabTests(unittest.TestCase):
    def test_each_entity_kind_has_tabs_and_unique_sections(self):
        self.assertEqual(set(ENTITY_TABS), {'competitions', 'teams', 'players', 'games'})
        for kind in ENTITY_TABS:
            with self.subTest(kind=kind):
                keys = [section for tab in tabs_for(kind) for section in tab.sections]
                self.assertEqual(len(keys), len(set(keys)), 'a section may appear in one tab only')
                self.assertEqual(sorted(keys), sorted(all_section_keys(kind)))
                self.assertEqual(len({t.key for t in tabs_for(kind)}), len(tabs_for(kind)))
                for tab in tabs_for(kind):
                    self.assertTrue(tab.label and tab.blurb and tab.sections)

    def test_resolution_and_defaults(self):
        for kind in ENTITY_TABS:
            first = tabs_for(kind)[0].key
            self.assertEqual(default_tab(kind), first)
            self.assertEqual(resolve_tab(kind, None), first)
            self.assertEqual(resolve_tab(kind, 'no-such-tab'), first)
            self.assertEqual(resolve_tab(kind, ALL), ALL)
            self.assertEqual(sections_for(kind, ALL), tuple(all_section_keys(kind)))
            for tab in tabs_for(kind):
                self.assertEqual(resolve_tab(kind, tab.key), tab.key)
                self.assertEqual(sections_for(kind, tab.key), tab.sections)

    def test_no_tab_key_collides_with_all(self):
        self.assertTrue(all(t.key != ALL for kind in ENTITY_TABS for t in tabs_for(kind)))


class UrlStateTests(unittest.TestCase):
    def test_tab_parameter(self):
        self.assertEqual(tab_from_url('?tab=impact'), 'impact')
        self.assertEqual(tab_from_url('?q=Greece&tab=all'), 'all')
        self.assertEqual(tab_from_url('?tab=lineups-2'), 'lineups-2')

    def test_invalid_tab_parameter_is_ignored(self):
        for value in (None, '', '?tab=', '?tab=a&tab=b', '?tab=<script>', '?tab=' + 'a' * 33, '?tab=a b', '?x=y', '?tab=../x'):
            with self.subTest(value=value):
                self.assertIsNone(tab_from_url(value))

    def test_search_parameter_still_round_trips_beside_tab(self):
        self.assertEqual(query_from_url('?q=Greece&tab=impact'), 'Greece')


class GlossaryTests(unittest.TestCase):
    def test_terms_are_unique_and_complete(self):
        keys = [t.key for t in TERMS]
        labels = [t.label.casefold() for t in TERMS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(len(labels), len(set(labels)))
        for term in TERMS:
            with self.subTest(term=term.key):
                self.assertIn(term.group, GROUPS)
                self.assertTrue(term.label.strip() and term.summary.strip() and term.detail.strip())
                self.assertLessEqual(len(term.summary), 90)
                self.assertNotIn('<', term.detail)

    def test_aliases_never_shadow_another_term(self):
        owners = {}
        for term in TERMS:
            for name in (term.label, *term.aliases):
                owner = owners.setdefault(name.casefold(), term.key)
                self.assertEqual(owner, term.key, f'{name!r} is claimed by {owner} and {term.key}')

    def test_headline_statistics_are_defined(self):
        for label in ('Net Rating', 'TS%', 'On/Off', 'RAPM', 'eFG%', 'ORtg', 'DRtg', 'Pace', 'Four Factors', 'Clutch'):
            with self.subTest(label=label):
                self.assertIsNotNone(find(label), label)

    def test_lookup_is_case_insensitive_and_unknown_is_none(self):
        self.assertIs(find('net rating'), find('Net Rating'))
        self.assertIs(find('  RAPM '), find('rapm'))
        self.assertIsNone(find('definitely not a statistic'))
        self.assertIsNone(find(None))

    def test_every_term_appears_in_one_group(self):
        listed = [t.key for _, terms in grouped() for t in terms]
        self.assertCountEqual(listed, [t.key for t in TERMS])

    def test_tooltip_is_plain_text(self):
        for term in TERMS:
            text = tooltip(term)
            self.assertIsInstance(text, str)
            self.assertTrue(text)
            self.assertNotIn('<', text)


class RouteCopyTests(unittest.TestCase):
    def test_every_route_has_plain_language_copy(self):
        for route in ROUTES:
            with self.subTest(path=route.path):
                self.assertTrue(route.label.strip() and route.description.strip())
                self.assertNotRegex(route.description, r'Part \d|planned|under development|scaffold', re.I)


# --- Component-tree tests: require Dash ---------------------------------------------------------------------------

def components(node):
    """Yield every component in a tree (works with real Dash components)."""
    if node is None or isinstance(node, (str, int, float, bool)):
        return
    if isinstance(node, (list, tuple)):
        for child in node:
            yield from components(child)
        return
    yield node
    yield from components(getattr(node, 'children', None))


def class_names(node):
    return set((getattr(node, 'className', None) or '').split())


def entity_section_ids(tree):
    return [getattr(c, 'id', None) for c in components(tree) if 'entity-section' in class_names(c)]


@unittest.skipUnless(HAS_DASH, 'Optional dashboard dependency Dash is not installed')
class EntityWorkspaceTests(unittest.TestCase):
    DETAILS = {'competitions': ('competitions', (1,)), 'teams': ('teams', (1, 5)), 'players': ('players', (1, 5, 7)), 'games': ('games', (1, 90))}

    def setUp(self):
        from dashboard.services.entity_catalog import EntityCatalog
        from tests.test_dashboard_entity_catalog import fixture
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = EntityCatalog(Path(tmp.name))
        self.service.path.parent.mkdir(parents=True)
        report = fixture()
        report['games'][0].update(team_a_organisation_id='5', team_b_organisation_id='6')
        self.service.path.write_text(json.dumps(report), encoding='utf-8')

    def row(self, kind):
        return self.service.detail(*self.DETAILS[kind])[1]

    def test_section_builders_cover_the_tab_model_exactly(self):
        from dashboard.components.catalog_browser import section_builders
        for kind in self.DETAILS:
            with self.subTest(kind=kind):
                built = [key for key, _label, _build in section_builders(self.service, self.row(kind))]
                self.assertCountEqual(built, all_section_keys(kind))

    def test_without_a_tab_every_section_is_rendered(self):
        from dashboard.components.catalog_browser import detail_view
        for kind, identity in self.DETAILS.items():
            with self.subTest(kind=kind):
                self.assertCountEqual(entity_section_ids(detail_view(self.service, identity)), all_section_keys(kind))

    def test_a_tab_renders_only_its_own_sections(self):
        from dashboard.components.catalog_browser import detail_view
        for kind, identity in self.DETAILS.items():
            for tab in tabs_for(kind):
                with self.subTest(kind=kind, tab=tab.key):
                    self.assertCountEqual(entity_section_ids(detail_view(self.service, identity, tab=tab.key)), tab.sections)

    def test_all_tab_renders_every_section_and_marks_itself_active(self):
        from dashboard.components.catalog_browser import detail_view
        tree = detail_view(self.service, self.DETAILS['teams'], tab=ALL)
        self.assertCountEqual(entity_section_ids(tree), all_section_keys('teams'))
        active = [getattr(c, 'href', None) for c in components(tree) if 'is-active' in class_names(c)]
        self.assertEqual(active, ['/teams/1/5?tab=all'])

    def test_tabs_are_links_and_exactly_one_is_current(self):
        from dashboard.components.catalog_browser import detail_view
        tree = detail_view(self.service, self.DETAILS['players'], tab='impact')
        tabs = [c for c in components(tree) if 'tab' in class_names(c)]
        self.assertEqual(len(tabs), len(tabs_for('players')) + 1)
        self.assertEqual([c.href for c in tabs if 'is-active' in class_names(c)], ['/players/1/5/7?tab=impact'])
        items = [c for c in components(tree) if 'tab-item' in class_names(c)]
        self.assertEqual([getattr(c, 'aria-current', None) for c in items].count('page'), 1)

    def test_render_page_uses_default_tab_for_unknown_value(self):
        from dashboard.layout import render_page
        from dashboard.services.catalog_status import CatalogStatusService
        status = CatalogStatusService(self.service.path.parents[2])
        fallback = entity_section_ids(render_page('/teams/1/5', status, self.service, tab='nonsense'))
        self.assertCountEqual(fallback, sections_for('teams', default_tab('teams')))
        full = entity_section_ids(render_page('/teams/1/5', status, self.service, tab=ALL))
        self.assertCountEqual(full, all_section_keys('teams'))

    def test_entity_page_has_one_breadcrumb_trail_with_the_entity_name(self):
        from dashboard.layout import render_page
        from dashboard.services.catalog_status import CatalogStatusService
        status = CatalogStatusService(self.service.path.parents[2])
        tree = render_page('/teams/1/5', status, self.service)
        crumbs = [c for c in components(tree) if getattr(c, '_props', {}).get('aria-label') == 'Breadcrumb'
                  or (hasattr(c, 'to_plotly_json') and c.to_plotly_json().get('props', {}).get('aria-label') == 'Breadcrumb')]
        self.assertEqual(len(crumbs), 1)
        self.assertIn('Greece', str(crumbs[0]))

    def test_first_panel_of_a_focused_tab_is_open_and_others_stay_closed(self):
        from dashboard.components.catalog_browser import detail_view
        tree = detail_view(self.service, self.DETAILS['games'], tab='lineups')
        details = [c for c in components(tree) if type(c).__name__ == 'Details' and 'lineup-explorer' in class_names(c)]
        self.assertGreaterEqual(len(details), 2)
        self.assertTrue(details[0].open)
        self.assertFalse(any(getattr(d, 'open', False) for d in details[1:]))

    def test_every_route_label_is_rendered_on_its_page(self):
        from dashboard.layout import render_page
        from dashboard.services.catalog_status import CatalogStatusService
        status = CatalogStatusService(self.service.path.parents[2])
        for route in ROUTES:
            with self.subTest(path=route.path):
                self.assertIn(route.label, str(render_page(route.path, status, self.service)))

    def test_game_lineup_explorer_offers_both_rosters_as_a_multi_select(self):
        from dashboard.components import lineup_explorer
        if lineup_explorer.dag is None:
            self.skipTest('dash_ag_grid is not installed')
        tree = lineup_explorer.panel(self.row('games'), self.service)
        controls = [c for c in components(tree) if isinstance(getattr(c, 'id', None), dict) and c.id.get('type') == 'lineup-explorer-players']
        self.assertEqual(len(controls), 1)
        self.assertEqual(type(controls[0]).__name__, 'Dropdown')
        self.assertTrue(controls[0].multi)

    def test_lineup_explorer_keeps_exact_id_fallback_without_rosters(self):
        from dashboard.components import lineup_explorer
        if lineup_explorer.dag is None:
            self.skipTest('dash_ag_grid is not installed')
        report = json.loads(self.service.path.read_text(encoding='utf-8'))
        report['games'][0].pop('team_a_organisation_id'); report['games'][0].pop('team_b_organisation_id')
        self.service.path.write_text(json.dumps(report), encoding='utf-8')
        controls = [c for c in components(lineup_explorer.panel(self.row('games'), self.service))
                    if isinstance(getattr(c, 'id', None), dict) and c.id.get('type') == 'lineup-explorer-players']
        self.assertEqual(type(controls[0]).__name__, 'Input')


@unittest.skipUnless(HAS_DASH, 'Optional dashboard dependency Dash is not installed')
class ShellContentTests(unittest.TestCase):
    def test_glossary_drawer_lists_every_term_and_is_static(self):
        from dashboard.components.shell import glossary_drawer
        tree = glossary_drawer()
        items = [c for c in components(tree) if 'glossary-item' in class_names(c)]
        self.assertEqual(len(items), len(TERMS))
        self.assertTrue(any(getattr(c, '_props', {}).get('data-glossary-filter') for c in components(tree)) or 'data-glossary-filter' in str(tree))

    def test_navigation_groups_use_task_labels(self):
        from dashboard.design import NAV_GROUPS
        self.assertEqual([label for label, _ in NAV_GROUPS], ['Browse', 'Analyze', 'Data'])

    def test_missing_values_are_not_shown_as_zero_in_metric_cards(self):
        from dashboard.components.common import metric_card
        self.assertIn("'—'", str(metric_card('Games', None)))
        self.assertIn("'0'", str(metric_card('Games', 0)))

    def test_term_wraps_known_statistics_and_passes_unknown_ones_through(self):
        from dashboard.components.common import term
        known = term('TS%')
        self.assertEqual(type(known).__name__, 'Abbr')
        self.assertEqual(known.tabIndex, 0)
        self.assertEqual(term('Box GP'), 'Box GP')


if __name__ == '__main__':
    unittest.main()
