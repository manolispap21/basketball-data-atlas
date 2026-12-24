import unittest
import json
import warnings
from types import SimpleNamespace
import numpy as np
import pandas as pd
from analytics.scouting import (Policy,METRICS,position_fields,player_totals,base_reason,metric_reason,shooting_benchmarks,percentile_tables,build_comparison_tables)
from analytics.player_stats import process_side,aggregate_players
from test_player_stats import side,team


def sample():
    raw=side();raw['position']=['PG','SG','SF','PF','C'];rows,_=process_side(raw,team())
    records=[]
    for game in (1,2,3):
        for r in rows:
            x=dict(r,game_id=game)
            # Matched synthetic shooting components, different TS by player.
            pid=x['player_id'];x.update(ts_pct_numerator=10+pid,ts_pct_denominator=20,efg_pct_numerator=4+pid,efg_pct_denominator=10)
            records.append(x)
    g=pd.DataFrame(records);a=aggregate_players(g);a['team_player_box_coverage_pct']=100.
    q=pd.DataFrame([dict(competition_id=1,game_id=i,team_side=s,player_box_eligible=True) for i in (1,2,3) for s in ('A','B')])
    return dict(player_game_stats=g,player_competition_stats=a,player_analytics_quality=q)


class ScoutingTests(unittest.TestCase):
    def test_policy(self):
        for kwargs in ({'min_peers':1},{'min_coverage':0},{'min_minutes':float('nan')},{'min_games':0}):
            with self.assertRaises(ValueError):Policy(**kwargs)
    def test_position(self):
        def f(*v):return position_fields(pd.DataFrame({'position':v}))
        self.assertEqual(f('PG','SG',None)['position_family'],'G');self.assertIsNone(f('PG','SG')['position_exact'])
        self.assertEqual(f('PG','C')['position_status'],'CONFLICTING_FAMILY');self.assertIsNone(f('PG','X')['position_family']);self.assertEqual(f(None)['position_status'],'MISSING')
    def test_empty_and_nullable_positions(self):
        for dtype in ('string', 'object'):
            r=position_fields(pd.DataFrame({'position':pd.Series([],dtype=dtype)}))
            self.assertEqual(r,dict(position_exact=None,position_family=None,position_status='MISSING',positions_observed='[]',position_games=0))
            r=position_fields(pd.DataFrame({'position':pd.Series([' PG ',None,'','SG','x'],dtype=dtype)}))
            self.assertEqual(r['position_games'],2)
            self.assertEqual(r['position_status'],'UNMAPPED')
    def test_dnp_only_player_integration(self):
        f=sample();g=f['player_game_stats'];g['position']=g.position.astype('string')
        g.loc[g.player_id.eq(5),'participation']='DNP'
        a=aggregate_players(g);a['team_player_box_coverage_pct']=100.;f['player_competition_stats']=a
        with warnings.catch_warnings():
            warnings.simplefilter('error',pd.errors.PerformanceWarning)
            t=build_comparison_tables(f,{},Policy(min_peers=2))
        r=t['scouting_player_profiles'].set_index('player_id').loc[5]
        self.assertEqual(r.games_played,0);self.assertEqual(r.position_games,0)
        self.assertEqual(r.position_status,'MISSING');self.assertEqual(r.base_status,'LOW_GAMES')
        self.assertTrue(t['scouting_player_percentiles'].query('player_id == 5').percentile.isna().all())
    def test_pooled_player(self):
        f=sample();g=f['player_game_stats'];g.loc[(g.player_id==1)&(g.game_id==3),'organisation_id']=20
        a=aggregate_players(g);a['team_player_box_coverage_pct']=np.where(a.organisation_id.eq(20),85.,100.);f['player_competition_stats']=a
        r=player_totals(f).set_index('player_id').loc[1];self.assertEqual(r.games_played,3);self.assertEqual(r.team_count,2);self.assertEqual(json.loads(r.organisation_ids),[10,20]);self.assertEqual(r.team_player_box_coverage_pct,85);self.assertAlmostEqual(r.ts_pct,55)
    def test_duplicate_game_rejected(self):
        f=sample();f['player_game_stats']=pd.concat([f['player_game_stats'],f['player_game_stats'].iloc[:1]])
        with self.assertRaisesRegex(ValueError,'DUPLICATE_PLAYER_GAME'):player_totals(f)
    def test_base_gates(self):
        r=dict(games_played=3,minutes=60,seconds_played_games=3,competition_box_coverage_pct=100,team_player_box_coverage_pct=100)
        self.assertEqual(base_reason(SimpleNamespace(**r),Policy()),'ELIGIBLE')
        for col,val,reason in [('games_played',2,'LOW_GAMES'),('minutes',59,'LOW_MINUTES'),('seconds_played_games',2,'LOW_MINUTES_COVERAGE'),('competition_box_coverage_pct',75,'LOW_COMPETITION_BOX_COVERAGE'),('team_player_box_coverage_pct',75,'LOW_TEAM_BOX_COVERAGE')]:
            self.assertEqual(base_reason(SimpleNamespace(**dict(r,**{col:val})),Policy()),reason)
    def test_shooting_exposure(self):
        r=dict(base_status='ELIGIBLE',games_played=3,fg3_pct=100,fg3_pct_games=3,fg3_pct_denominator=2)
        self.assertEqual(metric_reason(pd.Series(r),'fg3_pct',Policy()),'LOW_METRIC_EXPOSURE')
        r['fg3_pct']=np.nan;self.assertEqual(metric_reason(pd.Series(r),'fg3_pct',Policy()),'MISSING_METRIC')
    def test_percentile_ties_and_direction(self):
        a=pd.DataFrame(dict(competition_id=[1]*4,player_id=[1,2,3,4],position_exact=['PG']*4,position_family=['G']*4,position_games=[3]*4,games_played=[3]*4))
        for m in METRICS:a[m]=[1.,2.,2.,4.];a[m+'_status']='ELIGIBLE'
        d=percentile_tables(a,Policy(min_peers=2));x=d[d.scope.eq('COMPETITION')]
        self.assertEqual(x[x.metric.eq('points_per40')].percentile.tolist(),[12.5,50.,50.,87.5]);self.assertEqual(x[x.metric.eq('turnovers_per40')].percentile.tolist(),[87.5,50.,50.,12.5])
        a.loc[0,'position_games']=1;d=percentile_tables(a,Policy(min_peers=4));x=d[(d.metric=='points_per40')&(d.scope=='POSITION_FAMILY')];self.assertTrue(x.percentile.isna().all());self.assertEqual(set(x.status),{'LOW_POSITION_COVERAGE','LOW_PEER_COUNT'})
    def test_weighted_benchmark(self):
        a=pd.DataFrame(dict(competition_id=[1,1],games_played=[3,3],ts_pct_numerator=[10.,50.],ts_pct_denominator=[10.,100.],ts_pct_games=[3,3],efg_pct_numerator=[4.,20.],efg_pct_denominator=[5.,50.],efg_pct_games=[3,3]));q=sample()['player_analytics_quality']
        b=shooting_benchmarks(a,q,Policy()).set_index('metric');self.assertAlmostEqual(b.loc['ts_pct','benchmark_pct'],100*60/110)
        q.loc[:2,'player_box_eligible']=False;b=shooting_benchmarks(a,q,Policy());self.assertTrue(b.benchmark_pct.isna().all())
    def test_integration_relative_ts(self):
        t=build_comparison_tables(sample(),{'gender':'Men','age':'Senior'},Policy(min_peers=2));a=t['scouting_player_profiles'].set_index('player_id');r=a.loc[5]
        self.assertAlmostEqual(r.ts_pct,75);self.assertAlmostEqual(r.ts_benchmark_pct,65);self.assertAlmostEqual(r.relative_ts_percentage_points,10);self.assertAlmostEqual(r.true_shooting_added_points,6)
        self.assertEqual(len(t['scouting_player_percentiles']),5*len(METRICS)*3);self.assertFalse(t['scouting_player_percentiles'].duplicated(['player_id','scope','metric']).any())
        self.assertEqual(a.loc[1,'relative_ts_percentage_points'],-10)
    def test_low_competition_coverage(self):
        f=sample();f['player_analytics_quality'].loc[:2,'player_box_eligible']=False
        t=build_comparison_tables(f,{},Policy(min_peers=2));self.assertTrue(t['scouting_player_percentiles'].percentile.isna().all());self.assertTrue(t['scouting_player_profiles'].relative_ts_percentage_points.isna().all())

if __name__=='__main__':unittest.main()
