import unittest
from dataclasses import replace
from types import SimpleNamespace
from dashboard.services.clutch import requests, views, validate_stats, assemble, load, ids, COVERAGE_COUNTS
from dashboard.services.queries import QueryInputError, PageResult
from dashboard.charts.clutch import comparison
from analytics.rotation_stats import is_clutch, clutch_seconds, rates, shooting_rates
import pandas as pd


def perf(**changes):
    return dict(dict(competition_id=1,organisation_id=2,team_code='A',kind='team',group='',games=2,seconds=120,minutes=2,points_for=8,points_against=5,plus_minus=3,off_possessions=5,def_possessions=4,off_possession_points=7,def_possession_points=5,ortg=140,drtg=125,net_rating=15),**changes)


def shot(**changes):
    return dict(dict(competition_id=1,organisation_id=2,team_code='A',player_id=3,games=2,fg2_made=1,fg2_attempted=2,fg3_made=1,fg3_attempted=1,ft_made=1,ft_attempted=2,points=6,fg_made=2,fg_attempted=3,fg_pct=100*2/3,fg2_pct=50,fg3_pct=100,ft_pct=50,efg_pct=100*2.5/3,ts_pct=100*6/(2*(3+.44*2))),**changes)


def game_row(**changes):return perf(game_id=9,opponent_organisation_id=4,win=1,games=1,**changes)


def quality(**changes):return dict(dict(competition_id=1,game_id=9,organisation_id=2,team_side='A',clutch_eligible=True,clutch_reason='EVENT_SCORE_CHAIN_MATCHED',stint_eligible=True,possession_eligible=True),**changes)


def page(q,rows,token='abc',availability='AVAILABLE',missing=()):
    return PageResult(rows,[dict(competition_id=1,receipt_sha256=token,availability=availability,missing_columns=list(missing))],{},q.job,q.table,'NOT_CHECKED',0,200,False,0,0)


