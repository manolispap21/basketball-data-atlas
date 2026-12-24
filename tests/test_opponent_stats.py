import argparse
import math
import unittest
from types import SimpleNamespace
import pandas as pd
from analytics.opponent_stats import (position,tactics,group_keys,event_counts,validate_events,
    shooting_rates,aggregate,add_event_rates,event_game,box_profiles,VALUES,BASE,SHOT,COUNTS_E)
from analytics.lineup_stats import game_data,label
from analytics.pipeline import add_arguments
from test_lineup_stats import fixture,A,A2,B


def event_fixture():
    teams,periods,n,roster,frames,schedule=fixture()
    # Synthetic possession 1: a technical FT before a substitution, then made 2P.
    raw=[];ev=[];el=[];st=frames['stints'][1]
    for i,side,sid,action,points,pid,pos in [(1,'A',1,'FT',1,5,None),(2,'A',2,'P2',2,6,1),(3,'B',3,'P2',2,11,2)]:
        r=st.set_index('stint_id').loc[sid];pa=points if side=='A' else 0;pb=points if side=='B' else 0
        base=dict(event_index=i,period_number=1,clock_seconds=600-int(r.end_elapsed),action_code=action)
        raw.append(dict(base,team_side=side,player_id=pid,organisation_id=teams[side]['organisation_id'],made_effective=True,points_attempted=points,description='made'))
        ev.append(dict(base,team_side=side,stint_id=sid,elapsed_seconds=r.end_elapsed,possession_id=pos,event_role='FREE_THROW' if action=='FT' else 'OFFENSE',point_allocation='TECHNICAL' if pos is None else 'POSSESSION',points_a=pa,points_b=pb,lineup_a=r.lineup_a,lineup_b=r.lineup_b))
        el.append(dict(base,lineup_a_before=r.lineup_a,lineup_b_before=r.lineup_b))
    for s in ('A','B'):
        teams[s].update({k:0 for k in SHOT+('reb_offensive','reb_defensive','turnovers')});teams[s].update(fg2_made=1,fg2_attempted=1,ft_made=int(s=='A'),ft_attempted=int(s=='A'))
    players=pd.DataFrame([dict(player_id=p,team_side=s,position='C' if p in (5,15) else 'PG',has_played=True,**{k:0 for k in SHOT+('reb_offensive','reb_defensive','turnovers')}) for s in ('A','B') for p in sorted(roster[s])])
    players.loc[players.player_id.eq(5),['ft_made','ft_attempted']]=1
    players.loc[players.player_id.isin([6,11]),['fg2_made','fg2_attempted']]=1
    raw,ev,el=map(pd.DataFrame,(raw,ev,el));ep=ev.copy()
    return raw,ev,el,ep,st,roster,teams,players,periods,n,frames,schedule


