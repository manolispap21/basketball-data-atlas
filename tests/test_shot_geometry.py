import unittest
import math
from analytics.shot_geometry import (FRAME,SCALE,HOOP_Y,JOIN,transform,line_margin,zone,assess_frame,annotate_shot)


def shot(x,y,v,system='OVR',located=True):
    return dict(shot_x=x,shot_y=y,shot_value=v,statistic_system=system,location_available=located)


def at(x,y,v):
    return shot(x/SCALE+140,y/SCALE,v)


def schedule(**kw):
    d=dict(statistic_system='OVR',game_date_time='2025-08-27T14:45:00',competition_discipline='Basketball')
    d.update(kw);return d


class GeometryTests(unittest.TestCase):
    def test_scale_and_axes(self):
        self.assertEqual(transform(0,0),(-7.5,0))
        self.assertEqual(transform(280,0),(7.5,0))
        self.assertAlmostEqual(transform(140,HOOP_Y/SCALE)[1],HOOP_Y)
    def test_corner_and_arc_geometry(self):
        self.assertAlmostEqual(line_margin(6.6,HOOP_Y+JOIN),0)
        self.assertAlmostEqual(line_margin(0,HOOP_Y+6.75),0)
        self.assertLess(line_margin(6.55,0),0)
        self.assertGreater(line_margin(6.7,0),0)
        self.assertEqual(zone(7,HOOP_Y,3),'CORNER_3')
        self.assertEqual(zone(0,9,3),'ABOVE_BREAK_3')
    def test_two_point_zones(self):
        self.assertEqual(zone(0,HOOP_Y,2),'RIM_1_5M')
        self.assertEqual(zone(2,4,2),'PAINT_NON_RIM')
        self.assertEqual(zone(3,4,2),'MID_RANGE')
    def test_invalid_and_missing(self):
        for r in [shot(0,0,2),shot(float('nan'),2,2),shot(140,29,2,located=False)]:
            a=annotate_shot(r,True);self.assertEqual(a['geometry_status'],'MISSING_LOCATION');self.assertIsNone(a['shot_distance_m_est'])
    def test_outside_half(self):
        a=annotate_shot(shot(140,280,3),True);self.assertEqual(a['geometry_status'],'OUTSIDE_CALIBRATED_HALF');self.assertIsNone(a['shot_distance_m_est'])
    def test_conflict_never_recodes_shot(self):
        r=at(0,HOOP_Y,3);a=annotate_shot(r,True)
        self.assertEqual(a['geometry_status'],'SHOT_VALUE_CONFLICT');self.assertEqual(r['shot_value'],3);self.assertEqual(a['geometry_zone'],'UNKNOWN')
    def test_boundary_and_sensitivity(self):
        a=annotate_shot(at(0,HOOP_Y+6.7,3),True)
        self.assertEqual(a['geometry_status'],'NEAR_THREE_LINE');self.assertAlmostEqual(a['shot_distance_m_est'],6.7)
        # nominal rim classification changes under alternate frame
        a=annotate_shot(at(0,HOOP_Y+1.4,2),True)
        self.assertEqual(a['geometry_zone_nominal'],'RIM_1_5M');self.assertTrue(a['zone_sensitive']);self.assertEqual(a['geometry_zone'],'UNKNOWN')
    def test_gate_valid_and_sparse(self):
        r=[at(0,3,2)]*20+[at(0,10,3)]*20
        self.assertTrue(assess_frame(r,schedule())['frame_eligible'])
        self.assertFalse(assess_frame(r[:20],schedule())['frame_eligible'])
    def test_gate_old_unknown_and_mixed(self):
        r=[at(0,3,2)]*20+[at(0,10,3)]*20
        for s in [schedule(game_date_time='2007-09-10'),schedule(statistic_system='FLS'),schedule(competition_discipline='3x3'),schedule(game_date_time=None)]:
            self.assertFalse(assess_frame(r,s)['frame_eligible'])
        self.assertEqual(annotate_shot(r[0],False)['geometry_status'],'UNVALIDATED_FRAME')
    def test_gate_bad_frame(self):
        r=[at(0,3,3)]*20+[at(0,10,2)]*20
        self.assertEqual(assess_frame(r,schedule())['frame_reason'],'FRAME_GEOMETRY_MISMATCH')
    def test_mean_distance_uses_only_located_sample(self):
        from test_shot_stats import shot as fixture
        from analytics.shot_stats import profile_rows,profiles
        rows=[fixture(shot_distance_m_est=2),fixture(game_id=2,shot_distance_m_est=8),fixture(game_id=2,shot_distance_m_est=None)]
        t=profiles(profile_rows(rows,{}))['shot_profile_competition_stats'];r=t[(t.kind=='TEAM')&(t.direction=='OFF')&(t.dimension=='VALUE')].iloc[0]
        self.assertEqual(r.fga,3);self.assertEqual(r.spatial_fga,2);self.assertEqual(r.mean_shot_distance_m_est,5)
    def test_aggregate_conservation(self):
        from test_shot_stats import shot as fixture
        from analytics.shot_stats import profile_rows,profiles
        a=fixture(geometry_zone='RIM_1_5M',distance_band='0_1_5M');b=fixture(geometry_zone='UNKNOWN',distance_band='UNKNOWN')
        t=profiles(profile_rows([a,b],{}))['shot_profile_game_stats'];t=t[(t.kind=='TEAM')&(t.direction=='OFF')]
        self.assertTrue(t.groupby('dimension').fga.sum().eq(2).all())
        self.assertEqual(t[t.dimension=='GEOMETRIC_ZONE'].fga.sum(),2)

if __name__=='__main__':unittest.main()