class ClutchTests(unittest.TestCase):
    def test_scopes(self):
        self.assertIn(('kind','=','team'),requests(1)[0][1].filters)
        self.assertIn(('group','=','3'),requests(1,2,3,view='players')[0][1].filters)
        self.assertIn(('player_id','=',3),requests(1,2,3,view='shooting_log')[0][1].filters)
        self.assertEqual(requests(1,game=9,view='periods')[0][1].table,'clutch_period_stats')
        self.assertIn('lineups',views(2));self.assertNotIn('lineups',views())
        for args in [(0,), (1,0,3),(1,2,0,9),(1,0,0,0,'lineups'),(1,2,3,0,'team'),(1,2,0,0,'periods')]:
            with self.assertRaises(QueryInputError):requests(*args)
    def test_threshold_engine(self):
        for p,t in [(4,2100),(5,2400),(6,2700)]:
            self.assertTrue(is_clutch(p,t,50,45));self.assertFalse(is_clutch(p,t-1,50,45));self.assertFalse(is_clutch(p,t,51,45))
        self.assertFalse(is_clutch(3,1800,40,40));self.assertEqual(clutch_seconds(4,2080,2110,50,45),10)
    def test_event_possession_samples_distinct(self):
        r=perf();validate_stats([r]);self.assertNotEqual(r['points_for'],r['off_possession_points'])
        r.update(off_possessions=0,off_possession_points=0,ortg=None,net_rating=None);validate_stats([r])
        r['net_rating']=0
        with self.assertRaises(QueryInputError):validate_stats([r])
    def test_parity_engine(self):
        r=perf();counts={k:v for k,v in r.items() if k not in ('minutes','plus_minus','ortg','drtg','net_rating')}
        validate_stats(rates(pd.DataFrame([counts])).to_dict('records'))
        s=shot();counts={k:v for k,v in s.items() if k not in ('fg_made','fg_attempted','fg_pct','fg2_pct','fg3_pct','ft_pct','efg_pct','ts_pct')}
        validate_stats(shooting_rates(pd.DataFrame([counts])).to_dict('records'),True)
    def test_ids(self):
        self.assertEqual(ids(perf(kind='lineup',group='[1,2,3,4,5]')),(1,2,3,4,5));self.assertEqual(ids(perf(kind='player',group='9')),(9,))
        for kind,g in [('team','1'),('player','03'),('player','0'),('lineup','[1,2,3,4,4]'),('lineup','[5,4,3,2,1]')]:
            with self.assertRaises(QueryInputError):ids(perf(kind=kind,group=g))
    def test_invalid_rates_and_shots(self):
        for r in [perf(minutes=3),perf(off_possessions=-1),perf(net_rating=14),perf(plus_minus=4)]:
            with self.assertRaises(QueryInputError):validate_stats([r])
        for r in [shot(points=7),shot(fg2_made=3),shot(efg_pct=90),shot(ts_pct=90)]:
            with self.assertRaises(QueryInputError):validate_stats([r],True)
    def test_period_limit(self):
        r=game_row(period_number=5);validate_stats([r])
        for r in [game_row(period_number=3),game_row(period_number=4,seconds=301)]:
            with self.assertRaises(QueryInputError):validate_stats([r])
    def test_optional_coverage(self):
        qs=requests(1,2);a,b=[q for _,q in qs];p=page(a,[perf()]);c=dict(competition_id=1,organisation_id=2,kind='team',group='',event_sample_games=2,possession_eligible_games=1,possession_sample_games=1)
        s=assemble(qs,[p,page(b,[c])],'team');self.assertEqual(s['stats']['rows'][0]['possession_sample_games'],1)
        old=assemble(qs,[page(a,[perf()]),page(b,[],availability='MISSING_COLUMNS',missing=COVERAGE_COUNTS)],'team');self.assertNotIn('possession_sample_games',old['stats']['rows'][0])
        with self.assertRaises(QueryInputError):assemble(qs,[p,page(b,[dict(c,possession_sample_games=2)])],'team')
    def test_old_schema_actual_access_error(self):
        from analytics.materialization.access import AccessError
        class Service:
            error='Unknown column: event_sample_games'
            def _run(self,op):return op(None),0,0,0
            def _read(self,s,q):
                if 'event_sample_games' in q.columns:raise AccessError(self.error)
                return page(q,[perf()])
        service=Service();out=load(service,1,2)
        self.assertEqual(len(out['stats']['rows']),1)
        self.assertIsNone(out['coverage_counts']['receipt'])
        self.assertIn('absent',out['coverage_counts']['message'])
        service.error='Invalid publication checksum'
        with self.assertRaises(AccessError):load(service,1,2)
    def test_receipt_identity_and_overflow(self):
        qs=requests(1,2);a,b=[q for _,q in qs];p=page(a,[perf()]);c=dict(competition_id=1,organisation_id=2,kind='team',group='',event_sample_games=2,possession_eligible_games=2,possession_sample_games=2)
        for bad in [page(b,[c],'other'),page(b,[dict(c,organisation_id=3)]),page(b,[c,c]),replace(page(b,[c]),has_more=True),page(b,[])]:
            with self.assertRaises(QueryInputError):assemble(qs,[p,bad],'team')
    def test_game_quality_and_ineligible(self):
        qs=requests(1,game=9);a,b=[q for _,q in qs];p=page(a,[game_row()]);q=quality()
        self.assertEqual(len(assemble(qs,[p,page(b,[q],availability='DIAGNOSTIC')],'team')['quality']['rows']),1)
        for bad in [dict(q,clutch_eligible=False),dict(q,possession_eligible=False),dict(q,team_side='C')]:
            with self.assertRaises(QueryInputError):assemble(qs,[p,page(b,[bad],availability='DIAGNOSTIC')],'team')
    def test_game_quality_only(self):
        qs=requests(1,game=9,view='coverage');q=qs[0][1]
        self.assertTrue(q.diagnostics)
        r=quality(clutch_eligible=False,organisation_id=None)
        self.assertEqual(assemble(qs,[page(q,[r],availability='DIAGNOSTIC')],'coverage')['quality']['rows'],[r])
        class Service:
            def _run(self,op):return op(None),0,0,0
            def _read(self,s,request):return page(request,[r],availability='DIAGNOSTIC')
        self.assertEqual(load(Service(),1,game=9,view='coverage')['quality']['rows'],[r])
    def test_missing_is_not_zero(self):
        qs=requests(1,2,3,view='shooting');q=qs[0][1]
        self.assertEqual(assemble(qs,[page(q,[],None,'NOT_MATERIALIZED')],'shooting')['stats']['rows'],[])
        r=shot(fg2_made=0,fg2_attempted=0,fg3_made=0,fg3_attempted=0,ft_made=0,ft_attempted=0,points=0,fg_made=0,fg_attempted=0,fg_pct=None,fg2_pct=None,fg3_pct=None,ft_pct=None,efg_pct=None,ts_pct=None);validate_stats([r],True)
    def test_chart(self):
        r=game_row(period_number=5,display_name='A');f=comparison([r],'periods','light')
        self.assertEqual(list(f.data[0].x),[3]);self.assertIn('OT1',f.data[0].y[0]);self.assertEqual(f.data[0].customdata[0][3],5)
    def test_ui(self):
        try:import dash, dash_ag_grid
        except ImportError:self.skipTest('Dash/AG Grid not installed')
        from dashboard.components.clutch import panel,render_stats,render_quality
        for kind,identity in [('competitions',(1,)),('teams',(1,2)),('players',(1,2,3)),('games',(1,9))]:
            self.assertEqual(panel(SimpleNamespace(kind=kind,ids=identity)).children[0].children,'Clutch analytics')
        self.assertIsNotNone(render_stats([perf(display_name='A')],1,'clutch-test','team'))
        self.assertIsNotNone(render_stats([shot(display_name='P',display_player=3)],1,'clutch-shot','shooting'))
        self.assertIsNotNone(render_quality([quality()],1))
