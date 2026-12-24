import unittest
import pandas as pd
from tests.test_substitutions import events
from reconstruction.lineups import reconstruct_lineups


def box():
    return pd.DataFrame([dict(game_id=1,competition_id=2,team_side=s,player_id=i,is_starter=i in starters)
                         for s,ids,starters in [('A',range(1,8),range(1,6)),('B',range(11,18),range(11,16))] for i in ids])


def event(code='STARTP',side=None,p=None,p2=None,d=None,q=1,c=600):
    return (code,side,p,p2,d,q,c)


class LineupTests(unittest.TestCase):
    def run_specs(self,*specs):
        return reconstruct_lineups(events(specs),box())

    def test_paired_and_scoring_state(self):
        r,f=self.run_specs(event(),event('SUBST','A',6,1,'IN',c=300),event('P2','A',6,c=300))
        self.assertEqual(r[0].status,'STARTERS')
        self.assertEqual(f.iloc[1].lineup_a_before,(1,2,3,4,5))
        self.assertEqual(f.iloc[1].lineup_a_after,(2,3,4,5,6))
        self.assertEqual(f.iloc[2].lineup_a_before,(2,3,4,5,6))

    def test_atomic_separate(self):
        r,f=self.run_specs(event('SUBST','A',1,d='OUT',c=300),event('SUBST','A',2,d='OUT',c=300),event('SUBST','A',6,d='IN',c=300),event('SUBST','A',7,d='IN',c=300))
        self.assertIsNone(f.iloc[0].lineup_a_after)
        self.assertIsNone(f.iloc[1].lineup_a_before)
        self.assertEqual(f.iloc[3].lineup_a_after,(3,4,5,6,7))
        self.assertEqual(f.iloc[1].lineup_b_after,(11,12,13,14,15))

    def test_boundary_inference(self):
        spec=[event(),event('SUBST','A',1,6,'IN',q=2),event(q=2)]
        spec += [event('P2','A',p,q=2,c=590) for p in (1,2,3,4,5)]
        r,f=self.run_specs(*spec)
        self.assertEqual(r[2].status,'INFERRED')
        self.assertEqual(r[2].initial,(2,3,4,5,6))
        self.assertTrue(r[2].boundary_changed)
        self.assertEqual(f.iloc[2].lineup_a_after,(1,2,3,4,5))

    def test_ambiguous_even_if_carry_possible(self):
        r,f=self.run_specs(event(),event(q=2),event('P2','A',1,q=2,c=590))
        self.assertEqual(r[2].status,'AMBIGUOUS')
        self.assertGreater(r[2].actor_candidates,1)
        self.assertIsNone(f.iloc[-1].lineup_a_after)

    def test_matched_assist_resolves_ambiguity(self):
        p=events([event(),event(q=2)]+[event('P2','A',i,q=2,c=500) for i in (1,2,3,4)]+[event('ASS','A',5,q=2,c=500)])
        p['made_effective']=p.action_code.eq('P2')
        r,_=reconstruct_lineups(p,box())
        self.assertEqual(r[2].status,'INFERRED')
        self.assertEqual(r[2].inference_method,'MATCHED_ASSIST')
        self.assertEqual(r[2].initial,(1,2,3,4,5))
        self.assertEqual(r[2].actor_candidates,3)

    def test_unmatched_assist_keeps_ambiguity(self):
        p=events([event(),event(q=2)]+[event('P2','A',i,q=2,c=500) for i in (1,2,3,4)]+[event('ASS','A',5,q=2,c=499)])
        p['made_effective']=p.action_code.eq('P2')
        r,_=reconstruct_lineups(p,box())
        self.assertEqual(r[2].status,'AMBIGUOUS')

    def test_actor_conflict_does_not_invent_change(self):
        r,f=self.run_specs(event('P2','A',6,c=590))
        self.assertEqual(r[0].status,'ACTOR_CONFLICT')
        self.assertEqual(r[0].conflict_event_indices,(1,))
        self.assertIsNone(f.iloc[0].lineup_a_after)
        self.assertEqual(r[1].status,'STARTERS')

    def test_duplicate_change_and_recovery(self):
        spec=[event('SUBST','A',6,1,'IN',c=300),event('SUBST','A',6,1,'IN',c=200),event(q=2)]
        spec += [event('REB','A',p,q=2,c=500) for p in (1,2,3,4,5)]
        r,f=self.run_specs(*spec)
        self.assertEqual(r[0].status,'NO_TRANSITION_SOLUTION')
        self.assertEqual(r[2].status,'INFERRED')
        self.assertIsNone(r[2].previous_end)
        self.assertEqual(f.iloc[-1].lineup_a_after,(1,2,3,4,5))

    def test_continuity_overtime_reverse_clock(self):
        spec=[event()]
        for q in range(2,6):
            spec += [event(q=q,c=300 if q==5 else 600)]
            spec += [event('P2','A',p,q=q,c=200) for p in range(1,6)]
        spec += [event('P2','A',1,q=5,c=201)]
        r,f=self.run_specs(*spec)
        self.assertEqual(r[8].status,'CONTINUITY')
        self.assertEqual(f.iloc[-2:].clock_seconds.tolist(),[200,201])

    def ot_fixture(self, actors=(1,2,3,4), previous=(1,2,3,4,5)):
        spec=[event()]
        for q in range(2,5):
            spec += [event(q=q)]
            spec += [event('REB','A',p,q=q,c=500) for p in previous]
        spec += [event(q=5,c=300)]
        spec += [event('REB','A',p,q=5,c=200) for p in actors]
        return spec

    def test_ot_unique_carry(self):
        r,f=self.run_specs(*self.ot_fixture())
        self.assertEqual(r[8].status,'INFERRED')
        self.assertEqual(r[8].inference_method,'OT_MIN_BOUNDARY_CHANGE')
        self.assertEqual(r[8].initial,(1,2,3,4,5))
        self.assertEqual(r[8].actor_candidates,3)
        self.assertEqual(f.iloc[-1].inference_method_a,'OT_MIN_BOUNDARY_CHANGE')

    def test_ot_tie_abstains_then_strict_solution(self):
        r,_=self.run_specs(*self.ot_fixture(actors=(1,2,3,6)))
        # Two candidates preserve four previous players, so abstain.
        self.assertEqual(r[8].status,'AMBIGUOUS')
        spec=self.ot_fixture(actors=(1,2,3,6))
        spec += [event('SUBST','A',4,7,'OUT',q=5,c=100)]
        # 4 must be on court before the substitution, giving a unique strict solution.
        r,_=self.run_specs(*spec)
        self.assertEqual(r[8].initial,(1,2,3,4,6))
        self.assertIsNone(r[8].inference_method)

    def test_ot_one_replacement_heuristic(self):
        # Previous reference contains 4 and 5, but 4 enters later and cannot be initial.
        spec=self.ot_fixture(actors=(1,2,3,6))
        spec += [event('SUBST','A',4,6,'IN',q=5,c=100)]
        r,_=self.run_specs(*spec)
        self.assertEqual(r[8].initial,(1,2,3,5,6))
        self.assertEqual(r[8].inference_method,'OT_MIN_BOUNDARY_CHANGE')
        self.assertTrue(r[8].boundary_changed)

    def test_ot_multiple_unknown_slots(self):
        r,_=self.run_specs(*self.ot_fixture(actors=(1,2,3)))
        self.assertEqual(r[8].status,'AMBIGUOUS')

    def test_ot_strict_mode(self):
        r,_=reconstruct_lineups(events(self.ot_fixture()),box(),allow_ot_inference=False)
        self.assertEqual(r[8].status,'AMBIGUOUS')

    def test_ot_no_heuristic_chain(self):
        spec=self.ot_fixture()+[event(q=6,c=300)]
        spec += [event('REB','A',p,q=6,c=200) for p in (1,2,3,4)]
        r,_=self.run_specs(*spec)
        self.assertEqual(r[8].inference_method,'OT_MIN_BOUNDARY_CHANGE')
        self.assertEqual(r[10].status,'AMBIGUOUS')

    def test_ot_assist_conflict_abstains(self):
        spec=self.ot_fixture()+[event('P2','A',1,q=5,c=100),event('ASS','A',99,q=5,c=100)]
        p=events(spec);p['made_effective']=p.action_code.eq('P2')
        r,_=reconstruct_lineups(p,box())
        self.assertEqual(r[8].status,'AMBIGUOUS')

    def test_empty(self):
        r,f=reconstruct_lineups(events([event()]).iloc[:0],box())
        self.assertEqual(r,[])
        self.assertTrue(f.empty)

    def test_invalid_period_order(self):
        with self.assertRaises(ValueError):
            self.run_specs(event(),event(q=2),event())

    def test_bad_roster(self):
        with self.assertRaises(ValueError):
            self.run_specs(event('SUBST','A',99,1,'IN',c=300))

if __name__=='__main__': unittest.main()
