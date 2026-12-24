import unittest
import pandas as pd
from tests.test_stints import inputs
from tests.test_lineups import event
from reconstruction.possession_lineups import reconstruct_possession_lineups, integrate_possession_lineups
from reconstruction.possessions import reconstruct_possessions
from reconstruction.stints import build_stints


def make(*specs, descriptions=None, misses=()):
    p,b=inputs(*specs)
    p['description']=None
    for i,d in (descriptions or {}).items():p.loc[i-1,'description']=d
    for i in misses:p.loc[i-1,'made_effective']=False
    for side in ('A','B'):
        p['running_score_'+side.lower()]=[({'P2':2,'P3':3,'FT':1}.get(r.action_code,0) if r.team_side==side and r.made_effective else 0) for r in p.itertuples(index=False)]
        p['running_score_'+side.lower()]=p['running_score_'+side.lower()].cumsum()
    return p,b

class IntegrationTests(unittest.TestCase):
    def test_single(self):
        p,b=make(event(),event('P2','A',1,c=540),event('ENDP',c=0))
        s,e,c=reconstruct_possession_lineups(p,b)
        self.assertEqual(s.offense_points.sum(),2)
        self.assertEqual(s[s.possession_id.eq(1)].terminal_event_link.sum(),1)
        self.assertEqual(len(e),len(p))

    def test_change_during_possession(self):
        p,b=make(event(),event('P2','A',1,c=540),event('REB','A',2,c=539),event('SUBST','A',6,1,'IN',c=530),event('P3','A',6,c=520),event('ENDP',c=0),misses=(2,))
        s,e,c=reconstruct_possession_lineups(p,b);x=s[s.possession_id.eq(1)]
        self.assertEqual(x.duration_seconds.tolist(),[70,10]);self.assertEqual(x.offense_points.tolist(),[0,3]);self.assertAlmostEqual(x.time_share.sum(),1)
        self.assertEqual(x.offensive_rebounds.sum(),1)

    def test_free_throws_same_clock(self):
        p,b=make(event(),event('FOUL','B',11,c=540),event('FT','A',2,c=540),event('SUBST','A',6,1,'IN',c=540),event('FT','A',2,c=540),event('ENDP',c=0),descriptions={2:'Personal foul; 2 free throws awarded',3:'1st of 2 free throws made',5:'2nd of 2 free throws made'})
        s,e,c=reconstruct_possession_lineups(p,b);x=s[s.possession_id.eq(1)]
        self.assertEqual(x.offense_points.tolist(),[1,1]);self.assertEqual(x.duration_seconds.tolist(),[60,0]);self.assertEqual(x.terminal_event_link.tolist(),[False,True]);self.assertEqual(x.time_share.tolist(),[1,0])

    def test_technical(self):
        p,b=make(event(),event('CFOUL','A',c=540),event('FT','B',11,c=540),event('P2','A',1,c=530),event('ENDP',c=0),descriptions={2:'Coach technical foul',3:'1st free throw made'})
        s,e,c=reconstruct_possession_lineups(p,b)
        self.assertEqual(s.offense_points.sum(),2);t=e[e.point_allocation.eq('TECHNICAL')];self.assertEqual(t.points_b.sum(),1);self.assertTrue(t.possession_id.isna().all())

    def test_partial(self):
        p,b=make(event(),event('P2','A',6,c=540),event('ENDP',c=0))
        s,e,c=reconstruct_possession_lineups(p,b);self.assertFalse(c.both_known_all_segments.any());self.assertEqual(c.both_known_points.sum(),0);self.assertEqual(s.offense_points.sum(),2)
        self.assertTrue(s.lineup_b.notna().all())

    def test_zero_duration(self):
        p,b=make(event(),event('P2','A',1,c=600),event('P2','B',11,c=600),event('ENDP',c=0))
        s,e,c=reconstruct_possession_lineups(p,b);x=s[s.possession_id.isin([1,2])];self.assertTrue(x.time_share.isna().all());self.assertEqual(x.terminal_event_link.sum(),2);self.assertEqual(x.offense_points.sum(),4)

    def test_implicit_boundary_no_terminal_credit(self):
        p,b=make(event(),event('P2','A',1,c=540),event('P2','B',11,c=530),event('ENDP',c=0),misses=(2,))
        s,e,c=reconstruct_possession_lineups(p,b);self.assertTrue(pd.isna(c.iloc[0].terminal_stint_id));self.assertFalse(s[s.possession_id.eq(1)].terminal_event_link.any())

    def test_atomic_substitution_accounting(self):
        p,b=make(event(),event('SUBST','A',1,d='OUT',c=540),event('SUBST','A',6,d='IN',c=540),event('P2','A',6,c=540),event('ENDP',c=0))
        s,e,c=reconstruct_possession_lineups(p,b);self.assertEqual(e.stint_id.iloc[:4].tolist(),[1,1,1,2]);self.assertEqual(s.offense_points.sum(),2)

    def test_invalid_stint_points(self):
        p,b=make(event(),event('P2','A',1,c=540),event('ENDP',c=0));a,e,_=reconstruct_possessions(p);s,_=build_stints(p,b);s.loc[0,'points_a']+=1
        with self.assertRaises(ValueError):integrate_possession_lineups(a,e,s)

    def test_empty(self):
        p,b=make(event());self.assertTrue(all(x.empty for x in reconstruct_possession_lineups(p.iloc[:0],b)))

    def test_overtime(self):
        specs=[]
        for q in range(1,6):specs.extend([event(q=q,c=600 if q<=4 else 300),event('P2','A',1,q=q,c=10),event('ENDP',q=q,c=0)])
        p,b=make(*specs);s,e,c=reconstruct_possession_lineups(p,b);self.assertEqual(e.elapsed_seconds.max(),2700);self.assertEqual(s.offense_points.sum(),10)
        self.assertEqual(c.duration_seconds.sum(),s.duration_seconds.sum())

if __name__=='__main__':unittest.main()
