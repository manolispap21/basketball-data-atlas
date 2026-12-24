import importlib.util
import math
from types import SimpleNamespace
import unittest
from dashboard.services.team_trends import METHODS, RAW, trend_query, load_trends, aggregate, splits, rolling
from dashboard.services.queries import QueryInputError


def row(gid,win,points,opp,poss,defposs,**kw):
    r={k:0 for k in RAW};r.update({'opp_'+k:0 for k in RAW})
    r.update(organisation_id=5,game_id=gid,game_date_time=f'2025-01-0{gid}',opp_team_name='Opponent',win=int(win),loss=int(not win),points=points,opp_points=opp,point_diff=points-opp,game_minutes=40,estimated_possessions=poss,estimated_opp_possessions=defposs,fg_attempted=50,fg_made=20,fg3_attempted=10,fg3_made=3,ft_attempted=20,ft_made=10,reb_offensive=8,reb_defensive=20,opp_fg_attempted=50,opp_fg_made=18,opp_fg3_made=2,opp_fg3_attempted=10,opp_ft_attempted=20,opp_ft_made=10,opp_reb_defensive=22,opp_reb_offensive=7)
    r.update(kw);return r


class TrendTests(unittest.TestCase):
    def test_query_contract(self):
        for method in METHODS:
            q=trend_query(208853,5,method)
            self.assertEqual(q.competitions,(208853,));self.assertEqual(q.filters,(('organisation_id','=',5),));self.assertEqual(q.table,'team_game_stats');self.assertEqual(q.order_by,(('game_date_time','asc'),('game_id','asc')));self.assertLessEqual(len(q.columns),64)
            self.assertEqual(q.job,'teams_box' if method==METHODS[0] else 'teams')
        for args in [(0,5,METHODS[0]),(1,True,METHODS[0]),(1,5,'wrong')]:
            with self.assertRaises(QueryInputError):trend_query(*args)

    def test_weighted_not_mean(self):
        rows=[row(1,True,100,80,100,100,fg3_attempted=10,fg3_made=5),row(2,True,90,60,60,80,fg3_attempted=30,fg3_made=3)]
        r=aggregate(rows,METHODS[0]);self.assertAlmostEqual(r['ortg'],118.75);self.assertAlmostEqual(r['drtg'],140/180*100);self.assertAlmostEqual(r['fg3_pct'],20);self.assertAlmostEqual(r['pace'],85);self.assertEqual(r['rating_games'],2)

    def test_splits_and_no_losses(self):
        a=row(1,True,90,80,75,76);b=row(2,False,70,80,75,76)
        s=splits([a,b],METHODS[0]);self.assertEqual(s['All']['box_games'],2);self.assertEqual(s['Wins']['points_per_game'],90);self.assertEqual(s['Losses']['points_per_game'],70)
        s=splits([a],METHODS[0]);self.assertEqual(s['Losses']['box_games'],0);self.assertIsNone(s['Losses']['ortg']);self.assertIsNone(s['Losses']['fg3_pct'])

    def test_no_fallback_and_pace(self):
        a=row(1,True,90,80,75,76,reconstructed_strict_possessions=70,reconstructed_strict_opp_possessions=72,game_minutes=None)
        b=row(2,False,70,80,75,76,reconstructed_strict_possessions=70,reconstructed_strict_opp_possessions=None)
        r=aggregate([a,b], 'team_strict');self.assertEqual(r['rating_games'],1);self.assertEqual(r['pace_games'],0);self.assertIsNone(r['pace']);self.assertAlmostEqual(r['ortg'],90/70*100);self.assertEqual(r['estimated_games'],2)
        self.assertIsNone(aggregate([b],'team_strict')['ortg'])

    def test_missing_and_zero(self):
        a=row(1,True,90,80,75,76,fg3_made=0);b=row(2,False,70,80,75,76,fg3_attempted=None)
        self.assertEqual(aggregate([a],METHODS[0])['fg3_pct'],0);r=aggregate([a,b],METHODS[0]);self.assertIsNone(r['fg3_pct']);self.assertIsNone(r['fg3_attempts']);self.assertEqual(r['fg3_attempted_known_games'],1)

    def test_rolling(self):
        rows=[row(i,True,90,80,75,75) for i in range(1,5)];v=rolling(rows,METHODS[0]);self.assertEqual(v[:2],[None,None]);self.assertEqual(v[2]['rating_games'],3);self.assertAlmostEqual(v[3]['net_rating'],100/7.5)

    def test_publication_bounds_and_identity(self):
        def load(rows,more=False,availability='AVAILABLE'):
            p=SimpleNamespace(rows=rows,has_more=more,coverage=[dict(availability=availability,receipt_sha256='abc')],summary={availability:1},source_freshness='NOT_CHECKED')
            return load_trends(SimpleNamespace(page=lambda q:p),1,5,METHODS[0])
        a=row(1,True,90,80,75,76);self.assertEqual(load([a])['receipt'],'abc');self.assertEqual(load([a],True)['rows'],[]);self.assertEqual(load([a],availability='PREVIOUS_ONLY')['rows'],[])
        with self.assertRaises(QueryInputError):load([a,a])
        with self.assertRaises(QueryInputError):load([{**a,'organisation_id':6}])

    def test_engine_parity(self):
        # Independent check against the actual engine aggregation for selected metrics.
        import pandas as pd
        from analytics.team_stats import aggregate_teams,SOURCES
        from analytics.loaders import STATS
        rows=[row(1,True,90,80,75,76),row(2,False,70,80,80,81,game_minutes=45)]
        for r in rows:
            r.update(competition_id=1,team_id=5,team_code='GRE',team_name='Greece')
            for k in STATS:
                r.setdefault(k,0);r.setdefault('opp_'+k,0)
            for src in SOURCES[1:]:
                r[src+'_possessions']=math.nan;r[src+'_opp_possessions']=math.nan
        actual=aggregate_teams(pd.DataFrame(rows)).iloc[0]; s=aggregate(rows,METHODS[0]);
        for k in ('ortg','drtg','net_rating','pace'):
            self.assertAlmostEqual(s[k],actual['estimated_'+k])
        for k in ('fg3_pct','opp_efg_pct','estimated_tov_pct','points_per_game','oreb_pct'):
            self.assertAlmostEqual(s[k],actual[k])

    @unittest.skipUnless(importlib.util.find_spec('plotly'),'Plotly required')
    def test_charts(self):
        from dashboard.charts.team_trends import trend_chart
        rows=[row(i,True,90,80,75,76,estimated_ortg=120,estimated_drtg=None) for i in range(1,4)]
        fig=trend_chart(rows,METHODS[0],'ratings','dark');self.assertEqual(len(fig.data),4);self.assertEqual(list(fig.data[1].y),[None]*3);self.assertFalse(fig.data[0].connectgaps);self.assertEqual(list(fig.data[3].customdata),[None,None,3]);self.assertTrue(trend_chart([],METHODS[0],'points','light').layout.annotations)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash required')
class TrendUITests(unittest.TestCase):
    def test_registration_and_render(self):
        from dashboard.app import create_app
        from dashboard.components.team_trends import panel,render
        app=create_app(); self.assertTrue(any('team-trends-content' in k for k in app.callback_map));self.assertIn('Advanced team statistics',str(panel(SimpleNamespace(ids=(1,5)))))
        text=str(render(1,[row(1,True,90,80,75,76,opp_organisation_id=6)],METHODS[0],'dark'));self.assertIn('Wins vs losses',text);self.assertIn('/games/1/1',text)
