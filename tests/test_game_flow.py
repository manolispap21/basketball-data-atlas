import unittest
from types import SimpleNamespace as NS
import pandas as pd
from analytics.game_flow import (garbage,context,foul_trouble,score_chain,scoring_runs,time_windows,possession_windows,timeout_rows,context_rows,foul_exposure,score_summary,add_rates)


def ev(i,t,a=0,b=0,p=4,code='P2',side='A',before=(0,0)):
    return dict(event_index=i,period_number=p,elapsed_seconds=t,clock_seconds=2400-t,stint_id=1,action_code=code,team_side=side,score_a_before=before[0],score_b_before=before[1],points_a=a,points_b=b,score_a_after=before[0]+a,score_b_after=before[1]+b)

class GameFlowTests(unittest.TestCase):
    def test_garbage_boundaries(self):
        self.assertFalse(garbage(4,2099,30));self.assertTrue(garbage(4,2100,-20));self.assertFalse(garbage(4,2279,15));self.assertTrue(garbage(4,2280,15));self.assertFalse(garbage(5,2500,30))
    def test_context_sign(self):
        self.assertEqual(context(4,2200,-21),('TRAILING','GARBAGE_PROXY'))
    def test_score_chain(self):
        s=pd.DataFrame([dict(stint_id=1,period_number=4,start_elapsed=1800,end_elapsed=2400,score_a_start=0,score_b_start=0,score_a_end=2,score_b_end=3)])
        e=pd.DataFrame([ev(1,2100,2),ev(2,2400,b=3,side='B')]);facts,it=score_chain(s,e,{'A':{'points':2},'B':{'points':3}})
        self.assertEqual(facts[1]['score_a_before'],2);self.assertEqual(sum(r[2]-r[1] for r in it),600)
        s.loc[0,'score_b_end']=4
        with self.assertRaisesRegex(ValueError,'FLOW_STINT_END_SCORE'):score_chain(s,e,{'A':{'points':2},'B':{'points':3}})
    def test_runs_and_summary(self):
        f=[ev(1,10,2,p=1),ev(2,20,3,p=1,before=(2,0)),ev(3,30,b=2,p=1,before=(5,0)),ev(4,40,b=3,p=1,before=(5,2)),ev(5,50,b=2,p=1,before=(5,5))];r=scoring_runs(f)
        self.assertEqual([x['points'] for x in r],[5,7]);a=score_summary(f,[],r)[0];self.assertEqual((a['largest_lead'],a['largest_deficit'],a['ties_after_opening'],a['lead_changes']),(5,2,1,1))
    def test_time_windows_final_endpoint(self):
        r=time_windows([ev(1,0,2),ev(2,10,b=3)],10,(5,));a=[x for x in r if x['team_side']=='A'];self.assertEqual(a[0]['plus_minus'],2);self.assertEqual(a[1]['plus_minus'],-3);self.assertEqual(a[1]['end_elapsed'],10)
    def test_rolling_no_bridge(self):
        r=[dict(possession_id=i+1,period_number=1,offense_team_side='A' if i%2==0 else 'B',start_elapsed=i,end_elapsed=i+1,points=2 if i%2==0 else 1) for i in range(10)]
        self.assertEqual(possession_windows(r)[0]['net_rating_a'],100);r[5]['possession_id']=99;self.assertEqual(possession_windows(r),[])
    def test_rolling_no_cross_period(self):
        r=[dict(possession_id=i+1,period_number=1+i//5,offense_team_side='A' if i%2==0 else 'B',start_elapsed=i,end_elapsed=i+1,points=2) for i in range(10)];self.assertEqual(possession_windows(r),[])
    def test_context_conserves_and_split(self):
        f=[ev(1,2280,3,before=(20,5))];i=[(4,2100,2400,20,5,1)];r=context_rows(f,i,[]);a={x['bucket']:x for x in r if x['team_side']=='A' and x['dimension']=='GARBAGE_POLICY'};self.assertEqual(a['GARBAGE_PROXY']['seconds'],120);self.assertEqual(a['GARBAGE_PROXY']['points_for'],3);self.assertEqual(a['COMPETITIVE_PROXY']['seconds'],180)
    def test_rates_matched(self):
        d=add_rates(pd.DataFrame([dict(seconds=40,points_for=90,points_against=10,off_points=3,def_points=2,off_possessions=2,def_possessions=2)]));self.assertEqual(d.net_rating.iloc[0],50)
    def test_timeout_no_skip(self):
        f=[ev(4,2200,code='TIMO')];a=NS(period_number=4,first_event_index=1,last_event_index=3,end_elapsed=2200,start_elapsed=2190,possession_id=1);b=NS(period_number=4,first_event_index=5,last_event_index=6,end_elapsed=2210,start_elapsed=2200,possession_id=2);c=NS(period_number=4,first_event_index=7,last_event_index=8,end_elapsed=2220,start_elapsed=2210,possession_id=3)
        z=timeout_rows(f,[a,b,c],[dict(possession_id=1,offense_team_side='B',points=2),dict(possession_id=3,offense_team_side='A',points=3)]);self.assertTrue(z[0]['eligible']);self.assertEqual(z[1]['reason'],'UNSUPPORTED')
    def test_timeout_spanning(self):
        f=[ev(4,2200,code='TIMO')];a=NS(period_number=4,first_event_index=1,last_event_index=6,end_elapsed=2210,start_elapsed=2190,possession_id=1);z=timeout_rows(f,[a],[]);self.assertTrue(all(x['reason']=='TIMEOUT_WITHIN_POSSESSION' for x in z))
    def test_timeout_temporal_spanning_before_first_event(self):
        f=[ev(4,2200,code='TIMO')];a=NS(period_number=4,first_event_index=5,last_event_index=6,end_elapsed=2210,start_elapsed=2190,possession_id=1);b=NS(period_number=4,first_event_index=7,last_event_index=8,end_elapsed=2220,start_elapsed=2210,possession_id=2)
        z=timeout_rows(f,[a,b],[dict(possession_id=2,offense_team_side='A',points=3)]);self.assertEqual(z[1]['reason'],'TIMEOUT_WITHIN_POSSESSION');self.assertFalse(z[1]['eligible'])
    def test_foul_exposure(self):
        f=[ev(1,10,code='FOUL')];i=[(1,0,10,0,0,1),(1,10,20,0,0,1),(1,20,30,0,0,2)];aux=[(NS(event_index=1),'A',1,{},'fouls',1)];r=foul_exposure(f,i,{'A':{1:(1,),2:()},'B':{}},aux,{'A':{'fouls':True},'B':{'fouls':False}},{'A':{1},'B':set()},{'A':True,'B':False});self.assertEqual(sum(x['on_seconds'] for x in r),20);self.assertEqual(sum(x['unknown_seconds'] for x in r),10);self.assertTrue(foul_trouble(1,2));self.assertFalse(foul_trouble(2,2))
    def test_parser(self):
        import argparse
        from analytics.pipeline import add_arguments
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--game-flow']).game_flow)
