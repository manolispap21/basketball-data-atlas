import importlib.util
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.competition_visuals import comparison_queries, load_comparison, coverage_projection, METHODS, FACTORS
from dashboard.services.queries import QueryInputError
from dashboard.services.entity_catalog import EntityCatalog
from dashboard.services.grid_queries import TEAM_RATING_SOURCES
from dashboard.charts.competition import rating_scatter, factor_bars, method_bars
from tests.test_dashboard_entity_catalog import fixture, counts


def page(rows=(), availability='AVAILABLE',more=False,missing=()):
    return SimpleNamespace(rows=list(rows),coverage=[dict(availability=availability,receipt_sha256='abc',missing_columns=missing)],summary={availability:1},source_freshness='NOT_CHECKED',has_more=more)

class VisualServiceTests(unittest.TestCase):
    def test_queries(self):
        qs=comparison_queries(208853)
        self.assertEqual(len(qs),5);self.assertEqual([q.job for q in qs],['teams_box','teams','teams','teams','teams_box'])
        self.assertTrue(all(q.competitions==(208853,) and q.page_size==200 for q in qs))
        self.assertIn('reconstructed_strict_ortg',qs[3].columns)
        self.assertIn('opp_efg_pct',qs[4].columns)
        with self.assertRaises(QueryInputError): comparison_queries(0)

    def test_single_batch_and_missing(self):
        calls=[]
        def batch(q):
            calls.append(q);return SimpleNamespace(pages=(page([{'organisation_id':1}]),page(availability='NOT_MATERIALIZED'),page(missing=('ortg',)),page(more=True),page()),total_ms=120)
        result=load_comparison(SimpleNamespace(batch=batch),1)['datasets']
        self.assertEqual(len(calls),1);self.assertEqual(result[METHODS[0]]['rows'],[{'organisation_id':1}])
        for k in METHODS[1:]: self.assertEqual(result[k]['rows'],[])
        self.assertIn('rather than truncated',result[METHODS[3]]['message'])

    def test_incomplete_batch(self):
        with self.assertRaises(QueryInputError): load_comparison(SimpleNamespace(batch=lambda q:SimpleNamespace(pages=())),1)

    def test_catalog_projection(self):
        r={'competition_id':1,'job':'teams','table':'test','availability':'EMPTY','rows':0,'diagnostic':False}
        r2=dict(r,competition_id=2,rows=None,availability='NOT_MATERIALIZED')
        self.assertEqual(coverage_projection([r,r2]),{1:(('teams','test','EMPTY',0,False),),2:(('teams','test','NOT_MATERIALIZED',None,False),)})
        with self.assertRaises(ValueError): coverage_projection([r,r])

    def test_catalog_refresh(self):
        with TemporaryDirectory() as root:
            e=EntityCatalog(root); raw=fixture();raw['tables']=[dict(competition_id=1,job='teams',table='test',availability='EMPTY',rows=0,diagnostic=False)];counts(raw)
            e.path.parent.mkdir(parents=True);e.path.write_text(json.dumps(raw))
            self.assertEqual(e.competition_coverage(1)[1][0][3],0);self.assertEqual(e.competition_coverage(2)[1],())
            raw['tables'][0]['rows']=12;raw['tables'][0]['availability']='AVAILABLE';e.path.write_text(json.dumps(raw))
            self.assertEqual(e.competition_coverage(1)[1][0][3],12)
            e.path.unlink();self.assertEqual(e.competition_coverage(1)[0].state,'CATALOG_MISSING')

class VisualFigureTests(unittest.TestCase):
    def test_scatter_complete_pairs_and_axes(self):
        rows=[dict(organisation_id=1,team_name='<b>x',estimated_ortg=110,estimated_drtg=90,estimated_games=3),dict(organisation_id=2,estimated_ortg=100,estimated_drtg=None)]
        f=rating_scatter(rows,METHODS[0],'dark');self.assertEqual(list(f.data[0].x),[90]);self.assertEqual(f.layout.xaxis.autorange,'reversed');self.assertIn('&lt;b&gt;',f.data[0].text[0]);self.assertEqual(f.data[0].customdata[0][0],3)

    def test_factor_null_and_zero(self):
        f=factor_bars([dict(organisation_id=1,team_name='A',efg_pct=0,opp_efg_pct=None)],'efg','light')
        self.assertEqual(list(f.data[0].x),[0]);self.assertEqual(list(f.data[1].x),[None]);self.assertEqual(f.layout.paper_bgcolor,'#ffffff')

    def test_methods_do_not_fallback(self):
        data={k:{'rows':[]} for k in METHODS};data[METHODS[0]]['rows']=[dict(organisation_id=5,estimated_ortg=100,estimated_drtg=95,estimated_net_rating=5)]
        f=method_bars(data,5,'dark');self.assertEqual(list(f.data[0].y),[100,None,None,None]);self.assertEqual(list(f.data[2].y),[5,None,None,None])
        self.assertEqual(len(method_bars(data,7,'dark').data),0)

    def test_empty(self):
        self.assertEqual(len(rating_scatter([],METHODS[0],'light').data),0);self.assertEqual(len(factor_bars([],'tov','dark').data),0)

@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash dependencies required')
class VisualUITests(unittest.TestCase):
    def test_registration_and_panel(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        from dashboard.components.competition_visuals import panel
        with TemporaryDirectory() as root:
            app=create_app(DashboardConfig(root)); self.assertTrue(any('competition-visuals-charts' in k for k in app.callback_map)); self.assertIn('Load / refresh comparisons',str(panel(1,EntityCatalog(root))))
