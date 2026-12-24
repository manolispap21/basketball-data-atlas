import importlib.util
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.team_profile import team_query, team_page, value, game_outcome
from dashboard.services.queries import QueryInputError
from dashboard.services.entity_catalog import EntityCatalog, schedule_organisation_id
from tests.test_dashboard_entity_catalog import fixture, counts


class TeamQueryTests(unittest.TestCase):
    def test_exact_team_queries(self):
        for view,job,table in [('summary','teams_box','team_competition_stats'),('players','players_box','player_competition_stats'),('games','teams_box','team_game_stats')]:
            q=team_query(208853,5,view)
            self.assertEqual((q.job,q.table,q.competitions,q.filters),(job,table,(208853,),(('organisation_id','=',5),)))
            self.assertIn('organisation_id',q.columns)
        q=team_query(1,5,'games',50)
        self.assertEqual(q.offset,50)
        self.assertEqual(q.order_by[-1],('game_id','desc'))
        self.assertNotIn(('team_side','=','A'),q.filters)

    def test_invalid_queries(self):
        for args in [(0,5,'summary'),(1,True,'games'),(1,0,'players'),(1,5,'summary',50),(1,5,'games',1),(1,5,'other')]:
            with self.assertRaises(QueryInputError): team_query(*args)

    def sample(self,rows=(),token='abc',availability='AVAILABLE',more=False):
        return SimpleNamespace(rows=list(rows),coverage=[dict(availability=availability,receipt_sha256=token,missing_columns=[])],summary={availability:1},source_freshness='NOT_CHECKED',has_more=more)

    def test_snapshot_and_identity(self):
        p=self.sample([{'organisation_id':5}]); service=SimpleNamespace(page=lambda q:p)
        result,token,message=team_page(service,1,5,'players',previous='abc')
        self.assertIs(result,p); self.assertEqual(token,'abc'); self.assertIn('NOT_CHECKED',message)
        with self.assertRaises(QueryInputError): team_page(service,1,5,'players',50,'old')
        with self.assertRaises(QueryInputError): team_page(service,1,6,'players')

    def test_unavailable_and_duplicate(self):
        p=self.sample(availability='NOT_MATERIALIZED')
        self.assertIsNone(team_page(SimpleNamespace(page=lambda q:p),1,5,'games')[1])
        p=self.sample([{'organisation_id':5}]*2)
        with self.assertRaises(QueryInputError): team_page(SimpleNamespace(page=lambda q:p),1,5,'summary')

    def test_display_and_results(self):
        self.assertEqual(value(None),'—'); self.assertEqual(value(0,decimals=1,percent=True),'0.0%')
        self.assertEqual(value(-8,signed=True),'-8'); self.assertEqual(value(9,signed=True),'+9')
        self.assertEqual(game_outcome({'win':True,'loss':False}),'W')
        self.assertEqual(game_outcome({'win':0,'loss':1}),'L')
        self.assertEqual(game_outcome({'win':1,'loss':None}),'—')
        self.assertEqual(game_outcome({'win':1,'loss':1}),'—')


class TeamMembershipTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.catalog=EntityCatalog(tmp.name); self.report=fixture()
        self.report['players'] += [{'competition_id':1,'organisation_id':6,'player_id':7,'first_name':'Same person'}, {'competition_id':2,'organisation_id':5,'player_id':8,'first_name':'Other edition'}]
        self.report['games'] += [{'competition_id':1,'game_id':91,'team_a_organisation_id':5,'date':'2024-01-01'}, {'competition_id':1,'game_id':92,'team_b_organisation_id':5.0,'date':'2025-01-01'}, {'competition_id':2,'game_id':93,'team_a_organisation_id':5}, {'competition_id':1,'game_id':94,'team_a_organisation_id':6,'team_a_code':'GRE'}]
        self.publish()

    def publish(self):
        counts(self.report); p=self.catalog.path;p.parent.mkdir(parents=True,exist_ok=True)
        t=p.with_suffix('.tmp');t.write_text(json.dumps(self.report),encoding='utf-8');t.replace(p)

    def test_exact_roster(self):
        status,rows,total=self.catalog.team_members(1,5,'players')
        self.assertEqual(total,1);self.assertEqual(rows[0].ids,(1,5,7))
        self.assertEqual(status.state,'CATALOG_AVAILABLE')

    def test_schedule_both_sides_no_code_fallback(self):
        _,rows,total=self.catalog.team_members(1,5,'games',0,1)
        self.assertEqual(total,2);self.assertEqual(rows[0].ids,(1,91))
        self.assertEqual(self.catalog.team_members(1,5,'games',1,1)[1][0].ids,(1,92))

    def test_invalid_and_missing(self):
        for args in [(True,5,'games'),(1,0,'players'),(1,5,'teams'),(1,5,'games',-1),(1,5,'games',0,201)]:
            with self.assertRaises(ValueError): self.catalog.team_members(*args)
        self.catalog.path.unlink();status,rows,n=self.catalog.team_members(1,5,'players');self.assertEqual((status.state,rows,n),('CATALOG_MISSING',(),0))

    def test_reload_and_id_parsing(self):
        self.assertEqual(self.catalog.team_members(1,5,'games')[2],2)
        self.report['games'].pop(1);self.publish();self.assertEqual(self.catalog.team_members(1,5,'games')[2],1)
        for x in ('0','-1','1.2','01','NaN',None,True,'５'):
            self.assertIsNone(schedule_organisation_id(x))
        self.assertEqual(schedule_organisation_id('5.0'),5)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class TeamUITests(unittest.TestCase):
    def test_profile_integration(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        from dashboard.components.catalog_browser import detail_view
        with TemporaryDirectory() as root:
            service=EntityCatalog(root);service.path.parent.mkdir(parents=True);service.path.write_text(json.dumps(fixture()),encoding='utf-8')
            self.assertIn('Team profile',str(detail_view(service,('teams',(1,5)))))
            app=create_app(DashboardConfig(root)); self.assertTrue(any('team-profile-content' in k for k in app.callback_map))

    def test_links_and_side_b_score(self):
        from dashboard.components.team_profile import render_box
        p=SimpleNamespace(rows=[dict(game_id=90,team_side='B',opp_team_name='A',opp_organisation_id=6,points=81,opp_points=70,win=True,loss=False)])
        t=str(render_box(1,5,'games',p,'abc','AVAILABLE'))
        self.assertIn('81 – 70',t);self.assertIn('/games/1/90',t);self.assertIn('/teams/1/6',t)
        p=SimpleNamespace(rows=[dict(player_id=7,first_name='Test')]);t=str(render_box(1,5,'players',p,'abc','AVAILABLE'))
        self.assertIn('/players/1/5/7',t)
