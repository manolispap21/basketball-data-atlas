import argparse
import math
import unittest
import pandas as pd
from analytics.lineup_stats import (game_data, lineup, common_lineup, groups, label,
                                    rates, aggregate, filter_lineups, KEYS, VALUES)
from analytics.pipeline import add_arguments

A=(1,2,3,4,5); A2=(1,2,3,4,6); B=(11,12,13,14,15)


def fixture():
    teams={'A':{'organisation_id':10,'points':3},'B':{'organisation_id':20,'points':2}}
    periods=pd.DataFrame([dict(period_number=i,team_side=s,points=(teams[s]['points'] if i==1 else 0)) for i in range(1,5) for s in ('A','B')])
    # First possession crosses a substitution. One technical point is in stint 1
    # but not in the possession ledger. Second possession belongs to B.
    stints=[];pos=[];seg=[];pq=[]
    for i,period,start,end,a,pa,pb in [(1,1,0,10,A,1,0),(2,1,10,20,A2,2,0),(3,1,20,600,A2,0,2),
                                      (4,2,600,1200,A2,0,0),(5,3,1200,1800,A2,0,0),(6,4,1800,2400,A2,0,0)]:
        stints.append(dict(stint_id=i,period_number=period,start_elapsed=start,end_elapsed=end,duration_seconds=end-start,lineup_a=label(a),lineup_b=label(B),points_a=pa,points_b=pb))
    for pid,period,side,parts,pts,conf in [(1,1,'A',[1,2],2,'SUPPORTED'),(2,1,'B',[3],2,'REVIEW'),
                                         (3,2,'A',[4],0,'SUPPORTED'),(4,3,'B',[5],0,'SUPPORTED'),(5,4,'A',[6],0,'SUPPORTED')]:
        pos.append(dict(possession_id=pid,period_number=period,offense_team_side=side,start_elapsed=stints[parts[0]-1]['start_elapsed'],end_elapsed=stints[parts[-1]-1]['end_elapsed'],duration_seconds=sum(stints[i-1]['duration_seconds'] for i in parts),points=pts,field_goal_attempts=1,free_throw_attempts=0,turnovers=0,offensive_rebounds=0,start_reason='SHOT',confidence=conf))
        pq.append(dict(possession_id=pid,period_number=period,offense_team_side=side,confidence=conf,empty_tail=False,structural_fail=False,reference_review=False))
        for i in parts:
            r=stints[i-1];terminal=i==parts[-1];v=pts if terminal else 0
            seg.append(dict(possession_id=pid,stint_id=i,period_number=period,offense_team_side=side,start_elapsed=r['start_elapsed'],end_elapsed=r['end_elapsed'],duration_seconds=r['duration_seconds'],lineup_a=r['lineup_a'],lineup_b=r['lineup_b'],points_a=v if side=='A' else 0,points_b=v if side=='B' else 0,offense_points=v,field_goal_attempts=int(terminal),free_throw_attempts=0,turnovers=0,offensive_rebounds=0,terminal_event_link=terminal,possession_confidence=conf))
    frames={
        'game_manifest':[dict(status='REVIEW',lineup_status='VERIFIED_EXACT',possession_status='REVIEW',stints=len(stints),possessions=len(pos),segments=len(seg))],
        'lineup_game_quality':[dict(status='VERIFIED_EXACT',game_seconds=2400,clock_flags='')],
        'lineup_team_quality':[dict(team_side=s,status='VERIFIED_EXACT',minutes_reference_valid=True,pm_reference_valid=True,residual_seconds_violations=0,residual_pm_violations=0,game_seconds=2400,known_seconds=2400,ot_boundary_inferred_team_periods=0) for s in ('A','B')],
        'stints':stints,'possessions':pos,'possession_stints':seg,'possession_quality':pq,
        'possession_game_quality':[dict(status='REVIEW',reference_review=False,candidates=len(pos))],
        'possession_team_quality':[dict(team_side=s,candidates=sum(x['offense_team_side']==s for x in pos),technical_points=int(s=='A')) for s in ('A','B')],
    }
    frames={k:{1:pd.DataFrame(v)} for k,v in frames.items()}
    return teams,periods,4,{'A':set(A)|set(A2),'B':set(B)},frames,{'game_play_by_play_status_code':'VALID'}


