import unittest
from dataclasses import replace
from dashboard.services.leaderboards import METRICS, options, query, ranked_rows, metric_for
from dashboard.services.queries import PageResult, QueryInputError

KEY='players:players_box:fg3_pct'
class LeaderboardTests(unittest.TestCase):
    def test_all_contracts(self):
        self.assertGreater(len(METRICS),100)
        for k,m in METRICS.items():
            q=query(m.kind,k,208853,3,m.minimum,50)
            self.assertIn(m.field,q.columns)
            self.assertIn((m.games,'>=',3),q.filters)
            self.assertEqual(q.page_size,50)
    def test_matched_shooting(self):
        q=query('players',KEY,'208853',3,20,25)
        self.assertIn(('fg3_pct_denominator','>=',20),q.filters)
        self.assertIn(('fg3_pct','not_null',None),q.filters)
        self.assertEqual(q.order_by,(('fg3_pct','desc'),('organisation_id','asc'),('player_id','asc')))
    def test_both_possession_sides(self):
        k='teams:teams:reconstructed_strict_net_rating'
        q=query('teams',k,1,2,100,50)
        for field in ('possessions','opp_possessions'):
            self.assertIn(('reconstructed_strict_'+field,'>=',100),q.filters)
    def test_defense_ascending(self):
        q=query('teams','teams:teams:reconstructed_strict_drtg',1,3,20,100)
        self.assertEqual(q.order_by[0],('reconstructed_strict_drtg','asc'))
    def test_invalid_inputs(self):
        for args in [('teams',KEY,1,3,20,50),('players',KEY,0,3,20,50),('players',KEY,1,3.5,20,50),('players',KEY,1,3,float('nan'),50),('players',KEY,1,3,20,201)]:
            with self.assertRaises(QueryInputError):query(*args)
    def test_options_scoped(self):
        self.assertTrue(all(METRICS[o['value']].kind=='teams' for o in options('teams')))
        self.assertFalse(options('other'))
    def fixture(self):
        q=query('players',KEY,1,0,0,25);m=metric_for('players',KEY)
        rows=[dict(competition_id=1,organisation_id=2,player_id=i,fg3_pct=v) for i,v in enumerate([50,50,0],1)]
        p=PageResult(rows,[dict(availability='AVAILABLE',receipt_sha256='a')],{'AVAILABLE':1},q.job,q.table,'NOT_CHECKED',0,25,False,1,1)
        return p,q,m
    def test_ties_and_zero(self):
        p,q,m=self.fixture();self.assertEqual([r for r,_ in ranked_rows(p,q,m)],[1,1,3])
    def test_no_receipt(self):
        p,q,m=self.fixture();self.assertEqual(ranked_rows(replace(p,coverage=[]),q,m),[])
    def test_duplicate_and_invalid_values(self):
        p,q,m=self.fixture()
        for rows in ([p.rows[0],p.rows[0]],[dict(p.rows[0],competition_id=2)],[dict(p.rows[0],fg3_pct=None)],list(reversed(p.rows))):
            with self.assertRaises(QueryInputError):ranked_rows(replace(p,rows=rows),q,m)
    def test_distinct_organisation_entries(self):
        p,q,m=self.fixture();r=p.rows[0]
        self.assertEqual(len(ranked_rows(replace(p,rows=[r,dict(r,organisation_id=3)]),q,m)),2)

    def test_missing_catalog_choices(self):
        from tempfile import TemporaryDirectory
        from dashboard.services.entity_catalog import EntityCatalog
        with TemporaryDirectory() as root:
            status,choices=EntityCatalog(root).edition_choices()
            self.assertIsNone(status.created_utc)
            self.assertEqual(choices,())

    @unittest.skipUnless(__import__('importlib.util',fromlist=['find_spec']).find_spec('dash') and __import__('importlib.util',fromlist=['find_spec']).find_spec('dash_ag_grid'), 'Dash/AG Grid not installed')
    def test_ui_render(self):
        from dashboard.components.leaderboards import panel,render
        p,q,m=self.fixture()
        self.assertIn('leaders-comp',str(panel()))
        body=str(render(p,q,m))
        self.assertIn('leaders-ranked',body)
        self.assertIn('All qualifying entries displayed',body)
        self.assertIn('Leaderboard unavailable',str(render(replace(p,coverage=[]),q,m)))
