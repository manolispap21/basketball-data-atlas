import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.competition_overview import overview_query, overview_page, publication_token, display
from dashboard.services.queries import QueryInputError
from dashboard.services.entity_catalog import EntityCatalog
from tests.test_dashboard_entity_catalog import fixture, counts


class OverviewTests(unittest.TestCase):
    def test_team_query(self):
        q=overview_query(208853,'teams')
        self.assertEqual((q.job,q.table,q.competitions),('teams_box','team_competition_stats',(208853,)))
        self.assertEqual(q.order_by,(('win_pct','desc'),('point_diff','desc'),('organisation_id','asc')))
        self.assertIn('box_coverage_pct',q.columns)

    def test_result_query_only_a(self):
        q=overview_query(208853,'results',50)
        self.assertEqual(q.table,'team_game_stats')
        self.assertEqual(q.filters,(('team_side','=','A'),))
        self.assertEqual(q.offset,50)
        self.assertEqual(q.page_size,50)
        self.assertEqual(q.order_by[-1],('game_id','desc'))

    def test_bounds(self):
        for args in [(0,'teams',0),(1,'teams',1),(1,'results',-50),(1,'unknown',0),(1,'teams',True)]:
            with self.assertRaises(QueryInputError): overview_query(*args)

    def sample(self,availability='AVAILABLE',token='abc',missing=()):
        return SimpleNamespace(coverage=[dict(availability=availability,receipt_sha256=token,missing_columns=missing)],summary={availability:1},source_freshness='NOT_CHECKED',rows=[])

    def test_publication_change(self):
        p=self.sample(); service=SimpleNamespace(page=lambda q:p)
        actual,token,msg=overview_page(service,1,'teams',previous='abc')
        self.assertIs(actual,p); self.assertEqual(token,'abc'); self.assertIn('NOT_CHECKED',msg)
        with self.assertRaises(QueryInputError): overview_page(service,1,'teams',50,'other')

    def test_unavailable_or_incomplete_token(self):
        for page in [self.sample('NOT_MATERIALIZED'),self.sample(missing=('points',)),self.sample(token=None)]:
            self.assertIsNone(publication_token(page))
            with self.assertRaises(QueryInputError): overview_page(SimpleNamespace(page=lambda q:page),1,'results',50,'old')
        self.assertEqual(publication_token(self.sample('EMPTY')),'abc')

    def test_display_null_zero_and_percent(self):
        self.assertEqual(display(None),'—'); self.assertEqual(display(0),'0')
        self.assertEqual(display(0,percent=True),'0.0%'); self.assertEqual(display(55.56,percent=True),'55.6%')
        self.assertEqual(display(80.0),'80')


class MembershipTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.catalog=EntityCatalog(tmp.name); self.report=fixture()
        self.report['games'].extend([{'competition_id':1,'game_id':91,'date':'2024-01-01'}, {'competition_id':1,'game_id':92}, {'competition_id':2,'game_id':93,'date':'2023-01-01'}]); self.publish()

    def publish(self):
        counts(self.report); p=self.catalog.path;p.parent.mkdir(parents=True,exist_ok=True)
        t=p.with_suffix('.tmp');t.write_text(json.dumps(self.report),encoding='utf-8');t.replace(p)

    def test_exact_membership_and_order(self):
        status,rows,total=self.catalog.competition_members(1,'games',0,2)
        self.assertEqual(status.state,'CATALOG_AVAILABLE'); self.assertEqual(total,3)
        self.assertEqual([r.ids[-1] for r in rows],[91,90]); self.assertEqual(self.catalog.competition_members(1,'games',2,2)[1][0].ids[-1],92)
        self.assertEqual(self.catalog.competition_members(2,'teams')[2],0)

    def test_missing_and_refresh(self):
        self.catalog.competition_members(1,'games');self.report['games'].pop(0);self.publish()
        self.assertEqual(self.catalog.competition_members(1,'games')[2],2)
        self.catalog.path.unlink();status,rows,n=self.catalog.competition_members(1,'games');self.assertEqual((status.state,rows,n),('CATALOG_MISSING',(),0))

    def test_invalid_membership(self):
        for args in [(1,'players'),(True,'games'),(1,'games',-1),(1,'games',0,201)]:
            with self.assertRaises(ValueError): self.catalog.competition_members(*args)


@unittest.skipUnless(importlib.util.find_spec('dash'),'Dash required')
class OverviewUITests(unittest.TestCase):
    def test_panel_and_callback_registration(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        from dashboard.components.competition_overview import panel
        from dashboard.services.entity_catalog import Entry
        p=panel(Entry('competitions',(1,),'Test','Test',(('scheduled_games','76'),),''))
        self.assertIn('Competition overview',str(p))
        with TemporaryDirectory() as root:
            app=create_app(DashboardConfig(root)); self.assertTrue(any('competition-overview-content' in k for k in app.callback_map))

    def test_render_scores_and_links(self):
        from dashboard.components.competition_overview import render_box
        p=SimpleNamespace(rows=[dict(game_id=90,team_name='A',opp_team_name='B',points=81,opp_points=70,organisation_id=5,opp_organisation_id=6)])
        text=str(render_box(1,'results',p,'AVAILABLE'))
        self.assertIn('81 – 70',text);self.assertIn('/games/1/90',text);self.assertIn('/teams/1/5',text)
