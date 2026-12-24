import math
import unittest
from analytics.metrics import ratio, estimate_possessions, box_metrics, possession_metrics

class MetricsTests(unittest.TestCase):
    def test_missing_and_zero(self):
        self.assertTrue(math.isnan(ratio(0,0)))
        self.assertTrue(math.isnan(ratio(float('nan'),4)))
        self.assertEqual(ratio(0,4),0)
        self.assertTrue(math.isnan(estimate_possessions(30,float('nan'),4,5)))

    def test_shooting(self):
        r=box_metrics(dict(fg_made=30,fg_attempted=60,fg3_made=10,fg3_attempted=20,
                           fg2_made=20,fg2_attempted=40,ft_made=10,ft_attempted=12,points=80),{})
        self.assertAlmostEqual(r['efg_pct'],100*35/60)
        self.assertAlmostEqual(r['ts_pct'],100*80/(2*(60+.44*12)))
        self.assertAlmostEqual(r['points_from_2_pct']+r['points_from_3_pct']+r['points_from_ft_pct'],100)

    def test_rebounds(self):
        r=box_metrics(dict(reb_offensive=10,reb_defensive=25,reb_total=35),dict(reb_offensive=5,reb_defensive=30,reb_total=35))
        self.assertAlmostEqual(r['oreb_pct'],25)
        self.assertAlmostEqual(r['dreb_pct'],100*25/30)
        self.assertAlmostEqual(r['treb_pct'],50)

    def test_rating_and_overtime(self):
        r=possession_metrics(90,80,12,10,81,80,45)
        self.assertAlmostEqual(r['ortg'],100*90/81)
        self.assertEqual(r['drtg'],100)
        self.assertAlmostEqual(r['pace'],80.5*40/45)
        self.assertAlmostEqual(r['net_rating'],r['ortg']-r['drtg'])
        self.assertAlmostEqual(r['tov_pct'],1200/81)
