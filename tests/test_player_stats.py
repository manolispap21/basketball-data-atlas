import math
import tempfile
import unittest
from pathlib import Path
import pandas as pd
from analytics.player_metrics import COUNTS, components, add_rates, game_score
from analytics.player_stats import clean_player, process_side, aggregate_players, aggregate_player_splits, build_player_tables
from analytics.pipeline import run, add_arguments
from analytics.team_stats import SOURCES
import argparse
from test_analytics_quality import fixture


def player(pid=1, seconds=2401//2, **kwargs):
    p=dict.fromkeys(COUNTS,0)
    p.update(player_id=pid,organisation_id=10,team_side='A',first_name='Test',last_name=str(pid),seconds_played=seconds,has_played=True,is_starter=True,efficiency=0,plus_minus=0)
    p.update(kwargs);return p


def team(**kwargs):
    t=dict.fromkeys(COUNTS,0)
    t.update(competition_id=1,game_id=1,organisation_id=10,team_side='A',team_id=100,team_code='AAA',win=1,loss=0,game_minutes=40,point_diff=2,points=2,fg_made=1,fg_attempted=2,fg2_made=1,fg2_attempted=2,opp_reb_defensive=1,opp_reb_offensive=0,opp_reb_total=1,opp_fg_attempted=4,opp_fg3_attempted=1,reb_total=0,team_reb_total=0,team_reb_offensive=0,team_reb_defensive=0,team_turnovers=0)
    for s in SOURCES:t.update({s+'_possessions':10,s+'_opp_possessions':12})
    t.update(kwargs);return t


def side():
    return pd.DataFrame([player(i,2399 if i==1 else 2400,points=2 if i==1 else 0,fg_made=int(i==1),fg_attempted=int(i<=2),fg2_made=int(i==1),fg2_attempted=int(i<=2),plus_minus=2) for i in range(1,6)])


class PlayerTests(unittest.TestCase):
    def test_false_flag_positive_time(self):
        p=clean_player(player(has_played=False,seconds=12));self.assertEqual(p['participation'],'PLAYED');self.assertTrue(p['participation_flag_conflict'])
    def test_dnp_and_unknown(self):
        self.assertEqual(clean_player(player(seconds=0,has_played=False,is_starter=False))['participation'],'DNP')
        self.assertEqual(clean_player(player(seconds=0,has_played=None,is_starter=False))['participation'],'UNKNOWN')
    def test_missing_not_zero(self):
        self.assertTrue(math.isnan(clean_player(player(assists=None))['assists']))
    def test_shooting_invalid(self):
        with self.assertRaisesRegex(ValueError,'MAKES'):clean_player(player(fg_made=1))
    def test_identity(self):
        raw=side();raw.loc[0,'organisation_id']=20
        with self.assertRaisesRegex(ValueError,'TEAM_MISMATCH'):process_side(raw,team())
    def test_duplicate(self):
        raw=side();raw.loc[0,'player_id']=2
        with self.assertRaisesRegex(ValueError,'INVALID_PLAYER_ID'):process_side(raw,team())
    def test_team_shooting(self):
        with self.assertRaisesRegex(ValueError,'SHOOTING_MISMATCH'):process_side(side(),team(points=4))
    def test_dnp_excluded_and_rates(self):
        raw=pd.concat([side(),pd.DataFrame([player(6,0,has_played=False,is_starter=False)])],ignore_index=True)
        rows,q=process_side(raw,team());self.assertEqual(q['played'],5);self.assertEqual(q['dnp'],1);self.assertTrue(q['minutes_reference_ok']);self.assertTrue(q['plus_minus_reference_ok'])
        self.assertTrue(math.isnan(rows[-1]['points']));self.assertAlmostEqual(rows[0]['estimated_points_per100_estimated'],200/(11*2399/2400));self.assertAlmostEqual(rows[0]['points_per40'],2*2400/2399)
        a=aggregate_players(pd.DataFrame(rows));self.assertEqual(a.games_played.sum(),5);self.assertEqual(a.dnp_games.sum(),1)
    def test_coarse_and_missing_pm(self):
        raw=side();raw.seconds_played=2400;raw.plus_minus=0
        rows,q=process_side(raw,team());self.assertFalse(q['minutes_reference_ok']);self.assertFalse(q['plus_minus_reference_ok']);self.assertEqual(rows[0]['minutes'],40);self.assertTrue(math.isnan(rows[0]['plus_minus']));self.assertTrue(math.isnan(rows[0]['estimated_usg_pct']))
    def test_overtime_rate(self):
        p=player(seconds=1350,points=2,fg_made=1,fg_attempted=2,fg2_made=1,fg2_attempted=2)
        r=add_rates({},components(p,team(game_minutes=45,fg_attempted=8)))
        self.assertAlmostEqual(r['estimated_usg_pct'],50);self.assertAlmostEqual(r['points_per40'],2*2400/1350)
    def test_game_score(self):
        p=player(points=10,fg_made=4,fg_attempted=8,ft_made=2,ft_attempted=2,reb_offensive=1,reb_defensive=2,assists=3,steals=1,blocks=1,fouls=2,turnovers=1)
        self.assertAlmostEqual(game_score(p),9.3)
    def test_aggregate_matched_source(self):
        r,_=process_side(side(),team());a=r[0];b=dict(a,game_id=2,win=0,loss=1);b['estimated_points_per100_estimated_numerator']=math.nan;b['estimated_points_per100_estimated_denominator']=math.nan
        df=pd.DataFrame([a,b]);agg=aggregate_players(df).iloc[0];self.assertEqual(agg.games_played,2);self.assertEqual(agg.estimated_points_per100_estimated_games,1);self.assertAlmostEqual(agg.estimated_points_per100_estimated,a['estimated_points_per100_estimated']);self.assertEqual(len(aggregate_player_splits(df,'win')),2)
    def test_weighted_shooting(self):
        r,_=process_side(side(),team());a=r[0];b=dict(a,game_id=2,fg_pct_numerator=1,fg_pct_denominator=9)
        agg=aggregate_players(pd.DataFrame([a,b])).iloc[0];self.assertEqual(agg.fg_pct,20)
    def test_cli_flags(self):
        parser=argparse.ArgumentParser();add_arguments(parser);self.assertTrue(parser.parse_args(['1','--players']).players);self.assertFalse(parser.parse_args(['1']).players)
    def test_box_only_pipeline(self):
        s,b,p,_=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);meta=data/'metadata'/'1';meta.mkdir(parents=True);game=data/'processed'/'1'/'1';game.mkdir(parents=True)
            pd.DataFrame([dict(s,game_id=1,status_code='CLOS')]).to_csv(meta/'schedule.csv',index=False)
            b.assign(game_id=1,competition_id=1).to_csv(game/'box_teams.csv',index=False)
            p.assign(game_id=1,competition_id=1).to_csv(game/'period_scores.csv',index=False)
            rows=[]
            for i,rec in enumerate(b.to_dict('records')):
                rows.append(player(i+1,2400,organisation_id=rec['organisation_id'],team_side=rec['team_side'],**{k:rec[k] for k in COUNTS if k in rec}))
            pd.DataFrame(rows).assign(game_id=1,competition_id=1).to_csv(game/'box_players.csv',index=False)
            f=build_player_tables(data,1,box_only=True);self.assertEqual(len(f['player_game_stats']),2)
            self.assertEqual(run(1,box_only=True,csv_only=True,data_dir=data,players=True),0)
            self.assertTrue((data/'analytics/players/box_only/csv/competitions/1/manifest.json').exists())
