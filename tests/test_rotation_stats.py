import unittest
import pandas as pd
from analytics.rotation_stats import (is_clutch, clutch_seconds, clutch_game, rotation_game, rates, shooting_rates, aggregate)


def fixture():
    teams={'A':dict(organisation_id=1,points=8,team_code='A'),'B':dict(organisation_id=2,points=2,team_code='B')}
    q=[dict(team_side=s,stint_eligible=True,possession_eligible=False,known_seconds=600,game_seconds=600) for s in ('A','B')]
    st=pd.DataFrame([dict(stint_id=1,period_number=4,start_elapsed=1800,end_elapsed=2400,duration_seconds=600,score_a_start=0,score_b_start=0,score_a_end=8,score_b_end=2,points_a=8,points_b=2,lineup_a='[1,2,3,4,5]',lineup_b='[11,12,13,14,15]')])
    ev=pd.DataFrame([dict(stint_id=1,event_index=i+1,elapsed_seconds=t,points_a=a,points_b=b,possession_id=None) for i,(t,a,b) in enumerate([(2000,3,0),(2100,2,0),(2200,3,0),(2300,0,2)])])
    lookup={'A':{1:(1,2,3,4,5)},'B':{1:(11,12,13,14,15)}}
    return teams,q,st,ev,lookup

class RotationTests(unittest.TestCase):
    def test_clutch_boundaries(self):
        self.assertFalse(is_clutch(3,1800,0,0));self.assertFalse(is_clutch(4,2099,5,0));self.assertTrue(is_clutch(4,2100,5,0));self.assertFalse(is_clutch(4,2400,6,0))
    def test_overtime(self):
        self.assertTrue(is_clutch(5,2400,0,0));self.assertTrue(is_clutch(6,2700,5,0));self.assertFalse(is_clutch(6,2699,0,0))
    def test_elapsed_intersection(self):
        self.assertEqual(clutch_seconds(4,2000,2150,3,0),50);self.assertEqual(clutch_seconds(4,2100,2200,6,0),0)
    def test_pre_event_margin_and_time(self):
        teams,q,st,ev,lookup=fixture();rows,_=clutch_game(1,1,teams,st,ev,lookup,{},q,[],{});d=pd.DataFrame(rows);r=d[(d.kind=='team')&(d.organisation_id==1)].iloc[0]
        self.assertEqual(r.seconds,100);self.assertEqual(r.points_for,5);self.assertEqual(r.points_against,0);self.assertEqual(r.off_possessions,0)
        self.assertEqual(d[(d.kind=='player')&(d.organisation_id==1)].seconds.sum(),500)
    def test_unknown_not_allocated(self):
        teams,q,st,ev,lookup=fixture();lookup['A'][1]=();rows,_=clutch_game(1,1,teams,st,ev,lookup,{},q,[],{});d=pd.DataFrame(rows);self.assertEqual(d[(d.kind=='unknown')&(d.organisation_id==1)].seconds.sum(),100)
    def test_score_chain_rejects(self):
        teams,q,st,ev,lookup=fixture();st.loc[0,'score_a_end']=9
        with self.assertRaisesRegex(ValueError,'CLUTCH_STINT_SCORE_CHAIN'):clutch_game(1,1,teams,st,ev,lookup,{},q,[],{})
    def test_rating_uses_possession_points(self):
        t=rates(pd.DataFrame([dict(seconds=60,points_for=99,points_against=50,off_possessions=2,def_possessions=2,off_possession_points=3,def_possession_points=2)]));self.assertEqual(t.net_rating.iloc[0],50)
    def test_shooting(self):
        t=shooting_rates(pd.DataFrame([dict(fg2_made=1,fg2_attempted=2,fg3_made=1,fg3_attempted=2,ft_made=0,ft_attempted=0,points=5)]));self.assertEqual(t.efg_pct.iloc[0],62.5);self.assertTrue(pd.isna(t.ft_pct.iloc[0]))
    def test_rotation_spells(self):
        teams,q,st,ev,lookup=fixture();a=st.iloc[0].to_dict();a.update(period_number=1,start_elapsed=0,end_elapsed=300,duration_seconds=300,points_a=3,points_b=0);b=dict(a,stint_id=2,start_elapsed=300,end_elapsed=600,lineup_a='[1,2,3,4,6]',points_a=5,points_b=2)
        roster={'A':set(range(1,7)),'B':set(range(11,16))};players=pd.DataFrame([dict(player_id=i,team_side=s,has_played=True,first_name='x',last_name='y') for s,ids in roster.items() for i in ids]);rows,spells,ls=rotation_game(1,1,teams,players,pd.DataFrame([a,b]),roster,q);d=pd.DataFrame(rows).set_index('player_id');self.assertEqual(d.loc[1,'seconds'],600);self.assertEqual(d.loc[1,'period_spells'],1);self.assertEqual(d.loc[5,'observed_exits'],1);self.assertEqual(d.loc[6,'observed_entries'],1);self.assertEqual(d.loc[6,'closer'],1);self.assertEqual(d.loc[5,'starter'],1)
    def test_aggregate_ratios(self):
        d=pd.DataFrame([dict(game_id=1,key='x',seconds=10),dict(game_id=2,key='x',seconds=50)]);r=aggregate(d,['key'],['seconds']);self.assertEqual(r.seconds.iloc[0],60);self.assertEqual(r.games.iloc[0],2)

    def test_supported_possession_and_mixed_lineup(self):
        teams,q,st,ev,lookup=fixture()
        for x in q:x['possession_eligible']=True
        # First possession begins in clutch, but its lineup changes; only common players receive it.
        ev.loc[1,'possession_id']=1;ev.loc[2,'possession_id']=2
        lookup['A'][2]=(1,2,3,4,6);lookup['B'][2]=lookup['B'][1]
        p=pd.DataFrame([dict(possession_id=1,period_number=4,start_elapsed=2100,end_elapsed=2100,offense_team_side='A',points=2,confidence='SUPPORTED'),dict(possession_id=2,period_number=4,start_elapsed=2200,end_elapsed=2200,offense_team_side='A',points=3,confidence='REVIEW')])
        pq=pd.DataFrame([dict(possession_id=i,empty_tail=False) for i in (1,2)])
        seg=pd.DataFrame([dict(possession_id=i,stint_id=j) for i,j in [(1,1),(1,2),(2,1)]])
        f={'possessions':{1:p},'possession_quality':{1:pq},'possession_stints':{1:seg}}
        rows,_=clutch_game(1,1,teams,st,ev,lookup,f,q,[],{});d=pd.DataFrame(rows);a=d[d.organisation_id==1]
        self.assertEqual(a[a.kind=='team'].off_possessions.sum(),1)
        self.assertEqual(a[a.kind=='mixed'].off_possessions.sum(),1)
        self.assertEqual(a[a.kind=='lineup'].off_possessions.sum(),0)
        self.assertEqual(a[a.kind=='player'].off_possessions.sum(),4)
        self.assertEqual(a[a.kind=='team'].off_possession_points.sum(),2)
        self.assertEqual(a[a.kind=='team'].points_for.sum(),5)

    def test_parser(self):
        import argparse
        from analytics.pipeline import add_arguments
        p=argparse.ArgumentParser();add_arguments(p)
        self.assertTrue(p.parse_args(['1','--rotation']).rotation)
