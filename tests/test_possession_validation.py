import unittest
import pandas as pd
from tests.test_possessions import game,e
from reconstruction.possessions import reconstruct_possessions
from reconstruction.possession_validation import validate_possessions


def reference_points(frame):
    """Count made shots without arithmetic on inferred pandas dtypes."""
    made = frame.made_effective.eq(True).fillna(False)
    return sum(value * int((frame.action_code.eq(code) & made).sum())
               for code, value in (("P2", 2), ("P3", 3), ("FT", 1)))


def fixture(*events):
    p=game(*events); a,b,c=reconstruct_possessions(p)
    box=[]; periods=[]
    for side in ('A','B'):
        q=p[p.team_side.eq(side)]; shots=q.action_code.isin(['P2','P3']); ft=q.action_code.eq('FT'); made=q.made_effective.eq(True)
        pts=reference_points(q)
        box.append(dict(team_side=side,points=pts,fg_attempted=int(shots.sum()),fg_made=int((shots&made).sum()),ft_attempted=int(ft.sum()),ft_made=int((ft&made).sum()),turnovers=int(q.action_code.isin(['TO','TTO']).sum()),reb_offensive=0))
        for period in p.period_number.unique():
            v=q[q.period_number.eq(period)]; periods.append(dict(period_number=period,team_side=side,points=reference_points(v)))
    return p,a,b,c,pd.DataFrame(box),pd.DataFrame(periods),{'gamePlayByPlayStatusCode':'VALID'}


def simple():return fixture(e('JB','A',600,'Jump ball won'),e('P2','A',540,made=True),e('P3','B',0,made=True),e('ENDP',clock=0))


class PossessionValidationTests(unittest.TestCase):
    def test_exact(self):
        g,t,r,z=validate_possessions(*simple());self.assertEqual(g['status'],'STRUCTURAL_PASS');self.assertTrue(all(x['conservative_candidate'] for x in z))
    def test_score_failure(self):
        x=list(simple());x[4].loc[0,'points']=3;g,*_=validate_possessions(*x);self.assertEqual(g['status'],'FAIL');self.assertIn('GAME_SCORE:A',g['detail'])
    def test_reference_turnover(self):
        x=list(simple());x[4].loc[0,'turnovers']=1;g,t,r,z=validate_possessions(*x);self.assertEqual(g['status'],'REVIEW_REFERENCE');self.assertFalse(any(v['conservative_candidate'] for v in z))
    def test_unlinked_period_context(self):
        x=list(simple());x[3]=pd.DataFrame([dict(period_number=1,event_index=1,possession_id=None,issue='UNKNOWN_JUMP_BALL_WINNER')]);g,t,r,z=validate_possessions(*x);self.assertEqual(g['status'],'REVIEW');self.assertTrue(all(v['unlinked_period_issue'] for v in z));self.assertFalse(any(v['conservative_candidate'] for v in z))
    def test_metadata(self):
        x=list(simple());x[-1]={'gamePlayByPlayStatusCode':'EMPTY'};g,*_=validate_possessions(*x);self.assertEqual(g['status'],'REVIEW_REFERENCE')
    def test_terminal_corruption(self):
        x=list(simple());x[1].loc[0,'end_boundary_event_index']=1;g,*_=validate_possessions(*x);self.assertEqual(g['status'],'FAIL');self.assertIn('TERMINAL_EVIDENCE:1',g['detail'])
    def test_event_corruption(self):
        x=list(simple());x[2].loc[1,'points_a']=0;g,*_=validate_possessions(*x);self.assertEqual(g['status'],'FAIL');self.assertIn('POINT_DELTA:2',g['detail'])
    def test_tail_sensitivity(self):
        x=fixture(e('JB','A',600,'Jump ball won'),e('P2','A',1,made=True),e('ENDP',clock=0));g,t,r,z=validate_possessions(*x);self.assertEqual(g['status'],'REVIEW');self.assertEqual(t[1]['empty_tails'],1);self.assertIsNone(t[1]['ppp_excluding_tails'])
    def test_duplicate_reference(self):
        x=list(simple());x[5]=pd.concat([x[5],x[5].iloc[:1]],ignore_index=True);g,*_=validate_possessions(*x);self.assertEqual(g['status'],'REVIEW_REFERENCE')
    def test_alternation_alert(self):
        x=fixture(e('JB','A',600,'Jump ball won'),e('P2','A',540,made=True),e('P2','A',530,made=True),e('P2','A',0,made=True),e('ENDP',clock=0));g,t,r,z=validate_possessions(*x);self.assertTrue(r[0]['alternation_alert']);self.assertEqual(r[0]['side_difference'],3)

if __name__=='__main__':unittest.main()
