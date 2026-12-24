import importlib.util
import math
from types import SimpleNamespace
import unittest
from dashboard.services.team_opponents import VIEWS, opponent_query, opponent_page, tactical_display
from dashboard.services.queries import QueryInputError


def row(**extra):
    return dict(competition_id=1,organisation_id=5,**extra)


def service(rows=(),availability='AVAILABLE',token='abc',more=False,missing=()):
    p=SimpleNamespace(rows=list(rows),has_more=more,coverage=[dict(availability=availability,receipt_sha256=token,missing_columns=list(missing))],summary={availability:1},source_freshness='NOT_CHECKED')
    return SimpleNamespace(page=lambda q:p)


class OpponentTests(unittest.TestCase):
    def test_positions_distinct(self):
        for level in ('group','declared'):
            q=opponent_query(1,5,'position_'+level)
            self.assertEqual((q.job,q.table),('opponents_box','opponent_position_competition_stats'))
            self.assertEqual(q.filters,(('organisation_id','=',5),('position_level','=',level)))
            self.assertIn('points_per_covered_game',q.columns);self.assertIn('opponent_box_games',q.columns)

    def test_players_keys_and_page(self):
        q=opponent_query(1,5,'players',50)
        self.assertEqual(q.offset,50);self.assertEqual(q.order_by,(('points','desc'),('opponent_organisation_id','asc'),('player_id','asc')))
        self.assertEqual(q.filters,(('organisation_id','=',5),))
        for k in ('fg2_pct','fg3_pct','ft_pct'): self.assertIn(k,q.columns)

    def test_shot_filters(self):
        for view in VIEWS:
            q=opponent_query(1,5,view)
            self.assertLessEqual(len(q.columns),64)
            if view.startswith('shots_'):
                _,d,dimension=view.split('_',2)
                self.assertEqual(q.filters,(('organisation_id','=',5),('direction','=',d),('kind','=','TEAM'),('dimension','=',dimension)))
                self.assertIn(('statistic_system','asc'),q.order_by)

    def test_tactical_samples(self):
        for view,sample in [('tactical_event','event'),('tactical_possession','supported_full_event_checked')]:
            q=opponent_query(1,5,view);self.assertEqual(q.job,'opponents');self.assertIn(('sample','=',sample),q.filters)
            self.assertNotIn('ortg',q.columns);self.assertIn('off_possessions',q.columns)

    def test_invalid_queries(self):
        for args in [(0,5,'players'),(1,True,'players'),(1,0,'players'),(1,5,'bad'),(1,5,[]),(1,5,'players',1)]:
            with self.assertRaises(QueryInputError):opponent_query(*args)

    def test_publication_consistency(self):
        s=service([row(position_level='group',position_bucket='G')],more=True)
        p,t,msg=opponent_page(s,1,5,'position_group',previous='abc');self.assertEqual(t,'abc');self.assertTrue(p.has_more);self.assertIn('NOT_CHECKED',msg)
        with self.assertRaises(QueryInputError):opponent_page(s,1,5,'position_group',50,'old')
        for a in ('NOT_MATERIALIZED','PREVIOUS_ONLY','INVALID_PUBLICATION'):
            self.assertIsNone(opponent_page(service(availability=a),1,5,'players')[1])
        self.assertIsNone(opponent_page(service(missing=('points',)),1,5,'players')[1])
        self.assertEqual(opponent_page(service(availability='EMPTY'),1,5,'tactical_event')[1],'abc')

    def test_identity_validation(self):
        r=row(position_level='group',position_bucket='G')
        for bad in ([r,r],[dict(r,organisation_id=6)],[dict(r,competition_id=2)],[dict(r,position_level='declared')]):
            with self.assertRaises(QueryInputError):opponent_page(service(bad),1,5,'position_group')
        p=row(opponent_organisation_id=9,player_id=7)
        with self.assertRaises(QueryInputError):opponent_page(service([p,p]),1,5,'players')
        self.assertEqual(len(opponent_page(service([p,dict(p,opponent_organisation_id=8)]),1,5,'players')[0].rows),2)

    def test_event_and_possession_null_semantics(self):
        r=tactical_display(row(seconds=120,points_for=10,points_against=12,off_fg3_made=0,off_fg3_attempted=4,def_fg3_made=0,def_fg3_attempted=0))
        self.assertEqual((r['minutes'],r['plus_minus'],r['off_fg3_pct']),(2,-2,0));self.assertIsNone(r['def_fg3_pct']);self.assertIsNone(r['ortg']);self.assertIsNone(r['sample_minutes'])
        r=tactical_display(row(off_points=20,def_points=15,off_possessions=10,def_possessions=12,off_possession_seconds=90,def_possession_seconds=100))
        self.assertEqual((r['ortg'],r['drtg'],r['net_rating']),(200,125,75));self.assertIsNone(r['minutes']);self.assertIsNone(r['plus_minus']);self.assertAlmostEqual(r['sample_minutes'],190/60)
        r=tactical_display(row(off_points=0,off_possessions=0,def_points=0,def_possessions=10));self.assertIsNone(r['ortg']);self.assertEqual(r['drtg'],0);self.assertIsNone(r['net_rating'])

    def test_engine_parity(self):
        import pandas as pd
        from analytics.opponent_stats import VALUES,add_event_rates
        for sample in ('event','supported_full_event_checked'):
            r={k:10 for k in VALUES};r.update(sample=sample,off_points=24,def_points=17,off_possessions=20,def_possessions=19,off_fg3_made=4,off_fg3_attempted=9,def_ft_made=0,def_ft_attempted=0)
            if sample=='event':
                for p in ('off_','def_'):
                    for k in ('possessions','possession_seconds','opponent_dreb'): r[p+k]=None
            else:
                for k in ('seconds','points_for','points_against'):r[k]=None
            frame=pd.DataFrame([r]);frame[list(VALUES)]=frame[list(VALUES)].astype(float)
            actual=add_event_rates(frame).iloc[0]; ui=tactical_display(r)
            for k in ('minutes','plus_minus','sample_minutes','ortg','drtg','net_rating','off_fg2_pct','off_fg3_pct','off_ft_pct','def_fg2_pct','def_fg3_pct','def_ft_pct'):
                if pd.isna(actual[k]):self.assertIsNone(ui[k],k)
                else:self.assertAlmostEqual(actual[k],ui[k],msg=k)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash required')
