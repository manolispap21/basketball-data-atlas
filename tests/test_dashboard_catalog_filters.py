import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from dashboard.services.entity_catalog import EntityCatalog
from dashboard.services.lineup_labels import label_rows
from tests.test_dashboard_entity_catalog import fixture, counts


class CatalogFilterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.service=EntityCatalog(tmp.name); self.report=fixture()
        self.report['competitions'][0].update(gender='MEN',age='SENIOR',zone='EUROPE',snapshot_status='MANIFEST_ONLY')
        self.report['competitions'][1].update(gender='WOMEN',age='U16',zone='EUROPE')
        self.publish()

    def publish(self):
        p=self.service.path; p.parent.mkdir(parents=True,exist_ok=True)
        counts(self.report); t=p.with_suffix('.tmp'); t.write_text(json.dumps(self.report),encoding='utf-8'); t.replace(p)

    def test_exact_filters_all_kinds(self):
        result=self.service.search('', 'all', filters={'gender':'MEN','zone':'EUROPE'})
        self.assertEqual(result.total,4)
        self.assertTrue(all(r.ids[0]==1 for r in result.entries))
        self.assertEqual(self.service.search('νικος','players',filters={'age':'U16'}).total,1)
        self.assertEqual(self.service.search('', 'players',filters={'snapshot_status':'MANIFEST_ONLY'}).total,1)

    def test_competition_filter_distinct_from_player_id(self):
        self.assertEqual(self.service.search('7','players').total,2)
        result=self.service.search('7','players',filters={'competition_id':'2'})
        self.assertEqual([r.ids for r in result.entries],[(2,6,7)])
        self.assertIn(('2','Youth 2024 · 2'),result.competition_choices)

    def test_missing_metadata_and_facets(self):
        self.assertEqual(self.service.search('', 'competitions',filters={'season':'2025'}).total,1)
        self.assertEqual(self.service.search('', 'competitions',filters={'gender':'men'}).total,0)
        self.assertEqual(dict(self.service.search().facets)['gender'],('MEN','WOMEN'))

    def test_invalid_filter(self):
        for f in ([], {'unexpected':'x'},{'age':None},{'age':''}):
            with self.assertRaises(ValueError): self.service.search(filters=f)

    def test_filters_invalidate_and_reset_page(self):
        self.assertEqual(self.service.search('', 'players',10,{'gender':'MEN'}).page,0)
        self.report['competitions'][0]['gender']='WOMEN'; self.publish()
        self.assertEqual(self.service.search('', 'players',filters={'gender':'MEN'}).total,0)
        self.assertEqual(dict(self.service.search().facets)['gender'],('WOMEN',))

    def test_exact_lineup_identity_and_preservation(self):
        row={'organisation_id':5,'players':'[7,8,9,10,11]','plus_minus':0}
        status,rows=self.service.lineup_labels(1,[row])
        self.assertEqual(status.state,'CATALOG_AVAILABLE')
        self.assertEqual(rows[0]['lineup_names'],'Νίκος Test · ID 8 · ID 9 · ID 10 · ID 11')
        self.assertNotIn('lineup_names',row)
        self.assertEqual(rows[0]['players'],row['players']); self.assertEqual(rows[0]['plus_minus'],0)
        _,wrong=self.service.lineup_labels(2,[row]); self.assertTrue(wrong[0]['lineup_names'].startswith('ID 7'))
        _,wrong=self.service.lineup_labels(1,[dict(row,organisation_id=6)]); self.assertTrue(wrong[0]['lineup_names'].startswith('ID 7'))

    def test_name_refresh_and_missing_catalog(self):
        row={'organisation_id':5,'players':'[7,8,9,10,11]'}
        self.service.lineup_labels(1,[row]); self.report['players'][0]['first_name']='Changed'; self.publish()
        self.assertTrue(self.service.lineup_labels(1,[row])[1][0]['lineup_names'].startswith('Changed'))
        self.service.path.unlink(); self.assertTrue(self.service.lineup_labels(1,[row])[1][0]['lineup_names'].startswith('ID 7'))

    def test_malformed_lineup(self):
        for raw in ('not json','[7,7,9,10,11]','[true,2,3,4,5]',None):
            self.assertEqual(label_rows(1,[{'players':raw}],{})[0]['lineup_names'],str(raw) if raw is not None else '—')

    def test_numeric_tokens_exact(self):
        self.assertEqual(self.service.search('2025','players').total,1)
        self.assertEqual(self.service.search('202','players').total,0)

    def test_chart_labels(self):
        from dashboard.charts.ranking import ranking_figure
        row={'organisation_id':5,'players':'[7,8,9,10,11]','full_net_rating':10,'team_name':'Greece'}
        rows=self.service.lineup_labels(1,[row])[1]
        fig=ranking_figure('lineups','full_net_rating',rows)
        self.assertIn('Νίκος Test',fig.layout.yaxis.ticktext[0])


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class CatalogFilterUITests(unittest.TestCase):
    def test_grid_display_only(self):
        from dashboard.components.analytics_grid import make_grid
        cols=make_grid('lineups',1,1).children[-1].columnDefs
        names=next(c for c in cols if c['field']=='lineup_names')
        ids=next(c for c in cols if c['field']=='players')
        self.assertFalse(names['sortable']); self.assertFalse(names['filter']); self.assertTrue(ids['hide'])

    def test_search_callback_with_filters(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        from dashboard.services.entity_catalog import FACETS
        with tempfile.TemporaryDirectory() as root:
            service=EntityCatalog(root); service.path.parent.mkdir(parents=True); service.path.write_text(json.dumps(fixture()),encoding='utf-8')
            app=create_app(DashboardConfig(root)); key=next(k for k in app.callback_map if 'catalog-results.children' in k)
            item=lambda i,p,v: {'id':i,'property':p,'value':v}
            outputs=[{'id':i,'property':p} for i,p in [('catalog-results','children'),('catalog-page','data'),('catalog-page-label','children'),('catalog-prev','disabled'),('catalog-next','disabled')]+[('catalog-filter-'+k,'options') for k in FACETS]]
            inputs=[item('catalog-query','value','7'),item('catalog-kind','value','players'),item('catalog-prev','n_clicks',0),item('catalog-next','n_clicks',0)]+[item('catalog-filter-'+k,'value','2' if k=='competition_id' else None) for k in FACETS]
            with app.server.test_client() as client:
                with client.post('/_dash-update-component',json={'output':key,'outputs':outputs,'inputs':inputs,'state':[item('catalog-page','data',0)],'changedPropIds':['catalog-filter-competition_id.value']}) as res:
                    self.assertEqual(res.status_code,200,res.get_data(as_text=True))
                    results = res.get_json()['response']['catalog-results']['children']
                    items = results['props']['children'][-1]['props']['children']
                    hrefs = [item['props']['children']['props']['href'] for item in items]
                    self.assertEqual(hrefs, ['/players/2/6/7'])