def compute(args=None):
    rows,q=game_data(1,1,*(fixture() if args is None else args));return pd.DataFrame(rows),pd.DataFrame(q)


def row(df,players,org=10,period=1,opp=''):
    return df[(df.organisation_id==org)&(df.players==label(players))&(df.period_number==period)&(df.opponent_players==opp)].iloc[0]


class LineupTests(unittest.TestCase):
    def test_combinations(self):
        x=groups(A,B);self.assertEqual(len(x),27)
        self.assertEqual(len([r for r in x if r[0]==2]),10)
        self.assertEqual(common_lineup([A,A2]),(1,2,3,4))
        self.assertEqual(common_lineup([A,()]),())
    def test_canonical_identity(self):
        self.assertEqual(lineup('[5,4,3,2,1]',set(A)),A)
        with self.assertRaisesRegex(ValueError,'INVALID_LINEUP'):lineup('[1,1,2,3,4]',set(A))
        with self.assertRaisesRegex(ValueError,'ROSTER'):lineup('[1,2,3,4,7]',set(A))
    def test_substitution_full_and_terminal(self):
        df,q=compute();r=row(df,A2)
        self.assertEqual(r.full_off_possessions,0)
        self.assertEqual(r.terminal_off_possessions,1)
        self.assertEqual(r.terminal_off_points,2)
        r=row(df,(1,2,3,4));self.assertEqual(r.full_off_possessions,1);self.assertEqual(r.full_off_points,2)
        self.assertEqual(r.points_for,3);self.assertEqual(r.seconds,600)
        self.assertEqual(row(df,B,org=20).full_def_possessions,1)
    def test_stint_and_sample_scores_are_separate(self):
        df,q=compute();r=row(df,A);self.assertEqual(r.points_for,1);self.assertEqual(r.full_off_points,0)
        self.assertEqual(q.loc[q.team_side=='A','unallocated_score_for'].iloc[0],1)
        self.assertEqual(row(df,A2).full_def_points,2)
    def test_supported_excludes_review(self):
        df,q=compute();r=row(df,A2)
        self.assertEqual(r.full_def_possessions,1);self.assertEqual(r.supported_full_def_possessions,0)
        self.assertTrue(math.isnan(rates(pd.DataFrame([r])).supported_full_drtg.iloc[0]))
    def test_matchup_full_requires_both(self):
        df,q=compute();r=row(df,A2,opp=label(B));self.assertEqual(r.full_off_possessions,0);self.assertEqual(r.terminal_off_possessions,1)
    def test_missing_lineup_preserves_other_side(self):
        args=fixture();f=args[4]
        f['stints'][1].loc[0,'lineup_a']=None;f['possession_stints'][1].loc[0,'lineup_a']=None
        f['lineup_team_quality'][1].loc[0,['known_seconds','status']]=[2390,'PARTIAL']
        df,q=compute(args);self.assertEqual(row(df,(1,2,3,4)).full_off_possessions,0)
        self.assertEqual(row(df,B,org=20).full_def_possessions,1)
    def test_invalid_segment_no_leak(self):
        args=fixture();args[4]['possession_stints'][1].loc[1,'offense_points']=99
        df,q=compute(args);self.assertFalse(q.possession_eligible.any());self.assertEqual(df.full_off_possessions.sum(),0);self.assertEqual(row(df,A).points_for,1)
    def test_reference_review_keeps_stints(self):
        args=fixture();args[4]['possession_game_quality'][1].loc[0,'reference_review']=True
        df,q=compute(args);self.assertFalse(q.possession_eligible.any());self.assertGreater(df.seconds.sum(),0)
    def test_invalid_stint_scores(self):
        args=fixture();args[4]['stints'][1].loc[0,'points_a']=9
        with self.assertRaisesRegex(ValueError,'STINT_PERIOD_SCORE'):compute(args)
    def test_time_conservation_per_size(self):
        df,q=compute();g=df[(df.organisation_id==10)&(df.opponent_players=='')]
        self.assertEqual(g.groupby('size').seconds.sum().to_dict(),{2:24000,3:24000,4:12000,5:2400})
        self.assertEqual(g.groupby('size').points_for.sum().to_dict(),{2:30,3:30,4:15,5:3})
    def test_aggregate_weighted(self):
        df,_=compute();r=row(df,(1,2,3,4)).to_dict();r2=dict(r,game_id=2,full_off_points=8,full_off_possessions=9)
        totals=aggregate(pd.DataFrame([r,r2]),['competition_id','organisation_id','size','players']);self.assertEqual(totals.games.iloc[0],2);self.assertAlmostEqual(totals.full_ortg.iloc[0],100)
        self.assertTrue(filter_lineups(totals,method='full',min_off_possessions=11).empty)
    def test_zero_time_segment_is_not_ignored(self):
        args=fixture();f=args[4]
        for table in ('stints','possession_stints'):
            x=f[table][1];x.loc[x.stint_id==1,['end_elapsed','duration_seconds']]=[0,0]
            x.loc[x.stint_id==2,['start_elapsed','duration_seconds']]=[0,20]
        df,q=compute(args);self.assertEqual(row(df,A).seconds,0)
        self.assertEqual(row(df,A).points_for,1)
        self.assertEqual(row(df,A2).full_off_possessions,0)
        self.assertEqual(row(df,(1,2,3,4)).full_off_possessions,1)
    def test_missing_quality_is_not_pass(self):
        args=fixture();q=args[4]['possession_quality'][1]
        q['structural_fail']=q.structural_fail.astype('boolean');q.loc[0,'structural_fail']=pd.NA
        df,quality=compute(args);self.assertFalse(quality.possession_eligible.any())
    def test_overtime_duration(self):
        teams,periods,_,roster,f,schedule=fixture()
        periods.loc[(periods.period_number==1)&(periods.team_side=='A'),'points']=2
        periods=pd.concat([periods,pd.DataFrame([dict(period_number=5,team_side=s,points=int(s=='A')) for s in ('A','B')])],ignore_index=True)
        f['stints'][1].loc[0,'points_a']=0
        r=f['stints'][1].iloc[-1].to_dict();r.update(stint_id=7,period_number=5,start_elapsed=2400,end_elapsed=2700,duration_seconds=300,points_a=1)
        f['stints'][1]=pd.concat([f['stints'][1],pd.DataFrame([r])],ignore_index=True)
        r=f['possessions'][1].iloc[-1].to_dict();r.update(possession_id=6,period_number=5,start_elapsed=2400,end_elapsed=2700,duration_seconds=300)
        f['possessions'][1]=pd.concat([f['possessions'][1],pd.DataFrame([r])],ignore_index=True)
        r=f['possession_stints'][1].iloc[-1].to_dict();r.update(possession_id=6,stint_id=7,period_number=5,start_elapsed=2400,end_elapsed=2700,duration_seconds=300)
        f['possession_stints'][1]=pd.concat([f['possession_stints'][1],pd.DataFrame([r])],ignore_index=True)
        r=f['possession_quality'][1].iloc[-1].to_dict();r.update(possession_id=6,period_number=5)
        f['possession_quality'][1]=pd.concat([f['possession_quality'][1],pd.DataFrame([r])],ignore_index=True)
        f['game_manifest'][1].loc[0,['stints','possessions','segments']]=[7,6,7]
        f['lineup_game_quality'][1].loc[0,'game_seconds']=2700
        f['lineup_team_quality'][1][['game_seconds','known_seconds']]=2700
        f['possession_game_quality'][1].loc[0,'candidates']=6
        f['possession_team_quality'][1].loc[0,'candidates']=4
        df,q=compute((teams,periods,5,roster,f,schedule));self.assertTrue(q.possession_eligible.all())
        self.assertEqual(q.game_seconds.tolist(),[2700,2700]);self.assertEqual(row(df,A2,period=5).seconds,300)
    def test_cli_flags(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--lineups']).lineups)


if __name__=='__main__':unittest.main()
