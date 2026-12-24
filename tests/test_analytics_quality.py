import unittest
import pandas as pd
from analytics.quality import validate_box, validate_periods, assess_possessions


def fixture():
    schedule={'team_a_organisation_id':10,'team_b_organisation_id':20,'team_a_team_id':100,'team_b_team_id':200,
              'team_a_score':8,'team_b_score':4,'game_play_by_play_status_code':'VALID'}
    box=pd.DataFrame([dict(team_side=s,organisation_id=o,points=pts,score=pts,fg2_made=pts//2,fg3_made=0,ft_made=0,
                           fg_attempted=4,fg_made=pts//2,fg2_attempted=4,fg3_attempted=0,ft_attempted=0,
                           reb_offensive=0,reb_defensive=2,reb_total=2,turnovers=0)
                      for s,o,pts in [('A',10,8),('B',20,4)]])
    periods=pd.DataFrame([dict(team_side=s,organisation_id=o,period_number=i,points=pts) for i in range(1,5)
                          for s,o,pts in [('A',10,2),('B',20,1)]])
    p=pd.DataFrame([dict(possession_id=2*i+(s=='B')-1,period_number=i,offense_team_side=s,points=pts,
                         duration_seconds=300,start_reason='SHOT',confidence='SUPPORTED') for i in range(1,5)
                    for s,pts in [('A',2),('B',1)]])
    pq=p[['possession_id','period_number','offense_team_side','confidence']].assign(empty_tail=False,structural_fail=False,reference_review=False,conservative_candidate=True)
    e=pd.DataFrame([dict(period_number=i,event_index=i,points_a=2,points_b=1,point_allocation='POSSESSION') for i in range(1,5)])
    m=pd.DataFrame([dict(status='POSSESSION_ONLY',possession_status='STRUCTURAL_PASS',possessions=8)])
    q=pd.DataFrame([dict(status='STRUCTURAL_PASS',candidates=8)])
    snapshot={k:{1:v} for k,v in [('game_manifest',m),('possessions',p),('possession_quality',pq),('possession_game_quality',q),('event_possessions',e)]}
    return schedule,box,periods,snapshot

class QualityTests(unittest.TestCase):
    def test_box_pair(self):
        s,b,p,_=fixture();teams=validate_box(b,s)
        self.assertEqual(validate_periods(p,teams),4)
        b.loc[0,'organisation_id']=20
        with self.assertRaisesRegex(ValueError,'TEAM_MISMATCH'):validate_box(b,s)

    def test_overtime(self):
        s,b,p,_=fixture();teams=validate_box(b,s)
        p.loc[p.team_side.eq('A'),'points']=[1,1,1,1]
        p=pd.concat([p,pd.DataFrame([dict(team_side='A',organisation_id=10,period_number=5,points=4),dict(team_side='B',organisation_id=20,period_number=5,points=0)])])
        self.assertEqual(validate_periods(p,teams),5)
        p.loc[(p.team_side=='A')&(p.period_number==4),'points']=2
        p.loc[(p.team_side=='A')&(p.period_number==5),'points']=3
        self.assertIsNone(validate_periods(p,teams))

    def test_possession_only_is_eligible(self):
        s,b,p,snap=fixture();q=assess_possessions(snap,1,validate_box(b,s),p,4,s)
        self.assertTrue(q['possession_eligible']);self.assertEqual(q['counts'],{'A':4,'B':4})

    def test_review_not_strict_and_keeps_denominator(self):
        s,b,p,snap=fixture()
        snap['game_manifest'][1].loc[0,'possession_status']='REVIEW'
        snap['possession_game_quality'][1].loc[0,'status']='REVIEW'
        snap['possessions'][1].loc[0,'confidence']='REVIEW'
        snap['possession_quality'][1].loc[0,'confidence']='REVIEW'
        q=assess_possessions(snap,1,validate_box(b,s),p,4,s)
        self.assertFalse(q['possession_eligible']);self.assertTrue(q['possession_reference_checked']);self.assertEqual(q['counts'],{'A':4,'B':4})

    def test_reference_review_only_diagnostic(self):
        s,b,p,snap=fixture()
        snap['game_manifest'][1].loc[0,'possession_status']='REVIEW_REFERENCE'
        snap['possession_game_quality'][1].loc[0,'status']='REVIEW_REFERENCE'
        q=assess_possessions(snap,1,validate_box(b,s),p,4,s)
        self.assertFalse(q['possession_reference_checked']);self.assertEqual(q['counts'],{'A':4,'B':4})

    def test_period_score_mismatch_rejected(self):
        s,b,p,snap=fixture();snap['event_possessions'][1].loc[0,'points_a']=1
        q=assess_possessions(snap,1,validate_box(b,s),p,4,s)
        self.assertFalse(q['possession_eligible']);self.assertEqual(q['counts'],{})

    def test_technical_points(self):
        s,b,p,snap=fixture()
        snap['possessions'][1].loc[0,'points']=1
        e=snap['event_possessions'][1];e.loc[0,'points_a']=1
        snap['event_possessions'][1]=pd.concat([e,pd.DataFrame([dict(period_number=1,event_index=99,points_a=1,points_b=0,point_allocation='TECHNICAL')])],ignore_index=True)
        q=assess_possessions(snap,1,validate_box(b,s),p,4,s)
        self.assertTrue(q['possession_eligible'])

    def test_empty_tail_retained_but_not_strict(self):
        s,b,p,snap=fixture()
        x=snap['possessions'][1].iloc[0].copy()
        x['possession_id']=99;x['start_reason']='EXPECTED_TAIL';x['points']=0;x['confidence']='REVIEW'
        snap['possessions'][1]=pd.concat([snap['possessions'][1],x.to_frame().T],ignore_index=True)
        qx=snap['possession_quality'][1].iloc[0].copy()
        qx['possession_id']=99;qx['empty_tail']=True;qx['confidence']='REVIEW';qx['conservative_candidate']=False
        snap['possession_quality'][1]=pd.concat([snap['possession_quality'][1],qx.to_frame().T],ignore_index=True)
        snap['game_manifest'][1].loc[0,['possession_status','possessions']]=['REVIEW',9]
        snap['possession_game_quality'][1].loc[0,['status','candidates']]=['REVIEW',9]
        r=assess_possessions(snap,1,validate_box(b,s),p,4,s)
        self.assertEqual(r['counts']['A'],5);self.assertEqual(r['without_tails']['A'],4)
        self.assertFalse(r['possession_eligible'])

    def test_quality_side_mismatch(self):
        s,b,p,snap=fixture()
        snap['possession_quality'][1].loc[0,'offense_team_side']='B'
        r=assess_possessions(snap,1,validate_box(b,s),p,4,s)
        self.assertEqual(r['counts'],{})
