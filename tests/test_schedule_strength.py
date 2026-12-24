import unittest
import numpy as np
import pandas as pd
from analytics.schedule_strength import (StrengthPolicy,schedule_pairs,game_facts,components,fit_ratings,shooting_reference,build_context,team_summary,player_summary)


def fixture():
    rows=[];game=0
    for a in range(1,5):
        for b in range(a+1,5):
            for _ in range(2):
                game+=1
                for t,o in ((a,b),(b,a)):
                    pts=80+5*(5-t)-3*(5-o)
                    rows.append(dict(game_id=game,organisation_id=t,opp_organisation_id=o,points=pts,fg_attempted=60,ft_attempted=20,fg_made=30,fg3_made=5,estimated_possessions=70))
    g=pd.DataFrame(rows);s=g[['game_id','organisation_id','opp_organisation_id']].copy()
    return g,s


class StrengthTests(unittest.TestCase):
    def test_policy(self):
        for args in ({'ridge_games':0},{'prior_attempts':-1},{'min_coverage':0},{'min_reference_games':0}):
            with self.assertRaises(ValueError):StrengthPolicy(**args)
    def test_schedule(self):
        s=pd.DataFrame({'game_id':[1,2,3],'status_code':['VALID','CLOS','INIT'],'team_a_organisation_id':[1,2,3],'team_b_organisation_id':[2,3,4]})
        self.assertEqual(len(schedule_pairs(s)),4)
    def test_pair_gate(self):
        g,s=fixture();g.loc[0,'estimated_possessions']=np.nan
        a=game_facts(g,s);self.assertEqual(a.rating_ok.sum(),len(s)-2)
        with self.assertRaisesRegex(ValueError,'DUPLICATE_TEAM_GAME'):game_facts(pd.concat([g,g.iloc[:1]]),s)
    def test_ridge_direction(self):
        g,s=fixture();r=fit_ratings(game_facts(g,s),StrengthPolicy())
        self.assertGreater(r[1]['adjusted_net_rating'],r[4]['adjusted_net_rating'])
        self.assertGreater(r[1]['adjusted_ortg'],r[4]['adjusted_ortg'])
        self.assertLess(r[1]['adjusted_drtg'],r[4]['adjusted_drtg'])
        for v in r.values():self.assertAlmostEqual(v['adjusted_ortg']-v['adjusted_drtg'],v['adjusted_net_rating'])
    def test_disconnected(self):
        g,s=fixture();s=s[((s.organisation_id<=2)&(s.opp_organisation_id<=2))|((s.organisation_id>=3)&(s.opp_organisation_id>=3))];g=g[g.game_id.isin(s.game_id)]
        f=game_facts(g,s);r=fit_ratings(f,StrengthPolicy());self.assertNotEqual(r[1]['component_id'],r[3]['component_id']);c,_=build_context(f,StrengthPolicy());self.assertTrue(c.sos_status.eq('NO_REFERENCE_RATING').all())
    def test_pair_exclusion(self):
        g,s=fixture();p=StrengthPolicy();c,_=build_context(game_facts(g,s),p)
        pair=g.organisation_id.isin([1,2])&g.opp_organisation_id.isin([1,2]);g.loc[pair,'points']+=100
        d,_=build_context(game_facts(g,s),p)
        for col in ('opp_adjusted_net_rating','ts_expected_pct','efg_expected_pct'):
            np.testing.assert_allclose(c.loc[pair,col],d.loc[pair,col])
    def test_shooting_pool_and_shrink(self):
        g,s=fixture();f=game_facts(g,s);a=f[(f.opp_organisation_id==2)&(f.organisation_id!=1)];r=shooting_reference(f,1,2,'ts',StrengthPolicy(prior_attempts=0))
        self.assertAlmostEqual(r['expected_pct'],100*a.ts_n.sum()/a.ts_d.sum());self.assertEqual(r['reference_games'],4)
        z=shooting_reference(f,1,2,'ts',StrengthPolicy(prior_attempts=100));self.assertLessEqual(abs(z['expected_pct']-z['prior_pct']),abs(r['expected_pct']-z['prior_pct']))
    def test_missing_reference(self):
        g,s=fixture();g.loc[(g.opp_organisation_id==2)&(g.organisation_id!=1),'ft_attempted']=np.nan
        r=shooting_reference(game_facts(g,s),1,2,'ts',StrengthPolicy());self.assertEqual(r['status'],'LOW_REFERENCE_COVERAGE_OR_GAMES');self.assertTrue(np.isnan(r['expected_pct']))
    def test_team_sos(self):
        g,s=fixture();p=StrengthPolicy();c,r=build_context(game_facts(g,s),p);t=team_summary(c,r,p).set_index('organisation_id');self.assertTrue(t.sos_status.eq('ELIGIBLE').all());self.assertAlmostEqual(t.loc[1,'sos_opp_adjusted_net_rating'],c[c.organisation_id.eq(1)].opp_adjusted_net_rating.mean())
    def test_player_weighting_and_dnp(self):
        g,s=fixture();p=StrengthPolicy();c,_=build_context(game_facts(g,s),p);c=c[c.organisation_id.eq(1)].iloc[:3].copy();c['ts_expected_pct']=[40.,50.,60.];c['ts_status']='ELIGIBLE';c['efg_expected_pct']=50.;c['efg_status']='ELIGIBLE';c['sos_status']='ELIGIBLE';c['opp_adjusted_net_rating']=[1.,2.,3.]
        a=c[['game_id','organisation_id','opp_organisation_id']].copy();a['player_id']=9;a['participation']='PLAYED';a['minutes']=[10.,20.,30.];a['minutes_reference_ok']=True;a['ts_pct_numerator']=[10.,20.,30.];a['ts_pct_denominator']=[20.,40.,60.];a['efg_pct_numerator']=[5.,10.,15.];a['efg_pct_denominator']=[10.,20.,30.]
        profiles=pd.DataFrame([dict(player_id=9,base_status='ELIGIBLE',ts_benchmark_pct=55.,efg_benchmark_pct=50.,relative_ts_status='ELIGIBLE',relative_efg_status='ELIGIBLE')]);r=player_summary(a,profiles,c,p).iloc[0];self.assertAlmostEqual(r.ts_expected_pct,160/3);self.assertAlmostEqual(r.ts_opponent_adjusted_pct,55+50-160/3);self.assertAlmostEqual(r.ts_opponent_adjusted_added_points,-4.);self.assertAlmostEqual(r.sos_opp_adjusted_net_rating,14/6)
        a['participation']='DNP';profiles['base_status']='LOW_GAMES';profiles['relative_ts_status']='LOW_GAMES';profiles['relative_efg_status']='LOW_GAMES';r=player_summary(a,profiles,c,p).iloc[0];self.assertEqual(r.games_played,0);self.assertTrue(np.isnan(r.ts_opponent_adjusted_pct))

if __name__=='__main__':unittest.main()
