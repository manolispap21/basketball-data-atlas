"""URL handoff, cascading metadata facets and shell integration."""
import importlib.util
import json
import tempfile
import unittest
from dashboard.services.entity_catalog import EntityCatalog, FACETS
from dashboard.services.search_navigation import search_href, query_from_url
from tests.test_dashboard_entity_catalog import fixture, counts


class HomeSearchTests(unittest.TestCase):
    def test_round_trip_unicode_and_reserved_chars(self):
        query='Νίκος & Greece / #?'
        self.assertEqual(query_from_url(search_href(query)[1:]),query)
        self.assertTrue(search_href(query).startswith('/?q='))

    def test_invalid_queries(self):
        for query in ('', ' ', None, 1, 'a'*161):
            self.assertIsNone(search_href(query))
        for url in ('?q=a&q=b', '?q='+'a'*161, None, '?x=y', '?q='+'a'*2500):
            self.assertEqual(query_from_url(url),'')
        self.assertEqual(query_from_url('?q=Greece'),'Greece')


class CascadingFacetTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.service=EntityCatalog(tmp.name); self.report=fixture()
        base=dict(gender='WOMEN',age='SENIOR',zone='EUROPE',type='CLUB',discipline='BASKETBALL')
        self.report['competitions']=[dict(base,competition_id=1,name='EuroCup Women 2024-25',season='2025'),dict(base,competition_id=2,name='EuroCup Women 2025-26',season='2026'),dict(base,competition_id=3,name='EuroBasket 2025',season='2025',gender='MEN',type='NATIONAL'),dict(base,competition_id=4,name='U16 Women 2024',season='2024',age='U16')]
        self.publish()

    def publish(self):
        counts(self.report); p=self.service.path; p.parent.mkdir(parents=True,exist_ok=True)
        t=p.with_suffix('.tmp'); t.write_text(json.dumps(self.report),encoding='utf-8'); t.replace(p)

    def family(self):
        return next(key for key,label in self.service.search().family_choices if label=='EuroCup Women')

    def test_family_limits_seasons_editions(self):
        r=self.service.search(filters={'competition_family':self.family()})
        self.assertEqual(dict(r.facets)['season'],('2025','2026'))
        self.assertEqual(dict(r.facets)['gender'],('WOMEN',))
        self.assertEqual({key for key,_ in r.competition_choices},{'1','2'})
        self.assertEqual(r.total,6)

    def test_season_limits_families_other_direction(self):
        r=self.service.search(kind='competitions',filters={'season':'2026'})
        self.assertEqual(r.family_choices,((self.family(),'EuroCup Women'),))
        self.assertEqual(dict(r.facets)['season'],('2024','2025','2026'))
        self.assertEqual([e.ids for e in r.entries],[(2,)])

    def test_selected_value_can_be_changed_or_cleared(self):
        family=self.family()
        r=self.service.search(kind='competitions',filters={'competition_family':family,'season':'2026'})
        self.assertEqual(dict(r.facets)['season'],('2025','2026'))
        self.assertEqual({key for key,_ in r.competition_choices},{'2'})
        r=self.service.search(kind='competitions',filters={'competition_family':family,'season':'2024'})
        self.assertEqual(r.total,0)
        self.assertIn('2024',dict(r.facets)['season'])
        self.assertIn('2025',dict(r.facets)['season'])
        self.assertIn(family,dict(r.family_choices))

    def test_stale_filter_and_reset(self):
        r=self.service.search(filters={'competition_id':'999'})
        self.assertEqual(r.total,0)
        self.assertIn('999',dict(r.competition_choices))
        self.assertEqual(self.service.search(kind='competitions').total,4)

    def test_text_does_not_change_metadata_options(self):
        r=self.service.search('impossible name','players',filters={'gender':'WOMEN'})
        self.assertEqual(r.total,0)
        self.assertEqual(dict(r.facets)['season'],('2024','2025','2026'))

    def test_refresh_updates_choices(self):
        self.assertIn('2026',dict(self.service.search(filters={'gender':'WOMEN'}).facets)['season'])
        self.report['competitions'][1]['gender']='MEN'; self.publish()
        self.assertNotIn('2026',dict(self.service.search(filters={'gender':'WOMEN'}).facets)['season'])


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class HomeSearchHTTPTests(unittest.TestCase):
    def setUp(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.app=create_app(DashboardConfig(tmp.name)); self.client=self.app.server.test_client()

    def test_header_navigation_and_prefill(self):
        item=lambda i,p,v: dict(id=i,property=p,value=v)
        with self.client.post('/_dash-update-component',json=dict(output='dashboard-url.href',outputs=dict(id='dashboard-url',property='href'),inputs=[item('header-search-submit','n_clicks',1),item('header-search-query','n_submit',0)],state=[item('header-search-query','value','Νίκος & Greece')],changedPropIds=['header-search-submit.n_clicks'])) as response:
            self.assertEqual(response.status_code,200,response.get_data(as_text=True))
            href=response.get_json()['response']['dashboard-url']['href']
        with self.client.post('/_dash-update-component',json=dict(output='page-content.children',outputs=dict(id='page-content',property='children'),inputs=[item('dashboard-url','pathname','/'),item('refresh-catalog','n_clicks',0),item('dashboard-url','search',href[1:])],state=[],changedPropIds=['dashboard-url.search'])) as response:
            self.assertEqual(response.status_code,200,response.get_data(as_text=True))
            def walk(o):
                if isinstance(o,dict):
                    yield o
                    for v in o.values(): yield from walk(v)
                elif isinstance(o,list):
                    for v in o: yield from walk(v)
            query=next(o['props']['value'] for o in walk(response.get_json()) if o.get('props',{}).get('id')=='catalog-query')
            self.assertEqual(query,'Νίκος & Greece')

    def test_reset_filters_callback(self):
        key=next(k for k in self.app.callback_map if 'catalog-filter-season.value' in k)
        outputs=[dict(id='catalog-filter-'+k,property='value') for k in FACETS]
        with self.client.post('/_dash-update-component',json=dict(output=key,outputs=outputs,inputs=[dict(id='catalog-reset-filters',property='n_clicks',value=1)],state=[],changedPropIds=['catalog-reset-filters.n_clicks'])) as response:
            self.assertEqual(response.status_code,200,response.get_data(as_text=True))
            data=response.get_json()['response']
            self.assertTrue(all(data['catalog-filter-'+k]['value'] is None for k in FACETS))
