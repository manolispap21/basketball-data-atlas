import importlib.util
import unittest
from types import SimpleNamespace
from dashboard.player_display import PLAYER_VIEWS, SHOOTING
from dashboard.services.player_trends import queries, load, pool, splits, rolling
from dashboard.services.queries import QueryInputError


def row(i,n,d,**kw):
    r=dict(competition_id=1,organisation_id=2,player_id=3,game_id=i,participation='PLAYED',win=1,loss=0,game_date_time=f'2025-01-{i:02d}',seconds_played=1200,fg3_pct=100*n/d if d else None,fg3_pct_numerator=n,fg3_pct_denominator=d)
    r.update(kw);return r


def service(rows, summary=None, *, more=False, second='abc', available='AVAILABLE'):
    def p(rs,receipt,has_more=False):
        return SimpleNamespace(rows=rs,coverage=[dict(availability=available,receipt_sha256=receipt)],summary={available:1},source_freshness='NOT_CHECKED',has_more=has_more)
    return SimpleNamespace(batch=lambda qs:SimpleNamespace(pages=(p([summary] if summary else [],'abc'),p(rows,second,more))))


class PlayerTrendTests(unittest.TestCase):
    def test_contract(self):
        for view,(_,job,rates,_) in PLAYER_VIEWS.items():
            s,g=queries(1,2,3,view)
            self.assertEqual(s.job,job);self.assertEqual(g.job,job);self.assertEqual(g.filters,(('organisation_id','=',2),('player_id','=',3)))
            self.assertEqual(g.order_by,(('game_date_time','asc'),('game_id','asc')))
            for r in rates:
                self.assertIn(r.field+'_games',s.columns);self.assertIn(r.field+'_numerator',g.columns);self.assertIn(r.field+'_denominator',g.columns)
            self.assertLessEqual(len(g.columns),64)
        for args in [(0,2,3,'player_role'),(1,True,3,'player_role'),(1,2,3,'bad')]:
            with self.assertRaises(QueryInputError):queries(*args)

    def test_pool_weighted(self):
        a=[row(1,5,10),row(2,3,30)]
        self.assertEqual(pool(a,'fg3_pct'),dict(value=20.,games=2,exposure=40))

    def test_pool_missing_zero_dnp(self):
        a=[row(1,0,0),row(2,0,4),row(3,3,5,participation='DNP'),row(4,2,4,fg3_pct_numerator=None)]
        self.assertEqual(pool(a,'fg3_pct'),dict(value=0.,games=2,exposure=4))
        self.assertEqual(pool(a[:1],'fg3_pct'),dict(value=None,games=1,exposure=0))
        self.assertEqual(pool([], 'fg3_pct'),dict(value=None,games=0,exposure=None))

    def test_splits(self):
        a=[row(1,2,4),row(2,1,6,win=0,loss=1),row(3,2,5,win=None,loss=None)]
        s=splits(a,'fg3_pct'); self.assertEqual(s['All']['games'],3);self.assertEqual(s['Wins']['value'],50);self.assertAlmostEqual(s['Losses']['value'],100/6)
        self.assertIsNone(splits(a[:1],'fg3_pct')['Losses']['value'])

    def test_rolling(self):
        a=[row(1,2,4),row(2,0,1,participation='DNP'),row(3,3,6),row(4,1,10)]
        r=rolling(a,'fg3_pct');self.assertEqual(r[:2],[None,None]);self.assertEqual(r[2],dict(value=30.,games=3,exposure=20))
        with self.assertRaises(QueryInputError):rolling(a,'fg3_pct',1)

    def test_per40_and_per100_scale_no_fallback(self):
        a=row(1,2,4,points_per40_numerator=10,points_per40_denominator=.5,estimated_points_per100_estimated_numerator=10,estimated_points_per100_estimated_denominator=40)
        self.assertEqual(pool([a],'points_per40')['value'],20)
        self.assertEqual(pool([a],'estimated_points_per100_estimated')['value'],25)
        self.assertIsNone(pool([a],'reconstructed_strict_points_per100_estimated')['value'])

    def test_load(self):
        a=row(1,2,4);d=load(service([a],a),1,2,3,'player_shooting');self.assertEqual(d['receipt'],'abc');self.assertEqual(d['rows'],[a]);self.assertEqual(d['summary'],a)
        d=load(service([a],available='PREVIOUS_ONLY'),1,2,3,'player_shooting');self.assertEqual(d['rows'],[]);self.assertIsNone(d['receipt'])

    def test_reject_inconsistent(self):
        a=row(1,2,4)
        for svc in [service([a],more=True),service([a],second='other'),service([a,a]),service([{**a,'player_id':4}])]:
            with self.assertRaises(QueryInputError):load(svc,1,2,3,'player_shooting')

    def test_engine_parity(self):
        import pandas as pd
        from analytics.player_stats import aggregate_players,META
        from analytics.player_metrics import TOTALS
        a=[row(1,5,10),row(2,3,30),row(3,0,0),row(4,2,4,participation='DNP')]
        for r in a:
            r.update(is_starter=False,participation_flag_conflict=False,minutes=20)
            for k in (*META,*TOTALS):r.setdefault(k,None)
        actual=aggregate_players(pd.DataFrame(a)).iloc[0];p=pool(a,'fg3_pct')
        self.assertAlmostEqual(actual['fg3_pct'],p['value']);self.assertEqual(actual['fg3_pct_games'],p['games']);self.assertEqual(actual['fg3_pct_denominator'],p['exposure'])

    @unittest.skipUnless(importlib.util.find_spec('plotly'),'Plotly required')
    def test_chart(self):
        from dashboard.charts.player_trends import trend_chart
        a=[row(1,2,4),row(2,0,0),row(3,3,6),row(4,2,4,participation='DNP')]
        f=trend_chart(a,SHOOTING[2],3,'dark');self.assertEqual(list(f.data[0].y),[50,None,50]);self.assertEqual(list(f.data[1].y),[None,None,50]);self.assertFalse(f.data[0].connectgaps)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash required')
class PlayerTrendUI(unittest.TestCase):
    def test_registration_and_render(self):
        from dashboard.app import create_app
        from dashboard.components.player_trends import panel,render
        app=create_app(); self.assertTrue(any('player-trends-content' in k for k in app.callback_map)); self.assertIn('Advanced player statistics',str(panel(SimpleNamespace(ids=(1,2,3)))))
        a=row(1,2,4,opp_organisation_id=5); text=str(render(1,'player_shooting',{'summary':a,'rows':[a]}));self.assertIn('Wins vs losses',text);self.assertIn('profile-grid-table',text);self.assertIn('/games/1/1',text)