class OpponentUITests(unittest.TestCase):
    def test_registration_and_team_integration(self):
        from tempfile import TemporaryDirectory
        import json
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        from dashboard.components.catalog_browser import detail_view
        from dashboard.services.entity_catalog import EntityCatalog
        from tests.test_dashboard_entity_catalog import fixture
        with TemporaryDirectory() as root:
            catalog=EntityCatalog(root);catalog.path.parent.mkdir(parents=True);catalog.path.write_text(json.dumps(fixture()),encoding='utf-8')
            self.assertIn('Opponent & tactical analysis',str(detail_view(catalog,('teams',(1,5)))))
            self.assertTrue(any('team-opponents-content' in k for k in create_app(DashboardConfig(root)).callback_map))

    def test_render_links_and_missing(self):
        from dashboard.components.team_opponents import render
        p=SimpleNamespace(rows=[row(opponent_organisation_id=6,opponent_team_code='ESP',player_id=7,first_name='Test')]);text=str(render(1,'players',p,'abc','AVAILABLE'))
        self.assertIn('/players/1/6/7',text);self.assertIn('/teams/1/6',text)
        p=SimpleNamespace(rows=[row(tactic='declared_center',state='UNKNOWN',sample='event',seconds=60,off_fg3_made=0,off_fg3_attempted=1)])
        text=str(render(1,'tactical_event',p,'abc','AVAILABLE'));self.assertIn('UNKNOWN',text);self.assertIn('0.0%',text);self.assertIn('—',text)
        self.assertIn('No verified rows',str(render(1,'tactical_event',p,None,'UNAVAILABLE')))
