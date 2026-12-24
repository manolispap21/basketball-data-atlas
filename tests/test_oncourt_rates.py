import argparse
import math
import unittest
from collections import Counter
from types import SimpleNamespace
import pandas as pd
from analytics.oncourt_rates import (link_auxiliary, components_event, blank_counts, game_rates,
    aggregate_rates, auxiliary, write_components, EVENT_RATES, RATES, LINK_COUNTS, EXPOSURES, POS_COUNTS)
from analytics.lineup_stats import game_data
from analytics.opponent_stats import validate_events
from analytics.pipeline import add_arguments
from test_opponent_stats import event_fixture
from test_lineup_stats import A,B


LS={'A':A,'B':B}
def evt(code, pos=1, clock=100, sid=1, alloc='POSSESSION'):
    return SimpleNamespace(action_code=code,period_number=1,clock_seconds=clock,stint_id=sid,possession_id=pos,point_allocation=alloc)
def credit(k='assists',s='A',pid=1,clock=100,sid=1):return (evt('ASS',clock=clock,sid=sid),s,pid,LS,k,sid)
def shot(code='P2',pos=1,actor=2,side='A',points=2,clock=100,alloc='POSSESSION'):
    return (evt(code,pos,clock,alloc=alloc),side,actor,LS,{'points':points,'turnovers':int(code=='TO')})
def ok():return dict(shooting=True,turnovers=True,rebounds=True,team_rebounds=True,assists=True,blocks=True,steals=True,fouls=True,fouls_drawn=True)


class OnCourtTests(unittest.TestCase):
    def test_fg_assist_link(self):
        links,unlinked,context=link_auxiliary([credit()],[shot()]);self.assertEqual(links[1],[('A',1,'assists')]);self.assertEqual(context[1,'fg_assists'],1);self.assertEqual(sum(unlinked.values()),0)
    def test_ft_assist_counts_once(self):
        links,unlinked,context=link_auxiliary([credit()],[shot('FT',points=1),shot('FT',points=1)]);self.assertEqual(len(links[1]),1);self.assertEqual(context[1,'ft_assists'],1);self.assertEqual(context[1,'fg_assists'],0)
    def test_and_one_same_actor_and_possession(self):
        links,_,context=link_auxiliary([credit()],[shot(),shot('FT',points=1)]);self.assertEqual(len(links[1]),1);self.assertEqual(context[1,'fg_assists'],1)
    def test_ambiguous_ft_context(self):
        for items in ([shot('FT',pos=1,points=1),shot('FT',pos=2,points=1)],[shot('FT',actor=2,points=1),shot('FT',actor=3,points=1)],[shot(),shot()]):
            links,unlinked,_=link_auxiliary([credit()],items);self.assertFalse(links);self.assertEqual(unlinked[1,'assists'],1)
    def test_technical_ft_not_linked(self):
        links,unlinked,_=link_auxiliary([credit()],[shot('FT',points=1,alloc='TECHNICAL')]);self.assertFalse(links);self.assertEqual(unlinked[1,'assists'],1)
    def test_no_self_assist_or_nearest_clock(self):
        for items in ([shot(actor=1)],[shot(clock=99)]):
            links,unlinked,_=link_auxiliary([credit()],items);self.assertFalse(links);self.assertEqual(unlinked[1,'assists'],1)
    def test_no_duplicate_credit(self):
        links,u,_=link_auxiliary([credit(),credit(pid=3)],[shot()]);self.assertFalse(links);self.assertEqual(sum(u.values()),2)
    def test_steal_defensive_possession(self):
        links,u,_=link_auxiliary([credit('steals')],[shot('TO',side='B',actor=11,points=0)]);self.assertEqual(links[1],[('A',1,'steals')]);self.assertEqual(sum(u.values()),0)
    def test_2p_block_not_3p(self):
        for code,num in [('P2',1),('P3',0)]:
            links,_,c=link_auxiliary([credit('blocks')],[shot(code,side='B',actor=11,points=0)]);self.assertEqual(links[1],[('A',1,'blocks')]);self.assertEqual(c[1,'blocks_2pa'],num)
    def test_observed_denominators(self):
        c=blank_counts();c['self'].update(fg2_made=2,fg2_attempted=4,ft_attempted=2,turnovers=1,assists=4,oreb=2,dreb=3,blocks=2);c['own'].update(fg2_made=5,fg2_attempted=10,ft_attempted=4,turnovers=2,oreb=4,dreb=6);c['opp'].update(fg2_attempted=5,fg3_attempted=3,oreb=3,dreb=4)
        r=components_event(c,ok(),ok(),2,1);self.assertEqual(r['on_event_fg_ast_pct'],(2,3));self.assertEqual(r['on_event_oreb_pct'],(2,8));self.assertEqual(r['on_event_dreb_pct'],(3,9));self.assertEqual(r['on_event_blk_2pa_pct'],(1,5));self.assertAlmostEqual(r['on_event_usage_proxy_pct'][0],5.88)
    def test_unmatched_and_bad_reference_abstain(self):
        c=blank_counts();r=components_event(c,dict(ok(),turnovers=False),dict(ok(),team_rebounds=False),None,None)
        for k in EVENT_RATES:self.assertTrue(math.isnan(r[k][0]))
    def test_full_sample_excludes_mixed_and_technical(self):
        raw,ev,el,ep,st,roster,teams,players,periods,n,frames,schedule=event_fixture()
        for k in ('assists','steals','blocks','fouls','fouls_drawn'):players[k]=0
        records,lookup,flags=validate_events(raw,ev,el,ep,st,roster,teams,players);_,q=game_data(1,1,teams,periods,n,roster,frames,schedule,onoff_players=roster)
        aux,af=auxiliary(raw,ev,el,lookup,roster,teams,players);rows,q=game_rates(1,1,teams,players,st,frames,records,lookup,flags,q,aux,af);d=pd.DataFrame(rows).set_index('player_id')
        self.assertEqual(d.loc[1,'supported_off_possessions'],1);self.assertEqual(d.loc[5,'supported_off_possessions'],0);self.assertEqual(d.loc[6,'supported_off_possessions'],0);self.assertEqual(d.loc[5,'supported_full_points_per100_numerator'],0);self.assertEqual(d.loc[6,'supported_full_points_per100_numerator'],0)
        self.assertEqual(d.loc[5,'on_event_usage_proxy_pct_numerator'],.44);self.assertEqual(q[0]['supported_event_mismatches'],3)
    def test_pooled_weighted_matched_components(self):
        a=[];k='supported_full_points_per100'
        for i,(n,d) in enumerate([(10,10),(10,30),(99,None),(0,0)]):
            r=dict(competition_id=1,organisation_id=1,team_code='A',player_id=1,game_id=i,first_name='x',last_name='y',**{e:0 for e in EXPOSURES+LINK_COUNTS+('unlinked_assists','unlinked_steals','unlinked_blocks')});pairs={x:(math.nan,math.nan) for x in RATES};pairs[k]=(n,d);write_components(r,pairs);a.append(r)
        p=aggregate_rates(pd.DataFrame(a)).iloc[0];self.assertEqual(p[k],50);self.assertEqual(p[k+'_games'],3);self.assertEqual(p[k+'_positive_exposure_games'],2);self.assertEqual(p[k+'_coverage_pct'],75)
    def test_cli(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--oncourt']).oncourt)

if __name__=='__main__':unittest.main()
