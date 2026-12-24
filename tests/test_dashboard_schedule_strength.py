import unittest
from dataclasses import replace
from importlib.util import find_spec
from dashboard.services.schedule_strength import requests, validate, display_row, load, RATINGS
from dashboard.services.queries import PageResult, QueryInputError


def page(q,rows,available='AVAILABLE'):
    return PageResult(rows,[dict(competition_id=q.competitions[0],availability=available,receipt_sha256='abc',missing_columns=[])],{available:1},q.job,q.table,'NOT_CHECKED',0,200,False,0,0)


def player():
    return dict(competition_id=1,player_id=9,ts_status='ELIGIBLE',ts_matched_observed_pct=55.,ts_expected_pct=50.,ts_above_opponent_expected_pp=5.,ts_matched_denominator=100.,ts_opponent_adjusted_pct=60.,ts_opponent_adjusted_added_points=5.,efg_status='LOW_GAMES',efg_expected_pct=0.,sos_status='ELIGIBLE',sos_opp_adjusted_net_rating=0.)


class StrengthDashboardTests(unittest.TestCase):
    def test_scope_and_names(self):
        q=requests(1,'players',2,9)
        for p in q.values():self.assertEqual(p.filters,(('player_id','=',9),))
        self.assertIn('organisation_ids',q['names'].columns)
        self.assertEqual(requests(1,'games',game=7)['strength'].filters,(('game_id','=',7),))
        self.assertEqual(requests(1,'teams',org=2)['strength'].filters,(('organisation_id','=',2),))

    def test_bad_scope(self):
        for a in [(0,'teams'),(1,'bad'),(1,'players',2),(1,'games',2,9),(1,'teams',0,0,2),(1,'players',0,9),(1,'games',2,0,5),(True,'teams')]:
            with self.assertRaises(QueryInputError):requests(*a)

    def test_ineligible_mask_and_zero(self):
        r=display_row(player(),'players');self.assertEqual(r['sos_opp_adjusted_net_rating'],0);self.assertIsNone(r['efg_expected_pct']);self.assertEqual(r['ts_above_opponent_expected_pp'],5)
        t=display_row(dict(rating_status='LOW_REFERENCE_COVERAGE_OR_GAMES',adjusted_ortg=100,sos_status='ELIGIBLE',sos_opp_adjusted_net_rating=-2),'teams')
        self.assertIsNone(t['adjusted_ortg']);self.assertEqual(t['sos_opp_adjusted_net_rating'],-2)
        g=display_row(dict(ts_status='ELIGIBLE',ts_expected_pct=0,efg_status='LOW_PRIOR_COVERAGE',efg_expected_pct=30),'games')
        self.assertEqual(g['ts_expected_pct'],0);self.assertIsNone(g['efg_expected_pct'])

    def test_player_arithmetic(self):
        q=requests(1,'players')['strength'];p=page(q,[player()]);self.assertEqual(len(validate(p,q)),1)
        for kw in [dict(ts_above_opponent_expected_pp=4),dict(ts_matched_denominator=0),dict(ts_expected_pct=None),dict(ts_matched_observed_pct=float('nan'))]:
            with self.assertRaises(QueryInputError):validate(replace(p,rows=[dict(player(),**kw)]),q)

    def test_team_arithmetic(self):
        q=requests(1,'teams')['strength'];r=dict(competition_id=1,organisation_id=2,rating_status='ELIGIBLE',adjusted_ortg=115,adjusted_drtg=105,adjusted_net_rating=10)
        self.assertEqual(len(validate(page(q,[r]),q)),1)
        with self.assertRaises(QueryInputError):validate(page(q,[dict(r,adjusted_net_rating=11)]),q)

    def test_identity(self):
        q=requests(1,'players',2,9)['strength'];p=page(q,[player()])
        for rows in [[dict(player(),competition_id=2)],[dict(player(),player_id=8)],[player(),player()]]:
            with self.assertRaises(QueryInputError):validate(replace(p,rows=rows),q)

    def test_coverage(self):
        q=requests(1,'players')['strength'];p=page(q,[player()])
        for bad in [replace(p,has_more=True),replace(p,coverage=[]),replace(p,coverage=[dict(p.coverage[0],competition_id=2)]),replace(p,coverage=[dict(p.coverage[0],missing_columns=['ts_status'])]),page(q,[player()],'PREVIOUS_ONLY')]:
            with self.assertRaises(QueryInputError):validate(bad,q)
        self.assertEqual(validate(page(q,[],'NOT_MATERIALIZED'),q),[])

    def test_same_session_pooled_metadata(self):
        class Service:
            def _run(self,work):
                self.session=object();return work(self.session),0,0,0
            def _read(self,session,q):
                assert session is self.session
                if q.job=='scouting':return page(q,[dict(competition_id=1,player_id=9,organisation_id=None,organisation_ids='[2,3]',team_count=2,first_name='Test',last_name='Player')])
                return page(q,[player()])
        rows,c=load(Service(),1,'players',2,9)
        self.assertEqual(rows[0]['organisations'],[2,3]);self.assertEqual(rows[0]['name'],'Test Player');self.assertIn('NOT_CHECKED',c['strength'])

    def test_engine_parity(self):
        from test_schedule_strength import fixture
        from analytics.schedule_strength import StrengthPolicy,build_context,game_facts,team_summary
        g,s=fixture();p=StrengthPolicy();ctx,fit=build_context(game_facts(g,s),p)
        rows=team_summary(ctx,fit,p).assign(competition_id=1).to_dict('records');q=requests(1,'teams')['strength']
        self.assertEqual(len(validate(page(q,rows),q)),4)
        for r in rows:
            d=display_row(r,'teams')
            self.assertAlmostEqual(d['adjusted_ortg']-d['adjusted_drtg'],d['adjusted_net_rating'])
            self.assertAlmostEqual(d['sos_opp_adjusted_net_rating'],ctx[ctx.organisation_id==r['organisation_id']].opp_adjusted_net_rating.mean())

    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash/AG Grid not installed')
    def test_ui(self):
        from dashboard.components.schedule_strength import panel,render
        from dashboard.layout import render_page
        from types import SimpleNamespace
        for row in (None,SimpleNamespace(kind='players',ids=(1,2,9)),SimpleNamespace(kind='games',ids=(1,7)),SimpleNamespace(kind='teams',ids=(1,2))):
            self.assertIn('strength-load',str(panel(row)))
        r=dict(display_row(player(),'players'),organisations=[2,3],name='Test Player',team_codes='A / B',position='PG')
        body=str(render([r],{'strength':'verified'},1,'players',None))
        self.assertIn('strength-1-0-0-0-players',body);self.assertIn('Test Player',body)
        self.assertIn('strength-load',str(render_page('/scouting',None)))