class OpponentTests(unittest.TestCase):
    def test_positions(self):
        self.assertEqual(position('G'),'G');self.assertEqual(position(None),'UNKNOWN');self.assertEqual(position('G/F'),'UNKNOWN')
    def test_tactical_ambiguity(self):
        p={1:'PG',2:'SG',3:'G',4:'F',5:'C'};t=tactics(A,p)
        self.assertEqual(t,{'declared_center':'YES','two_bigs':'UNKNOWN','three_guards':'YES'})
        self.assertEqual(tactics((),p)['declared_center'],'UNKNOWN')
    def test_combinations_and_mixed(self):
        g=list(group_keys([A,A2],set(A)|set(A2),{}));self.assertIn(('lineup',4,label((1,2,3,4)),''),g);self.assertFalse(any(x[1]==5 for x in g));self.assertIn(('onoff',1,'5','MIXED'),g)
    def test_unknown_not_off(self):
        g=list(group_keys([A,()],set(A)|{6},{}));self.assertIn(('onoff',1,'6','UNKNOWN'),g);self.assertFalse(any(x[0]=='lineup' for x in g))
    def test_technical_counts(self):
        x=event_counts(SimpleNamespace(action_code='FT',made_effective=True,points_attempted=1,team_side='A',points_a=1,points_b=0));self.assertEqual(x,{'ft_attempted':1,'ft_made':1,'points':1})
    def test_unknown_made_rejected(self):
        with self.assertRaisesRegex(ValueError,'SHOT_MADE_UNKNOWN'):event_counts(SimpleNamespace(action_code='P2',made_effective=None))
    def test_ambiguous_rebound_not_guessed(self):
        self.assertEqual(event_counts(SimpleNamespace(action_code='TREB',description='Team rebound')),{});self.assertEqual(event_counts(SimpleNamespace(action_code='TREB',description='Team offensive rebound')),{'oreb':1})
    def test_shooting_and_event_identity(self):
        x=event_fixture();r,_,f=validate_events(*x[:8]);self.assertEqual(len(r),3);self.assertTrue(all(v['player_shooting_ok'] for v in f.values()))
    def test_corrupt_event_rejected(self):
        x=event_fixture();x[1].loc[0,'clock_seconds']=1
        with self.assertRaisesRegex(ValueError,'EVENT_IDENTITY'):validate_events(*x[:8])
    def test_bad_actor_rejected(self):
        x=event_fixture();x[0].loc[1,'player_id']=5
        with self.assertRaisesRegex(ValueError,'ACTOR_NOT_ON_COURT'):validate_events(*x[:8])
    def test_player_reference_separate(self):
        x=event_fixture();x[7].loc[x[7].player_id.eq(6),'fg2_made']=0
        _,_,flags=validate_events(*x[:8]);self.assertFalse(flags['A']['player_shooting_ok']);self.assertTrue(flags['B']['player_shooting_ok'])
    def test_shooting_reference_rejected(self):
        x=event_fixture();x[6]['A']['fg2_attempted']=2
        with self.assertRaisesRegex(ValueError,'EVENT_SHOOTING_REFERENCE'):validate_events(*x[:8])
    def test_weighted_shooting_and_missing(self):
        d=pd.DataFrame([dict(team=1,game_id=i,fg2_made=m,fg2_attempted=a,fg3_made=0,fg3_attempted=0,ft_made=0,ft_attempted=0,points=m*2,oreb=r) for i,m,a,r in [(1,1,1,1),(2,0,9,None)]])
        t=shooting_rates(aggregate(d,['team'],SHOT+('points','oreb')));self.assertEqual(t.efg_pct.iloc[0],10);self.assertTrue(math.isnan(t.oreb.iloc[0]))
    def test_matched_possession_and_technical(self):
        x=event_fixture();r,lookup,flags=validate_events(*x[:8]);_,q=game_data(1,1,x[6],x[8],x[9],x[5],x[10],x[11]);rr,pp,oo=event_game(1,1,x[6],x[7],x[4],x[10],r,lookup,flags,q);df=pd.DataFrame(rr)
        e=df[(df.organisation_id==10)&(df.group==label((1,2,3,4)))&(df.period_number==1)]
        a=e[e['sample']=='event'].iloc[0];b=e[e['sample']=='supported_full_event_checked'].iloc[0]
        self.assertEqual(a.off_points,3);self.assertEqual(a.off_ft_made,1);self.assertEqual(b.off_points,2);self.assertEqual(b.off_ft_made,0);self.assertEqual(b.off_possessions,1)
        self.assertTrue(math.isnan(a.off_possessions));self.assertTrue(math.isnan(b.seconds));self.assertGreater(len(pp),0);self.assertGreater(len(oo),0)
        # The opponent's made shot appears once per on-court defender, not as individual marking.
        z=pd.DataFrame(pp);self.assertEqual(z[(z.organisation_id==10)&(z.opponent_player_id==11)].points.sum(),10)
    def test_cli(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--opponents']).opponents)


if __name__=='__main__':unittest.main()
