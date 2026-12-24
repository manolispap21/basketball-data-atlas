import argparse
import math
import unittest
from types import SimpleNamespace
import pandas as pd
from analytics.playmaking_stats import (turnover_type,foul_type,score_context,build_game,aggregate,rates,VALUES,STATS,LINKS,TYPES)
from analytics.oncourt_rates import link_auxiliary
from analytics.pipeline import add_arguments
from test_rotation_stats import fixture
from test_oncourt_rates import credit,shot


def game_fixture(unlinked=False, bad_reference=False):
    teams,q,st,ev,lookup=fixture()
    ls={'A':lookup['A'][1],'B':lookup['B'][1]}
    # The FG at 2200 leaves the five-point margin; its assist arrives at
    # the same clock, but after the basket and outside clutch.
    raw=[];records=[];aux=[]
    data=[(1,2000,'P3','A',2,3,1),(2,2100,'P2','A',2,2,2),(3,2200,'P3','A',3,3,3),(4,2200,'ASS','A',1,0,None),(5,2300,'P2','B',11,2,4),(6,2300,'RFOUL','B',11,0,None),(7,2350,'TO','A',1,0,5)]
    if unlinked:data.append((8,2351,'ASS','A',4,0,None))
    ee=[]
    for i,t,k,s,p,pts,pos in data:
        d=dict(event_index=i,stint_id=1,period_number=4,clock_seconds=2400-t,elapsed_seconds=t,action_code=k,team_side=s,player_id=p,points_attempted={'P2':2,'P3':3}.get(k,0),possession_id=pos,point_allocation='POSSESSION',description='Turnover, bad pass (1)' if k=='TO' else 'test',points_a=pts if s=='A' else 0,points_b=pts if s=='B' else 0,statistic_system='OVR',has_location=False)
        raw.append(d);ee.append(d);r=SimpleNamespace(**d)
        if k in ('P2','P3'):
            prefix='fg2' if k=='P2' else 'fg3';records.append((r,s,p,ls,{prefix+'_made':1,prefix+'_attempted':1,'points':pts}))
        elif k=='TO':records.append((r,s,p,ls,{'turnovers':1}))
        else:aux.append((r,s,p,ls,{'ASS':'assists','RFOUL':'fouls_drawn'}[k],1))
    ev=pd.DataFrame(ee);pbp=pd.DataFrame(raw)
    players=pd.DataFrame([dict(player_id=p,team_side=s,has_played=True,first_name='x',last_name='y') for s in ('A','B') for p in ls[s]])
    flags={s:dict(player_shooting_ok=True,player_rebounds_ok=True,player_turnovers_ok=True,rebounds_ok=True,turnovers_ok=True) for s in ls}
    af={s:dict(assists=True,steals=True,blocks=True,fouls=True,fouls_drawn=True) for s in ls}
    if bad_reference:af['A']['assists']=False
    return (1,1,teams,players,pbp,st,ev,lookup,records,flags,aux,af,q,{})


