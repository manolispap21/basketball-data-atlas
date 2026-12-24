import unittest
from tests.test_substitutions import events
from tests.test_lineups import event, box
from reconstruction.stints import build_stints, player_totals


def inputs(*specs):
    p=events(specs)
    a=b=0
    sa=[];sb=[];made=[]
    for r in p.itertuples(index=False):
        n={'P2':2,'P3':3,'FT':1}.get(r.action_code,0)
        a+=n if r.team_side=='A' else 0
        b+=n if r.team_side=='B' else 0
        sa.append(a);sb.append(b);made.append(True if n else None)
    p['running_score_a']=sa;p['running_score_b']=sb;p['made_effective']=made
    roster=box().assign(first_name='X',last_name='Y',seconds_played=0,plus_minus=0)
    return p,roster


class StintTests(unittest.TestCase):
    def run_specs(self,*specs):
        p,b=inputs(*specs)
        s,d=build_stints(p,b)
        return s,d,player_totals(s,b)

    def test_scoring_and_minutes(self):
        s,d,a=self.run_specs(event(),event('P2','A',1,c=400),event('SUBST','A',6,1,'IN',c=300),event('P3','A',6,c=200),event('P2','B',11,c=100),event('ENDP',c=0))
        self.assertEqual(s.duration_seconds.tolist(),[300,300])
        self.assertEqual(s.plus_minus_a.tolist(),[2,1])
        self.assertEqual(a.set_index('player_id').loc[1,'known_plus_minus'],2)
        self.assertEqual(a.set_index('player_id').loc[6,'known_seconds'],300)
        self.assertEqual(a.loc[a.team_side.eq('A'),'known_seconds'].sum(),3000)

    def test_same_clock_free_throw(self):
        s,_,a=self.run_specs(event(),event('SUBST','A',6,1,'IN',c=300),event('FT','B',11,c=300),event('SUBST','A',1,6,'IN',c=300),event('ENDP',c=0))
        self.assertEqual(s.duration_seconds.tolist(),[300,0,300])
        self.assertEqual(a.set_index('player_id').loc[6,'known_plus_minus'],-1)

    def test_atomic_separate(self):
        s,_,_=self.run_specs(event(),event('SUBST','A',1,d='OUT',c=300),event('SUBST','A',2,d='OUT',c=300),event('SUBST','A',6,d='IN',c=300),event('SUBST','A',7,d='IN',c=300),event('ENDP',c=0))
        self.assertEqual(len(s),2)
        self.assertEqual(s.iloc[1].lineup_a,(3,4,5,6,7))
        self.assertEqual(s.iloc[0].last_event_index,5)

    def test_partial_side(self):
        s,_,a=self.run_specs(event(),event('P2','A',6,c=500),event('ENDP',c=0))
        self.assertTrue(s.lineup_a.isna().all())
        self.assertTrue(a.loc[a.team_side.eq('A'),'reconstructed_seconds'].isna().all())
        self.assertTrue(a.loc[a.team_side.eq('B'),'complete'].all())
        self.assertEqual(a.set_index('player_id').loc[11,'known_plus_minus'],-2)

    def test_clock_reversal_and_tail(self):
        s,d,_=self.run_specs(event(),event('TIMO',c=200),event('SUBST','A',6,1,'IN',c=202),event('P2','A',6,c=10))
        self.assertEqual(s.duration_seconds.tolist(),[400,200])
        self.assertEqual(d.clock_reversals.tolist(),[1])
        self.assertEqual(d.unobserved_tail_seconds.tolist(),[10])
        self.assertFalse(d.end_marker.iloc[0])

    def test_overtime(self):
        specs=[event(),event('ENDP',c=0)]
        for q in range(2,6):
            specs.extend([event(q=q,c=600 if q<5 else 300),event('ENDP',q=q,c=0)])
        s,d,_=self.run_specs(*specs)
        self.assertEqual(s.duration_seconds.sum(),2700)
        self.assertEqual(d.duration_seconds.tolist(),[600,600,600,600,300])

    def test_bad_score(self):
        p,b=inputs(event(),event('P2','A',1,c=500))
        p.loc[1,'running_score_a']=3
        with self.assertRaises(ValueError):build_stints(p,b)

    def test_empty(self):
        p,b=inputs(event())
        s,d=build_stints(p.iloc[:0],b)
        self.assertTrue(s.empty and d.empty)

if __name__=='__main__':unittest.main()
