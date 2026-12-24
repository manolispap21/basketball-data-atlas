import argparse
import unittest
from types import SimpleNamespace
import pandas as pd
from analytics.pipeline import add_arguments
from analytics.possession_profiles import duration_bucket, origin, profile, validate_ledger


def fact(**kw):
    r=dict(competition_id=1,game_id=1,organisation_id=10,opponent_organisation_id=20,team_code='A',opponent_team_code='B',points=2,duration_seconds=8,field_goal_attempts=1,free_throw_attempts=0,turnovers=0,offensive_rebounds=0,start_reason='SHOT',end_reason='MADE_FIELD_GOAL',origin='UNKNOWN',supported=True,conservative=True)
    return dict(r,**kw)


def possession(**kw):
    return SimpleNamespace(**dict(dict(period_number=1,possession_id=1,start_elapsed=0,end_elapsed=8,offense_team_side='A',confidence='SUPPORTED',start_reason='SHOT',end_reason='TURNOVER'),**kw))


def ledger():
    p=pd.DataFrame([dict(possession_id=1,period_number=1,offense_team_side='A',points=2,field_goal_attempts=1,free_throw_attempts=0,turnovers=0)])
    e=pd.DataFrame([dict(possession_id=1,period_number=1,point_allocation='POSSESSION',points_a=2,points_b=0,action_code='P2'),dict(possession_id=None,period_number=1,point_allocation='TECHNICAL',points_a=1,points_b=0,action_code='FT')])
    return p,e

class PossessionProfileTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual([duration_bucket(v) for v in [0,4,5,8,9,14,15,24,25]],['00-04','00-04','05-08','05-08','09-14','09-14','15-24','15-24','25+'])
    def test_origin(self):
        a=possession();b=possession(possession_id=2,start_elapsed=8,offense_team_side='B')
        self.assertEqual(origin(a,b),'AFTER_OPPONENT_TURNOVER')
        for kw in [dict(period_number=2),dict(possession_id=3),dict(start_elapsed=9),dict(offense_team_side='A'),dict(confidence='REVIEW'),dict(start_reason='EXPECTED_TAIL')]:
            c=SimpleNamespace(**dict(vars(b),**kw));self.assertEqual(origin(a,c),'UNKNOWN')
    def test_weighted_rates_and_samples(self):
        d=profile([fact(),fact(game_id=2,points=0,supported=False,conservative=False),fact(game_id=2,points=3,conservative=False)])['possession_profile_competition_stats'];d=d[(d.direction=='OFF')&(d.dimension=='TOTAL')].set_index('sample')
        self.assertAlmostEqual(d.loc['candidate','ppp'],5/3);self.assertAlmostEqual(d.loc['candidate','floor_pct'],200/3);self.assertEqual(d.loc['supported','ppp'],2.5);self.assertEqual(d.loc['conservative','possessions'],1)
    def test_partitions_and_defense(self):
        d=profile([fact(),fact(points=0,offensive_rebounds=1)])['possession_profile_game_stats'];a=d[(d.direction=='DEF')&(d['sample']=='candidate')]
        self.assertEqual(set(a.organisation_id),{20});self.assertTrue(a.groupby('dimension').possessions.sum().eq(2).all());self.assertTrue(a.groupby('dimension').share_pct.sum().eq(100).all())
    def test_zero_scoring(self):
        d=profile([fact(points=0)])['possession_profile_game_stats'];self.assertTrue(d.points_per_scoring_possession.isna().all());self.assertTrue(d.floor_pct.eq(0).all())
    def test_ledger_technical(self):
        validate_ledger(*ledger())
    def test_ledger_bad_score(self):
        p,e=ledger();e.loc[0,'points_a']=1
        with self.assertRaisesRegex(ValueError,'SCORE_MISMATCH'):validate_ledger(p,e)
    def test_ledger_bad_count(self):
        p,e=ledger();p.loc[0,'field_goal_attempts']=2
        with self.assertRaisesRegex(ValueError,'COUNT_MISMATCH'):validate_ledger(p,e)
    def test_empty(self):
        self.assertTrue(profile([])['possession_profile_game_stats'].empty)
    def test_cli(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--possession-profiles']).possession_profiles)

if __name__=='__main__':unittest.main()