class PlaymakingTests(unittest.TestCase):
    def test_turnover_classification(self):
        self.assertEqual(turnover_type('Turnover, bad pass (3)'),'bad_pass');self.assertEqual(turnover_type('Team turnover; shot clock violation'),'shot_clock');self.assertEqual(turnover_type('Turnover (1)'),'unknown');self.assertEqual(turnover_type('turnover; ball handling'),'ball_handling')
    def test_foul_classification(self):
        self.assertEqual(foul_type('Disqualifying second technical/unsportsmanlike foul'),'disqualifying');self.assertEqual(foul_type('offensive foul'),'offensive');self.assertEqual(foul_type('foul'),'unknown')
    def test_pre_event_score(self):
        t,q,st,e,ls=fixture();p,sec=score_context(e,st,ls,t);self.assertEqual(p[3],(5,0,True));self.assertEqual(p[4],(8,0,False));self.assertEqual(sec['A','clutch','total'],100)
    def test_unknown_time(self):
        t,q,st,e,ls=fixture();ls['A'][1]=();_,sec=score_context(e,st,ls,t);self.assertEqual(sec['A','clutch','known'],0);self.assertEqual(sec['A','clutch','total'],100)
    def test_bad_score(self):
        t,q,st,e,ls=fixture();st.loc[0,'score_a_end']=9
        with self.assertRaisesRegex(ValueError,'SCORE_CHAIN'):score_context(e,st,ls,t)
    def test_shared_link_details(self):
        d=[];links,u,c=link_auxiliary([credit()],[shot(),shot('FT',points=1)],details=d);self.assertEqual(len(d),1);self.assertEqual(len(d[0][-1]),2);self.assertEqual(links[1],[('A',1,'assists')])
    def test_assist_network_and_receiver(self):
        rr,ee,ll,q=build_game(*game_fixture());r=pd.DataFrame(rr);a=r[(r.player_id==1)&r['sample'].eq('all')].iloc[0];b=r[(r.player_id==3)&r['sample'].eq('all')].iloc[0];self.assertEqual(a.assist_points_created,3);self.assertEqual(b.assisted_fg3_received,1);self.assertEqual(ee[0]['passer_id'],1);self.assertEqual(ee[0]['receiver_id'],3);self.assertEqual(ee[0]['points_created'],3)
    def test_clutch_credit_and_shot_context_distinct(self):
        rr,ee,ll,q=build_game(*game_fixture());r=pd.DataFrame(rr);a=r[(r.player_id==1)&r['sample'].eq('clutch')].iloc[0];b=r[(r.player_id==3)&r['sample'].eq('clutch')].iloc[0];self.assertEqual(a.assists,0);self.assertEqual(b.assisted_fg3_received,1);self.assertEqual(b.points,3);self.assertEqual(b.known_seconds,100)
    def test_incomplete_classification_abstains(self):
        rr,ee,ll,q=build_game(*game_fixture(unlinked=True));r=pd.DataFrame(rr);a=r[(r.player_id==0)&r.organisation_id.eq(1)&r['sample'].eq('all')].iloc[0];self.assertEqual(a.unlinked_assists,1);self.assertTrue(math.isnan(a.fg_assisted_pct_denominator));self.assertEqual(next(x for x in ll if x['event_index']==1)['fg_assist_status'],'UNKNOWN')
    def test_invalid_assist_reference(self):
        rr,ee,ll,q=build_game(*game_fixture(bad_reference=True));r=pd.DataFrame(rr);self.assertFalse(ee);self.assertTrue(r[r.organisation_id.eq(1)].assists.isna().all());self.assertEqual(r[r.organisation_id.eq(1)&r.player_id.eq(0)&r['sample'].eq('all')].points.iloc[0],8)
    def test_turnover_and_foul_totals(self):
        rr,ee,ll,q=build_game(*game_fixture());r=pd.DataFrame(rr);a=r[r.player_id.eq(1)&r['sample'].eq('all')].iloc[0];b=r[r.player_id.eq(11)&r['sample'].eq('all')].iloc[0];self.assertEqual(a.turnovers,1);self.assertEqual(a.to_bad_pass,1);self.assertEqual(b.fouls_drawn,1);self.assertEqual(b.fouls_drawn_per40_numerator,1);self.assertEqual(b.fouls_drawn_per40_denominator,600)
    def test_pooled_matching(self):
        rs=[]
        for i,(n,d) in enumerate([(1,2),(1,8),(math.nan,math.nan)]):
            v={k:0 for k in VALUES};v.update(fg_assisted_pct_numerator=n,fg_assisted_pct_denominator=d,game_id=i,key='x');rs.append(v)
        r=rates(aggregate(pd.DataFrame(rs),['key'],VALUES)).iloc[0];self.assertEqual(r.fg_assisted_pct,20);self.assertEqual(r.fg_assisted_pct_denominator_covered_games,2)
    def test_cli(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--playmaking']).playmaking)

if __name__=='__main__':unittest.main()
