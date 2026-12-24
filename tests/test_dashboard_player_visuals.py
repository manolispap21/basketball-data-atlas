import importlib.util
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.player_visuals import queries,load,radar_rows,FEATURES,SCOPES
from dashboard.services.queries import QueryInputError


def page(rows,availability='AVAILABLE',more=False,comp=1,missing=()):
    return SimpleNamespace(rows=rows,has_more=more,coverage=[dict(competition_id=comp,availability=availability,receipt_sha256='verified',missing_columns=list(missing))],summary={availability:1},source_freshness='NOT_CHECKED')


def shot(**kw):
    return dict(dict(competition_id=1,organisation_id=5,direction='OFF',kind='SHOOTER',group='7',dimension='VALUE',statistic_system='FLS',bucket='3',state='',fga=10,fgm=0,efg_pct=0),**kw)


def ranks(kind='role',scope='COMPETITION'):
    return [dict(competition_id=1,player_id=7,scope=scope,metric=m,status='ELIGIBLE',percentile=i*10,value=i,peer_count=20,peer_group='ALL',direction='high') for i,m in enumerate(FEATURES[kind])]


def service(a,b):
    return SimpleNamespace(batch=lambda qs:SimpleNamespace(pages=(a,b),total_ms=1))


class PlayerVisualTests(unittest.TestCase):
    def test_query_exact_scope(self):
        for dim in ('ZONE','STYLE','VALUE','GEOMETRIC_ZONE','DISTANCE_BAND'):
            a,b=queries(1,5,7,dim)
            self.assertEqual(a.filters,(('organisation_id','=',5),('direction','=','OFF'),('kind','=','SHOOTER'),('group','=','7'),('dimension','=',dim)))
            self.assertEqual(b.filters,(('player_id','=',7),))
            self.assertEqual(b.competitions,(1,))
        for args in [(1,True,7,'VALUE'),(1,5,-1,'VALUE'),(1,5,7,'INVALID')]:
            with self.assertRaises(QueryInputError):queries(*args)

    def test_independent_publications(self):
        d=load(service(page([shot()]),page([], 'UNAVAILABLE')),1,5,7,'VALUE')
        self.assertEqual(d['shots']['rows'][0]['efg_pct'],0)
        self.assertEqual(d['ranks']['rows'],[]);self.assertIsNone(d['ranks']['receipt'])
        self.assertEqual(d['identity'],[1,5,7])

    def test_unverified_and_overflow_not_partial(self):
        for p in (page([shot()], 'PREVIOUS_ONLY'),page([shot()],more=True),page([shot()],missing=['fga'])):
            self.assertEqual(load(service(p,page(ranks())),1,5,7,'VALUE')['shots']['rows'],[])

    def test_identity_validation(self):
        for p in (page([shot(organisation_id=6)]),page([shot(kind='TEAM')]),page([shot(),shot()]),page([],comp=2)):
            with self.assertRaises(QueryInputError):load(service(p,page(ranks())),1,5,7,'VALUE')
        with self.assertRaises(QueryInputError):load(service(page([shot()]),page([dict(ranks()[0],player_id=8)])),1,5,7,'VALUE')

    def test_source_systems_separate(self):
        d=load(service(page([shot(),shot(statistic_system='OTHER')]),page(ranks())),1,5,7,'VALUE')
        self.assertEqual(len(d['shots']['rows']),2)

    def test_radar_missing_ineligible_and_zero(self):
        r=ranks();r[1].update(status='LOW_PEER_COUNT',percentile=99);r.pop(2)
        axes=radar_rows(r,'COMPETITION','role')
        self.assertEqual(len(axes),6);self.assertEqual(axes[0]['percentile'],0);self.assertIsNone(axes[1]['percentile']);self.assertIsNone(axes[2]['percentile']);self.assertEqual(axes[2]['status'],'NO_PLAYER_ROW')
        self.assertTrue(all(a['percentile'] is None for a in radar_rows(r,'POSITION_EXACT','role')))

    def test_invalid_eligible_percentile(self):
        for values in (dict(percentile=101),dict(peer_count=0),dict(percentile=None)):
            r=ranks();r[0].update(values)
            with self.assertRaises(QueryInputError):radar_rows(r,'COMPETITION','role')

    @unittest.skipUnless(importlib.util.find_spec('plotly'),'Plotly required')
    def test_chart_partial_polygon(self):
        from dashboard.charts.player_visuals import radar_chart
        f=radar_chart(ranks(),'COMPETITION','role','dark');self.assertEqual(len(f.data[0].r),7);self.assertEqual(f.data[0].fill,'toself')
        f=radar_chart(ranks()[:-1],'COMPETITION','role','light');self.assertEqual(len(f.data[0].r),5);self.assertEqual(f.data[0].mode,'markers');self.assertIsNone(f.data[0].fill)
        self.assertEqual(len(radar_chart([], 'COMPETITION','production','light').data),0)

    @unittest.skipUnless(importlib.util.find_spec('plotly'),'Plotly required')
    def test_shot_chart_null_and_zero(self):
        from dashboard.charts.player_visuals import shot_chart
        f=shot_chart([shot(),shot(statistic_system='OTHER',efg_pct=None)],'VALUE','efg_pct','dark')
        self.assertEqual(list(f.data[0].x),[0,None]);self.assertEqual(len(set(f.data[0].y)),2)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class PlayerVisualUI(unittest.TestCase):
    def test_registration_and_detail(self):
        from dashboard.app import create_app
        from dashboard.components.catalog_browser import detail_view
        from dashboard.components.player_visuals import render_shots,render_radars
        from dashboard.services.entity_catalog import EntityCatalog
        from tests.test_dashboard_entity_catalog import fixture
        with TemporaryDirectory() as root:
            c=EntityCatalog(root);c.path.parent.mkdir(parents=True);c.path.write_text(json.dumps(fixture()),encoding='utf-8')
            s=str(detail_view(c,('players',(1,5,7))))
            self.assertIn('Player visualizations',s);self.assertIn('Player sections',s);self.assertIn('Career analytics & development',s)
            app=create_app();self.assertTrue(any('player-visuals-radars' in k for k in app.callback_map))
            d=load(service(page([shot()]),page(ranks())),1,5,7,'VALUE')
            self.assertIn('profile-grid-table',str(render_shots(d,'efg_pct','dark')))
            self.assertIn('player-visuals-production',str(render_radars(d,'COMPETITION','light')))
