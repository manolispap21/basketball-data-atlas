import argparse
import unittest
import pandas as pd
from analytics.shot_stats import (source_zone, shot_style, location, profile_rows, profiles, select_shots)
from analytics.pipeline import add_arguments


def shot(**kw):
    r=dict(competition_id=1,game_id=1,organisation_id=10,opponent_organisation_id=20,team_code='A',opponent_team_code='B',player_id=1,player_identity_verified=True,off_lineup='[1,2,3,4,5]',def_lineup='[11,12,13,14,15]',statistic_system='OVR',source_zone='UNDER_THE_BASKET',shot_style='LAYUP',shot_value=2,made=1,points=2,location_available=True)
    r.update(kw);return r

class ShotTests(unittest.TestCase):
    def test_explicit_zone_only(self):
        self.assertEqual(source_zone('2PtsFG under the basket, layup missed',2),'UNDER_THE_BASKET')
        self.assertEqual(source_zone('3PtsFG outside left wing, jump shot made',3),'OUTSIDE_LEFT_WING')
        self.assertEqual(source_zone('2PtsFG under the basket made',2),'UNDER_THE_BASKET')
        self.assertEqual(source_zone('layup made',2),'UNKNOWN')
        self.assertEqual(source_zone('3PtsFG inside paint, shot made',3),'UNKNOWN')
    def test_style(self):
        self.assertEqual(shot_style('floating jump shot missed'),'FLOATER')
        self.assertEqual(shot_style('putback tip‐in made'),'TIP_IN')
        self.assertEqual(shot_style('driving lay-up missed'),'LAYUP')
    def test_location(self):
        self.assertEqual(location(True,0,40),(True,0.0,40.0))
        for args in [(False,20,30),(True,0,0),(True,float('nan'),2),(True,-1,2)]:
            self.assertEqual(location(*args),(False,None,None))
    def test_weighted_efg_and_shares(self):
        a=shot(); b=shot(game_id=2,shot_value=3,points=3,source_zone='OUTSIDE_LEFT');c=shot(game_id=2,made=0,points=0,source_zone='UNKNOWN')
        t=profiles(profile_rows([a,b,c],{}))['shot_profile_competition_stats'];t=t[(t.kind=='TEAM')&(t.direction=='OFF')&(t.dimension=='ZONE')]
        self.assertAlmostEqual(t.attempt_share_pct.sum(),100)
        self.assertEqual(t.loc[t.bucket=='OUTSIDE_LEFT','efg_pct'].iloc[0],150)
        self.assertEqual(t.fga.sum(),3)
    def test_unknown_not_off(self):
        r=shot(off_lineup=None);t=profiles(profile_rows([r],{10:{1,6}}))['shot_profile_game_stats'];a=t[(t.kind=='ONOFF')&(t.direction=='OFF')]
        self.assertEqual(set(a.state),{'UNKNOWN'})
    def test_onoff_partition_and_defense(self):
        t=profiles(profile_rows([shot()],{10:{1,6},20:{11,16}}))['shot_profile_game_stats'];a=t[(t.kind=='ONOFF')&(t.dimension=='ZONE')]
        self.assertEqual(set(a.state),{'ON','OFF'});self.assertEqual(a.fga.sum(),4)
        self.assertEqual(a[(a.direction=='DEF')&(a.group=='11')].points.iloc[0],2)
    def test_unverified_shooter_not_published(self):
        t=profiles(profile_rows([shot(player_identity_verified=False)],{}))['shot_profile_game_stats'];self.assertNotIn('SHOOTER',set(t.kind));self.assertIn('TEAM',set(t.kind))
    def test_combination_filter(self):
        d=pd.DataFrame([shot(),shot(off_lineup=None),shot(off_lineup='[1,2,3,4,6]')]);self.assertEqual(len(select_shots(d,10,players=[1,5])),1);self.assertEqual(len(select_shots(d,10,players=[1,2])),2);self.assertEqual(len(select_shots(d,20,direction='DEF',players=[11,12])),3)
        with self.assertRaises(ValueError):select_shots(d,10,players=[1,1])
    def test_cli(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--shots']).shots)
    def test_empty(self):
        self.assertTrue(profiles([])['shot_profile_game_stats'].empty)

if __name__=='__main__':unittest.main()
