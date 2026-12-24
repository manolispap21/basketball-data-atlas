import importlib.util
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.player_profile import player_query,player_page,minutes_seconds
from dashboard.services.queries import QueryInputError
from dashboard.services.entity_catalog import EntityCatalog
from tests.test_dashboard_entity_catalog import fixture,counts


class PlayerQueryTests(unittest.TestCase):
    def test_exact_identity(self):
        for view,table in [('summary','player_competition_stats'),('games','player_game_stats')]:
            q=player_query(1,5,7,view)
            self.assertEqual((q.job,q.table,q.competitions,q.filters),('players_box',table,(1,),(('organisation_id','=',5),('player_id','=',7))))
            self.assertLessEqual(len(q.columns),64)
        q=player_query(1,5,7,'games',50);self.assertEqual(q.offset,50);self.assertEqual(q.order_by[-1],('game_id','desc'))

    def test_invalid_queries(self):
        for a in [(0,5,7,'summary'),(1,True,7,'games'),(1,5,0,'games'),(1,5,7,'summary',50),(1,5,7,'games',1),(1,5,7,'career')]:
            with self.assertRaises(QueryInputError):player_query(*a)

    def page(self,rows=(),token='abc',availability='AVAILABLE',more=False):
        return SimpleNamespace(rows=list(rows),coverage=[dict(availability=availability,receipt_sha256=token,missing_columns=[])],summary={availability:1},source_freshness='NOT_CHECKED',has_more=more)

    def test_publication(self):
        p=self.page([dict(competition_id=1,organisation_id=5,player_id=7)])
        service=SimpleNamespace(page=lambda q:p)
        result,token,message=player_page(service,1,5,7,'summary',previous='abc')
        self.assertIs(result,p);self.assertEqual(token,'abc');self.assertIn('NOT_CHECKED',message)
        with self.assertRaises(QueryInputError):player_page(service,1,5,7,'games',50,'old')

    def test_wrong_identity(self):
        for r in [dict(competition_id=2,organisation_id=5,player_id=7),dict(competition_id=1,organisation_id=6,player_id=7),dict(competition_id=1,organisation_id=5,player_id=8)]:
            with self.assertRaises(QueryInputError):player_page(SimpleNamespace(page=lambda q:self.page([r])),1,5,7,'games')

    def test_unavailable_and_duplicate(self):
        self.assertIsNone(player_page(SimpleNamespace(page=lambda q:self.page(availability='NOT_MATERIALIZED')),1,5,7,'summary')[1])
        r=dict(competition_id=1,organisation_id=5,player_id=7)
        for p in (self.page([r,r]),self.page([r],more=True)):
            with self.assertRaises(QueryInputError):player_page(SimpleNamespace(page=lambda q:p),1,5,7,'summary')

    def test_minutes(self):
        self.assertEqual(minutes_seconds(1859),'30:59');self.assertEqual(minutes_seconds(0),'0:00')
        for x in (None,True,-1,1.5,float('nan'),float('inf')):self.assertEqual(minutes_seconds(x),'—')


class PlayerCareerTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.catalog=EntityCatalog(tmp.name);self.report=fixture()
        self.report['players'] += [dict(competition_id=1,organisation_id=5,player_id=8,first_name='Νίκος',last_name='Test'),dict(competition_id=1,organisation_id=6,player_id=7,first_name='Alternate spelling')]
        self.publish()

    def publish(self):
        counts(self.report);p=self.catalog.path;p.parent.mkdir(parents=True,exist_ok=True);t=p.with_suffix('.tmp');t.write_text(json.dumps(self.report),encoding='utf-8');t.replace(p)

    def test_exact_id_not_name(self):
        status,rows,n=self.catalog.player_career(7)
        self.assertEqual(n,3);self.assertEqual({r.ids for r in rows},{(1,5,7),(1,6,7),(2,6,7)})
        self.assertEqual(status.state,'CATALOG_AVAILABLE')

    def test_pagination(self):
        pages=[self.catalog.player_career(7,i,1) for i in range(3)]
        self.assertEqual(len({p[1][0].ids for p in pages}),3)
        self.assertEqual(self.catalog.player_career(7,3,1)[1],())

    def test_reload_and_missing(self):
        self.report['players'].pop();self.publish();self.assertEqual(self.catalog.player_career(7)[2],2)
        self.catalog.path.unlink();self.assertEqual(self.catalog.player_career(7)[0].state,'CATALOG_MISSING')
        for a in [(True,),(0,),(7,-1),(7,0,201)]:
            with self.assertRaises(ValueError):self.catalog.player_career(*a)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class PlayerUITests(unittest.TestCase):
    def test_profile_integration(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        from dashboard.components.catalog_browser import detail_view
        with TemporaryDirectory() as root:
            service=EntityCatalog(root);service.path.parent.mkdir(parents=True);service.path.write_text(json.dumps(fixture()),encoding='utf-8')
            self.assertIn('Player profile',str(detail_view(service,('players',(1,5,7)))))
            app=create_app(DashboardConfig(root));self.assertTrue(any('player-profile-content' in k for k in app.callback_map))

    def test_game_links_and_participation(self):
        from dashboard.components.player_profile import render_box
        p=SimpleNamespace(rows=[dict(game_id=90,opp_organisation_id=6,opp_team_code='ESP',participation='DNP',points=999,seconds_played=0)])
        t=str(render_box(1,'games',p,'abc','AVAILABLE'))
        self.assertIn('/games/1/90',t);self.assertIn('/teams/1/6',t);self.assertIn('DNP',t);self.assertNotIn('999',t)
