import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from dashboard.services.entity_catalog import EntityCatalog, normalize, parse_detail, PAGE_SIZE
from dashboard.services.catalog_status import SUMMARY_KEYS
from dashboard.routes import resolve_route


def fixture():
    report={'schema_version':1,'scope':'ALL','created_utc':'2026-12-10T21:49:48+00:00','source_freshness':'NOT_CHECKED',
            'competitions':[{'competition_id':1,'name':'EuroBasket 2025','season':'2025'}, {'competition_id':2,'name':'Youth 2024'}],
            'players':[{'competition_id':1,'organisation_id':5,'player_id':7,'first_name':'Νίκος','last_name':'Test','team_name':'Greece'}, {'competition_id':2,'organisation_id':6,'player_id':7,'first_name':'Νίκος','last_name':'Test','team_name':'Other'}],
            'teams':[{'competition_id':1,'organisation_id':5,'team_name':'Greece','team_code':'GRE'}],
            'games':[{'competition_id':1,'game_id':90,'team_a_code':'GRE','team_b_code':'ESP','date':'2025-09-10'}],
            'jobs':[],'tables':[],'quality':[],'errors':[],'multi_rapm':[]}
    counts(report); return report


def counts(report):
    report['summary']={k:len(report['multi_rapm' if k=='multi_rapm_cohorts' else k]) for k in SUMMARY_KEYS if k!='snapshot_manifests'}
    report['summary']['snapshot_manifests']=0


class EntityCatalogTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.service=EntityCatalog(Path(tmp.name)); self.report=fixture()

    def publish(self):
        p=self.service.path; p.parent.mkdir(parents=True,exist_ok=True)
        counts(self.report); t=p.with_suffix('.tmp'); t.write_text(json.dumps(self.report),encoding='utf-8'); t.replace(p)

    def test_missing_no_writes(self):
        self.assertEqual(self.service.search().state,'CATALOG_MISSING'); self.assertFalse(self.service.path.parent.exists())

    def test_unicode_and_context(self):
        self.publish(); self.assertEqual(normalize(' ΝΊΚΟΣ '),'νικοσ')
        self.assertEqual(self.service.search('νικος Greece','players').total,1)
        self.assertEqual(self.service.search('eurobasket 2025','players').total,1)
        self.assertEqual(self.service.search('GRE ESP','games').total,1)

    def test_distinct_competition_entries(self):
        self.publish(); page=self.service.search('7','players'); self.assertEqual(page.total,2)
        self.assertEqual({e.path for e in page.entries},{'/players/1/5/7','/players/2/6/7'})
        self.assertEqual(self.service.detail('players',(1,5,7))[1].title,'Νίκος Test')
        self.assertIsNone(self.service.detail('players',(1,6,7))[1])

    def test_page_and_bounds(self):
        self.report['players']=[{'competition_id':1,'organisation_id':5,'player_id':i,'first_name':'Test'} for i in range(1,63)]
        self.publish(); p0=self.service.search('', 'players'); p1=self.service.search('', 'players',1); p2=self.service.search('', 'players',2)
        self.assertEqual((len(p0.entries),len(p1.entries),len(p2.entries)),(25,25,12))
        self.assertEqual(len({e.ids for p in (p0,p1,p2) for e in p.entries}),62)
        self.assertEqual(self.service.search('no match','players',2).page,0)

    def test_cache_invalidates(self):
        self.publish(); self.service.search()
        with patch('dashboard.services.entity_catalog.json.load',side_effect=AssertionError('unexpected parse')): self.assertEqual(self.service.search('7','players').total,2)
        self.report['players'].pop(); self.publish(); self.assertEqual(self.service.search('7','players').total,1)
        self.service.path.unlink(); self.assertEqual(self.service.search().state,'CATALOG_MISSING')

    def test_invalid_identity_not_silently_merged(self):
        self.report['players'].append(self.report['players'][0]); self.publish()
        with self.assertLogs('dashboard.services.entity_catalog',level='WARNING'): self.assertEqual(self.service.search().state,'CATALOG_ERROR')

    def test_warning_and_validation(self):
        self.report['errors'].append({'error':'test'}); self.publish(); self.assertEqual(self.service.search().state,'CATALOG_WARNINGS')
        for args in [('x','bad',0),('x','all',-1),('x'*161,'all',0)]:
            with self.assertRaises(ValueError): self.service.search(*args)

    def test_routes(self):
        self.assertEqual(parse_detail('/players/1/5/7'),('players',(1,5,7)))
        self.assertEqual(resolve_route('/players/1/5/7').path,'/players')
        for path in ['/players/1/7','/teams/0/1','/games/1/../2','/competitions/01']:
            self.assertIsNone(resolve_route(path))


@unittest.skipUnless(importlib.util.find_spec('dash'),'Dash required')
class CatalogHTTPTests(unittest.TestCase):
    def test_home_and_detail(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        with tempfile.TemporaryDirectory() as root:
            service=EntityCatalog(root); service.path.parent.mkdir(parents=True); service.path.write_text(json.dumps(fixture()),encoding='utf-8')
            app=create_app(DashboardConfig(root))
            with app.server.test_client() as client:
                for path,expected in [('/', 'Global search'),('/players','Browse players'),('/competitions/1','EuroBasket 2025'),('/players/1/5/7','Greece'),('/players/1/6/7','Entry unavailable')]:
                    with client.post('/_dash-update-component',json={'output':'page-content.children','outputs':{'id':'page-content','property':'children'},'inputs':[{'id':'dashboard-url','property':'pathname','value':path},{'id':'refresh-catalog','property':'n_clicks','value':0},{'id':'dashboard-url','property':'search','value':''}],'state':[],'changedPropIds':['dashboard-url.pathname']}) as res:
                        self.assertEqual(res.status_code,200,res.get_data(as_text=True)); self.assertIn(expected,res.get_data(as_text=True))

    def test_search_callback_registered(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        with tempfile.TemporaryDirectory() as root:
            app=create_app(DashboardConfig(root)); self.assertTrue(any('catalog-results.children' in key for key in app.callback_map))
