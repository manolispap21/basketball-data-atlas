import argparse
import math
import unittest
import pandas as pd
from analytics.lineup_stats import game_data, KEYS, VALUES, player_state_rows
from analytics.onoff_stats import (wide_states, add_onoff_rates, aggregate_onoff,
                                  filter_onoff, GAME_KEYS, META, STATES)
from analytics.pipeline import add_arguments
from test_lineup_stats import fixture


def compute(args=None, active=None):
    args=fixture() if args is None else args
    active=args[3] if active is None else active
    rows,q=game_data(1,1,*args,onoff_players=active)
    raw=pd.DataFrame(rows,columns=KEYS+VALUES).rename(columns={'players':'player_id','opponent_players':'state'})
    raw.player_id=raw.player_id.astype(int)
    games=add_onoff_rates(wide_states(raw,GAME_KEYS))
    games=games.merge(pd.DataFrame(q)[['organisation_id','possession_eligible']],on='organisation_id')
    for c in META:games[c]='x'
    return games,pd.DataFrame(q),raw


def row(df,p):return df[df.player_id==p].iloc[0]


class OnOffTests(unittest.TestCase):
    def test_substitution_not_full_on_or_off(self):
        g,_,r=compute();p=row(g,5)
        self.assertEqual(p.on_full_off_possessions,0)
        self.assertEqual(p.mixed_full_off_possessions,1)
        self.assertEqual(p.off_full_off_possessions,2)
        self.assertEqual(p.off_terminal_off_possessions,3)
        p=row(g,6);self.assertEqual(p.mixed_full_off_possessions,1)
        self.assertEqual(p.on_terminal_off_points,2)
        self.assertEqual(row(g,1).on_full_off_possessions,3)
    def test_time_and_score_partition(self):
        g,_,_=compute();p=row(g,5)
        self.assertEqual(p.on_seconds,10);self.assertEqual(p.off_seconds,2390)
        self.assertEqual(p.on_points_for,1);self.assertEqual(p.off_points_for,2)
        self.assertEqual(p.on_plus_minus,1);self.assertEqual(p.off_plus_minus,0)
        self.assertTrue((g.on_seconds+g.off_seconds+g.unknown_seconds==2400).all())
        self.assertTrue(g.mixed_seconds.eq(0).all())
    def test_unknown_not_off(self):
        args=fixture();f=args[4]
        f['stints'][1].loc[0,'lineup_a']=None;f['possession_stints'][1].loc[0,'lineup_a']=None
        f['lineup_team_quality'][1].loc[0,['known_seconds','status']]=[2390,'PARTIAL']
        g,_,_=compute(args);p=row(g,6)
        self.assertEqual(p.unknown_seconds,10);self.assertEqual(p.off_seconds,0)
        self.assertEqual(p.unknown_full_off_possessions,1);self.assertEqual(p.off_full_off_possessions,0)
        self.assertEqual(p.on_terminal_off_points,2)
        self.assertEqual(row(g,11).on_full_def_possessions,3)
    def test_supported_excludes_review(self):
        g,_,_=compute();p=row(g,6)
        self.assertEqual(p.on_full_def_possessions,2);self.assertEqual(p.on_supported_full_def_possessions,1)
    def test_no_terminal_is_unknown(self):
        args=fixture();args[4]['possession_stints'][1].loc[:1,'terminal_event_link']=False
        g,_,_=compute(args);self.assertEqual(row(g,6).unknown_terminal_off_possessions,1)
    def test_all_zero_denominator_nan(self):
        g,_,_=compute();p=row(g,1)
        self.assertEqual(p.off_minutes,0);self.assertTrue(math.isnan(p.off_full_ortg));self.assertTrue(math.isnan(p.full_net_rating_diff))
    def test_invalid_possession_keeps_time(self):
        args=fixture();args[4]['possession_game_quality'][1].loc[0,'reference_review']=True
        g,q,_=compute(args);self.assertFalse(q.possession_eligible.any());self.assertEqual(row(g,5).on_seconds,10)
        self.assertTrue(g.on_full_off_possessions.eq(0).all());self.assertTrue(g.full_net_rating_diff.isna().all())
    def test_no_leak_on_bad_segment(self):
        args=fixture();args[4]['possession_stints'][1].loc[1,'offense_points']=99
        g,q,_=compute(args);self.assertFalse(q.possession_eligible.any());self.assertTrue(g.on_full_off_possessions.eq(0).all())
    def test_dnp_and_observed_evidence(self):
        args=fixture();args[3]['A'].add(7)
        active={'A':{1,2,3,4,6},'B':args[3]['B']}
        g,_,_=compute(args,active);self.assertNotIn(7,g.player_id.tolist());self.assertIn(5,g.player_id.tolist())
    def test_zero_time_segment_is_included(self):
        args=fixture();f=args[4]
        for table in ('stints','possession_stints'):
            x=f[table][1];x.loc[x.stint_id==1,['end_elapsed','duration_seconds']]=[0,0];x.loc[x.stint_id==2,['start_elapsed','duration_seconds']]=[0,20]
        g,_,_=compute(args);p=row(g,5);self.assertEqual(p.on_seconds,0);self.assertEqual(p.on_points_for,1);self.assertEqual(p.mixed_full_off_possessions,1)
    def test_weighted_aggregation_and_split(self):
        g,_,_=compute();h=g.copy();h.game_id=2;h.win=1-g.win
        h.loc[h.player_id==6,['on_full_off_points','on_full_off_possessions']]=[9,9]
        t=aggregate_onoff(pd.concat([g,h],ignore_index=True));p=row(t,6)
        self.assertEqual(p.games,2);self.assertAlmostEqual(p.on_full_ortg,900/11)
        self.assertEqual(len(aggregate_onoff(pd.concat([g,h]),by='win')),2*len(g))
        self.assertTrue(filter_onoff(t,method='full',min_possessions=100).empty)
    def test_state_partition_all_candidates(self):
        g,_,_=compute()
        for typ,num in [('off',3),('def',2)]:
            v=sum(g.loc[g.organisation_id==10,state+'_full_'+typ+'_possessions'] for state in STATES)
            self.assertTrue(v.eq(num).all())
    def test_cli(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--onoff']).onoff)


if __name__=='__main__':unittest.main()
