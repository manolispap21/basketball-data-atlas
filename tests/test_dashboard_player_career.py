import importlib.util
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.entity_catalog import EntityCatalog
from dashboard.services.player_career import context, select, queries, load, validate, metrics, season_key
from dashboard.services.queries import QueryInputError
from dashboard.player_display import PLAYER_VIEWS
from tests.test_dashboard_entity_catalog import fixture, counts


def page(rows, states=None, more=False, missing=()):
    states=states or {1:'AVAILABLE',2:'AVAILABLE'}
    return SimpleNamespace(rows=rows,has_more=more,coverage=[dict(competition_id=c,availability=s,receipt_sha256='verified',missing_columns=['field'] if c in missing else []) for c,s in states.items()],summary={'AVAILABLE':len(states)},source_freshness='NOT_CHECKED')


def entry(comp,org,**fields):return dict(competition_id=comp,organisation_id=org,player_id=7,**fields)


class CareerTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.catalog=EntityCatalog(tmp.name)
        report=fixture();report['competitions'][0].update(age='Senior',gender='Men',type='National');report['competitions'][1].update(season='2024',age='U18',gender='Men',type='National')
        report['players'] += [dict(competition_id=1,organisation_id=6,player_id=7,first_name='Other spelling'),dict(competition_id=1,organisation_id=5,player_id=8,first_name='Νίκος',last_name='Test')]
        counts(report);self.catalog.path.parent.mkdir(parents=True);self.catalog.path.write_text(json.dumps(report),encoding='utf-8')
        self.status,self.rows=context(self.catalog,7)

    def test_exact_context_and_order(self):
        self.assertEqual([(r['competition_id'],r['organisation_id']) for r in self.rows],[(2,6),(1,5),(1,6)])
        self.assertEqual([r['age'] for r in self.rows],['U18','Senior','Senior'])
        self.assertEqual(self.rows[-1]['player'],'Other spelling')
        self.assertEqual(context(self.catalog,8)[1][0]['player_id'],8)

    def test_filters(self):
        self.assertEqual(len(select(self.rows,{'age':'Senior'},[1])),2)
        self.assertEqual(select(self.rows,{'season':'2024'},[1]),[])
        self.assertEqual(select(self.rows,{'age':'U18'})[0]['competition_id'],2)
        for f,e in [({'name':'test'},None),({},[True]),({},[3])]:
            with self.assertRaises(QueryInputError):select(self.rows,f,e)

    def test_contract(self):
        for view,(_,job,rates,_) in PLAYER_VIEWS.items():
            qs=queries(7,self.rows,view)
            self.assertEqual(len(qs),1 if job=='players_box' else 2)
            self.assertEqual(qs[-1].job,job)
            for q in qs:
                self.assertEqual(q.competitions,(1,2));self.assertEqual(q.filters,(('player_id','=',7),));self.assertLessEqual(len(q.columns),64)
            for rate in rates:
                self.assertIn(rate.field+'_games',qs[-1].columns);self.assertIn(rate.field+'_denominator',qs[-1].columns)
        with self.assertRaises(QueryInputError):queries(7,[entry(i,5) for i in range(1,34)],'player_shooting')
        with self.assertRaises(QueryInputError):queries(7,[entry(1,i) for i in range(1,202)],'player_shooting')

    def test_same_job_and_missing_row(self):
        a=entry(1,5,points_per_game=0,points_games=5,fg3_pct=0,fg3_pct_games=5,fg3_pct_denominator=10)
        svc=SimpleNamespace(batch=lambda qs:SimpleNamespace(pages=(page([a]),)))
        d=load(svc,self.catalog,7,'player_shooting',{})
        self.assertEqual(d['selected'],3);self.assertEqual(d['rows'][1]['points_per_game'],0);self.assertEqual(d['rows'][1]['fg3_pct_denominator'],10)
        self.assertEqual(d['rows'][0]['box_status'],'NO_PLAYER_ROW');self.assertIsNone(d['rows'][0]['points_per_game'])

    def test_separate_advanced_coverage_no_fallback(self):
        b=entry(1,5,points_per_game=12,points_games=2);a=entry(1,5,reconstructed_strict_points_per100_estimated=99)
        svc=SimpleNamespace(batch=lambda qs:SimpleNamespace(pages=(page([b]),page([a],{1:'PREVIOUS_ONLY',2:'UNAVAILABLE'}))))
        d=load(svc,self.catalog,7,'player_per100_strict',{})['rows']
        self.assertEqual(d[1]['points_per_game'],12);self.assertIsNone(d[1]['reconstructed_strict_points_per100_estimated']);self.assertEqual(d[1]['rate_status'],'PREVIOUS_ONLY');self.assertEqual(d[0]['rate_status'],'UNAVAILABLE')

    def test_missing_columns(self):
        a=entry(1,5,points_per_game=12)
        svc=SimpleNamespace(batch=lambda qs:SimpleNamespace(pages=(page([a],missing=(1,)),)))
        d=load(svc,self.catalog,7,'player_shooting',{})['rows'][1]
        self.assertEqual(d['box_status'],'MISSING_COLUMNS');self.assertIsNone(d['points_per_game'])

    def test_reject_duplicate_wrong_coverage_and_overflow(self):
        a=entry(1,5);expected={(1,5,7)}
        for p in (page([a,a]),page([entry(1,6)]),page([a],{1:'AVAILABLE'}),page([a],more=True)):
            with self.assertRaises(QueryInputError):validate(p,expected,{1,2})

    def test_empty_scope_no_queries(self):
        d=load(None,self.catalog,7,'player_shooting',{'age':'U99'})
        self.assertEqual(d['rows'],[]);self.assertEqual(d['indexed'],3)

    @unittest.skipUnless(importlib.util.find_spec('plotly'),'Plotly required')
    def test_chart_grouping_and_minimum(self):
        from dashboard.charts.player_career import career_chart
        rows=[{**r,'points_per_game':i,'points_games':i+1} for i,r in enumerate(self.rows)]
        f=career_chart(rows,'player_shooting','points_per_game',1,'dark');self.assertEqual(len(f.data),2);self.assertTrue(all(t.mode=='markers' for t in f.data));self.assertEqual(list(f.data[0].y),[0]);self.assertEqual(list(f.data[1].y),[1,2])
        f=career_chart(rows,'player_shooting','points_per_game',3,'light');self.assertEqual(len(f.data),1);self.assertEqual(list(f.data[0].y),[2])


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class CareerUI(unittest.TestCase):
    def test_registration_and_detail(self):
        from dashboard.app import create_app
        from dashboard.components.catalog_browser import detail_view
        from dashboard.components.player_career import render
        with TemporaryDirectory() as root:
            catalog=EntityCatalog(root);catalog.path.parent.mkdir(parents=True);catalog.path.write_text(json.dumps(fixture()),encoding='utf-8')
            self.assertIn('Career analytics & development',str(detail_view(catalog,('players',(1,5,7)))))
            app=create_app();self.assertTrue(any('player-career-content' in k for k in app.callback_map))
            _,rows=context(catalog,7)
            for r in rows:r.update(box_status='VERIFIED_ROW',rate_status='VERIFIED_ROW')
            s=str(render(dict(rows=rows,view='player_shooting')));self.assertIn('profile-grid-table',s);self.assertIn('/players/1/5/7',s)
