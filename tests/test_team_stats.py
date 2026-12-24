import unittest
import math
import pandas as pd
from analytics.team_stats import game_rows, aggregate_teams
from analytics.quality import validate_box, assess_possessions
from test_analytics_quality import fixture

class TeamTests(unittest.TestCase):
    def test_source_specific_totals(self):
        s,b,p,snap=fixture();teams=validate_box(b,s)
        good=assess_possessions(snap,1,teams,p,4,s)
        missing=assess_possessions(None,2,teams,p,4,s)
        rows=game_rows(1,1,teams,4,good,s)+game_rows(1,2,teams,4,missing,s)
        d=aggregate_teams(pd.DataFrame(rows)).set_index('organisation_id')
        a=d.loc[10];other=d.loc[20]
        self.assertEqual(a.games_played,2);self.assertEqual(a.reconstructed_strict_games,1)
        self.assertEqual(a.reconstructed_strict_points,8)
        self.assertEqual(a.reconstructed_strict_ortg,200)
        self.assertEqual(a.reconstructed_strict_ortg,other.reconstructed_strict_drtg)
        self.assertEqual(a.reconstructed_strict_coverage_pct,50)
        self.assertEqual(a.estimated_games,2)

    def test_weighted_shooting_and_missing(self):
        s,b,p,snap=fixture();teams=validate_box(b,s);q=assess_possessions(None,1,teams,p,4,s)
        r=game_rows(1,1,teams,4,q,s);r2=game_rows(1,2,teams,4,q,s)
        r2[0]['fg_attempted']=12;r2[0]['fg_made']=2;r2[0]['assists']=3
        d=aggregate_teams(pd.DataFrame(r+r2)).set_index('organisation_id').loc[10]
        self.assertAlmostEqual(d.fg_pct,100*6/16)
        self.assertTrue(math.isnan(d.assists));self.assertEqual(d.assists_games,1)
        self.assertTrue(math.isnan(d.reconstructed_strict_ortg))
