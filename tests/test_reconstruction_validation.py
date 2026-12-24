import unittest
import pandas as pd
from tests.test_stints import inputs
from tests.test_lineups import event
from reconstruction.validation import validate_game


def fixture(ot=0):
    specs=[]
    qrows=[]
    for q in range(1,5+ot):
        specs.append(event(q=q,c=600 if q<=4 else 300))
        for side, ids in [('A',range(1,6)),('B',range(11,16))]:
            specs.extend(event('P2',side,i,q=q,c=100) for i in ids)
            points=10
            if ot and q==4+ot and side=='A':
                specs.append(event('P2','A',1,q=q,c=50));points+=2
            qrows.append(dict(period_number=q,team_side=side,points=points))
        specs.append(event('ENDP',q=q,c=0))
    p,b=inputs(*specs)
    b['seconds_played']=b.is_starter.astype(int)*(2400+300*ot)
    b['plus_minus']=b.is_starter.astype(int)*b.team_side.map({'A':2 if ot else 0,'B':-2 if ot else 0})
    t=pd.DataFrame([{'team_side':'A','score':(4+ot)*10+(2 if ot else 0)}, {'team_side':'B','score':(4+ot)*10}])
    meta=dict(statusCode='VALID',isLive=False,gameStatisticStatusCode='VALID',gamePlayByPlayStatusCode='VALID',gameResultStatusCode='VALID',currentPeriod=f'OT{ot}' if ot else 'Q4',teamAScore=int(t.score.iloc[0]),teamBScore=int(t.score.iloc[1]))
    # Avoid an artificial reference with all positive times exactly whole minutes.
    # A legitimate zero-second substitution doesn't create positive seconds.
    # Add a two-second stint at end Q1 for A (6 replaces 1); Q2 actors restore 1.
    idx=p.index[(p.period_number==1)&(p.action_code=='ENDP')][0]
    extra=p.iloc[idx].copy();extra.update({'action_code':'SUBST','team_side':'A','player_id':6,'player2_id':1,'sub_direction':'IN','clock_seconds':2});
    p=pd.concat([p.iloc[:idx],pd.DataFrame([extra]),p.iloc[idx:]],ignore_index=True);p['event_index']=range(1,len(p)+1)
    b.loc[b.player_id.eq(1),'seconds_played']-=2;b.loc[b.player_id.eq(6),'seconds_played']=2
    idx=p.index[(p.period_number==1)&(p.action_code=='ENDP')][0]
    extra=p.iloc[idx].copy();extra.update({'action_code':'SUBST','team_side':'B','player_id':16,'player2_id':11,'sub_direction':'IN','clock_seconds':2});
    p=pd.concat([p.iloc[:idx],pd.DataFrame([extra]),p.iloc[idx:]],ignore_index=True);p['event_index']=range(1,len(p)+1)
    b.loc[b.player_id.eq(11),'seconds_played']-=2;b.loc[b.player_id.eq(16),'seconds_played']=2
    return p,b,t,pd.DataFrame(qrows),meta


class ValidationTests(unittest.TestCase):
    def test_exact(self):
        g,t,p,u=validate_game(*fixture());self.assertEqual(g['status'],'VERIFIED_EXACT');self.assertEqual(len(u),0)

    def test_tolerance(self):
        p,b,t,q,m=fixture();b.loc[b.player_id.eq(1),'seconds_played']-=1;b.loc[b.player_id.eq(6),'seconds_played']+=1
        self.assertEqual(validate_game(p,b,t,q,m)[0]['status'],'VERIFIED_TOLERANCE')
        self.assertEqual(validate_game(p,b,t,q,m,0)[0]['status'],'FAIL')

    def test_minutes_mismatch(self):
        p,b,t,q,m=fixture();b.loc[b.player_id.eq(1),'seconds_played']-=10;b.loc[b.player_id.eq(6),'seconds_played']+=10
        self.assertEqual(validate_game(p,b,t,q,m)[0]['status'],'FAIL')

    def test_pm_mismatch(self):
        p,b,t,q,m=fixture();b.loc[b.player_id.eq(1),'plus_minus']=1;b.loc[b.player_id.eq(2),'plus_minus']=-1
        self.assertEqual(validate_game(p,b,t,q,m)[0]['status'],'FAIL')

    def test_missing_reference(self):
        p,b,t,q,m=fixture();b.loc[b.player_id.eq(1),'plus_minus']=None
        self.assertEqual(validate_game(p,b,t,q,m)[0]['status'],'REVIEW_REFERENCE')

    def test_coarse_reference(self):
        p,b,t,q,m=fixture();b.loc[b.team_side.eq('A'),'seconds_played']=b.loc[b.team_side.eq('A'),'is_starter'].astype(int)*2400
        self.assertEqual(validate_game(p,b,t,q,m)[0]['status'],'REVIEW_REFERENCE')

    def test_missing_metadata(self):
        p,b,t,q,m=fixture();self.assertEqual(validate_game(p,b,t,q)[0]['status'],'REVIEW_REFERENCE')

    def test_metadata_disagrees(self):
        p,b,t,q,m=fixture();m['currentPeriod']='OT1'
        with self.assertRaises(ValueError):validate_game(p,b,t,q,m)

    def test_empty_pbp(self):
        p,b,t,q,m=fixture();self.assertEqual(validate_game(p.iloc[:0],b,t,q,m)[0]['status'],'SKIP')

    def test_partial(self):
        p,b,t,q,m=fixture();idx=p.index[(p.period_number==1)&(p.action_code=='P2')&(p.player_id==1)][0];p.loc[idx,'player_id']=7
        g,ts,ps,u=validate_game(p,b,t,q,m);self.assertEqual(g['status'],'PARTIAL');self.assertEqual(len(u),1);self.assertEqual(ts[0]['residual_seconds_violations'],0)

    def test_overtime(self):
        for ot in (1,2,3):
            g,t,p,u=validate_game(*fixture(ot));self.assertEqual(g['status'],'VERIFIED_EXACT');self.assertEqual(g['game_seconds'],2400+ot*300);self.assertEqual(g['overtime_periods'],ot)

    def test_duplicate_period_score(self):
        p,b,t,q,m=fixture();q=pd.concat([q,q.iloc[:1]])
        with self.assertRaises(ValueError):validate_game(p,b,t,q,m)

if __name__=='__main__':unittest.main()
