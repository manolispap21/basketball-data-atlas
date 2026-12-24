import unittest
from dataclasses import replace
from importlib.util import find_spec
from dashboard.services.scouting_discovery import METRICS, query, result_rows, organisations
from dashboard.services.queries import PageResult, QueryInputError

class DiscoveryTests(unittest.TestCase):
    def request(self, **kw):
        args=dict(editions=['1','2'],position='G',games=3,minutes=60,sort='relative_ts_percentage_points',direction='desc',criteria=[('fg3_pct','>=',35),('turnovers_per40','<=',3)],limit=50)
        args.update(kw);return query(**args)
    def fixture(self):
        q=self.request()
        rows=[dict(competition_id=cid,player_id=9,organisation_id=3,organisation_ids='[3]',team_count=1,base_status='ELIGIBLE',position_family='G',games_played=5,minutes=80,relative_ts_percentage_points=v,relative_ts_status='ELIGIBLE',fg3_pct=40,fg3_pct_status='ELIGIBLE',turnovers_per40=2,turnovers_per40_status='ELIGIBLE') for cid,v in [(1,8),(2,0)]]
        coverage=[dict(competition_id=c,availability='AVAILABLE',receipt_sha256='abc',missing_columns=[]) for c in (1,2)]
        return PageResult(rows,coverage,{'AVAILABLE':2},q.job,q.table,'NOT_CHECKED',0,50,False,1,1),q
    def test_contracts(self):
        for k,m in METRICS.items():
            q=self.request(sort=k,criteria=[])
            self.assertIn((m.status,'=','ELIGIBLE'),q.filters)
            self.assertIn(m.denominator,q.columns); self.assertIn(m.games,q.columns)
    def test_multiple_criteria(self):
        q=self.request();self.assertIn(('fg3_pct','>=',35),q.filters);self.assertIn(('turnovers_per40','<=',3),q.filters); self.assertIn(('position_family','=','G'),q.filters)
        self.assertEqual(q.order_by,(('relative_ts_percentage_points','desc'),('competition_id','asc'),('player_id','asc')))
    def test_negative_threshold(self):
        q=self.request(criteria=[('relative_ts_percentage_points','>=',-5)])
        self.assertIn(('relative_ts_percentage_points','>=',-5),q.filters)
    def test_limits(self):
        for kw in [dict(editions=[]),dict(editions=list(range(1,18))),dict(editions=[1,'1']),dict(criteria=[('fg3_pct','>=',None)]),dict(criteria=[('fg3_pct','>=',float('nan'))]),dict(criteria=[('fg3_pct','OR',5)]),dict(sort='unknown'),dict(position='unknown'),dict(games=2.5),dict(limit=201)]:
            with self.subTest(kw=kw),self.assertRaises(QueryInputError):self.request(**kw)
    def test_four_metrics_bounded(self):
        q=self.request(sort='points_per40',criteria=[('fg3_pct','>=',30),('assists_per40','>=',4),('ts_pct','>=',55)])
        self.assertLessEqual(len(q.columns),64);self.assertLessEqual(len(q.filters),24)
    def test_zero_and_same_player_different_edition(self):
        p,q=self.fixture();self.assertEqual(len(result_rows(p,q)),2)
    def test_invalid_result(self):
        p,q=self.fixture()
        for change in (dict(fg3_pct=20),dict(relative_ts_status='LOW_GAMES'),dict(player_id=None),dict(relative_ts_percentage_points=None),dict(position_family='F')):
            with self.assertRaises(QueryInputError):result_rows(replace(p,rows=[dict(p.rows[0],**change)]),q)
        with self.assertRaises(QueryInputError):result_rows(replace(p,rows=[p.rows[0]]*2),q)
        with self.assertRaises(QueryInputError):result_rows(replace(p,rows=list(reversed(p.rows))),q)
    def test_coverage_partial(self):
        p,q=self.fixture();c=[p.coverage[0],dict(p.coverage[1],availability='PREVIOUS_ONLY')]
        self.assertEqual(len(result_rows(replace(p,rows=p.rows[:1],coverage=c),q)),1)
        with self.assertRaises(QueryInputError):result_rows(replace(p,coverage=c),q)
    def test_coverage_schema(self):
        p,q=self.fixture()
        for c in [p.coverage[:1],[dict(p.coverage[0],missing_columns=['fg3_pct']),p.coverage[1]],[p.coverage[0]]*2]:
            with self.assertRaises(QueryInputError):result_rows(replace(p,coverage=c),q)
    def test_pooled_identity(self):
        p,q=self.fixture();r=dict(p.rows[0],organisation_id=None,organisation_ids='[3,4]',team_count=2)
        self.assertEqual(organisations(r),[3,4]);self.assertEqual(len(result_rows(replace(p,rows=[r]),q)),1)
        with self.assertRaises(QueryInputError):organisations(dict(r,organisation_id=3))
    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash/AG Grid not installed')
    def test_ui(self):
        from dashboard.components.scouting_discovery import panel,render
        p,q=self.fixture();self.assertIn('discover-editions',str(panel()));self.assertIn('scouting-discovery',str(render(p,q)))
