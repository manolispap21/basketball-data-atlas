import json
import unittest
import pandas as pd
from reconstruction.free_throws import normalize_free_throws, numbering, COLUMNS


def frame(*events):
    rows=[]
    for i,(code,side,player,desc,made,*extra) in enumerate(events,1):
        rows.append(dict(competition_id=1,game_id=2,period_number=extra[1] if len(extra)>1 else 1,
                         clock_seconds=extra[0] if extra else 300,event_index=i,action_code=code,
                         team_side=side,player_id=player,description=desc,made_effective=made))
    return pd.DataFrame(rows,columns=['competition_id','game_id','period_number','clock_seconds','event_index','action_code','team_side','player_id','description','made_effective'])


def ft(desc,made=True,*extra): return ('FT','A',1,desc,made,*extra)
def foul(desc): return ('FOUL','B',2,desc,None)
def action(code,side='A',player=1,desc=None,made=None): return (code,side,player,desc,made)


class FreeThrowTests(unittest.TestCase):
    def test_numbering(self):
        self.assertEqual(numbering('2nd of 3 free throws made'),(2,3))
        self.assertEqual(numbering('Free throw missed 1 of 2'),(1,2))
        self.assertEqual(numbering('1st free throw made'),(1,None))
        self.assertEqual(numbering(None),(None,None))
    def test_empty(self):
        self.assertEqual(list(normalize_free_throws(frame()).columns),COLUMNS)
    def test_ordinary(self):
        x=normalize_free_throws(frame(foul('Personal foul, 2 free throws awarded'),ft('1st of 2 free throws made'),ft('2nd of 2 free throws missed',False))).iloc[0]
        self.assertEqual((x.attempts,x.made,x.last_made,x.penalty_type,x.numbering_status),(2,1,False,'ORDINARY','EXPLICIT_COMPLETE'))
    def test_admin_between_attempts(self):
        x=normalize_free_throws(frame(ft('1st of 2 free throws made'),action('ASS'),action('SUBST'),ft('2nd of 2 free throws made')))
        self.assertEqual(len(x),1);self.assertEqual(json.loads(x.iloc[0].source_event_indices),[1,4])
    def test_restart_same_clock(self):
        x=normalize_free_throws(frame(ft('1st of 1 free throw made'),ft('1st of 1 free throw made')))
        self.assertEqual(len(x),2)
    def test_clock_split(self):
        x=normalize_free_throws(frame(ft('1st of 2 free throws made',True,300),ft('2nd of 2 free throws made',True,299)))
        self.assertEqual(x.numbering_status.tolist(),['INCOMPLETE_OR_CONFLICT']*2)
    def test_live_event_split(self):
        x=normalize_free_throws(frame(ft(None),action('REB'),ft(None)))
        self.assertEqual(len(x),2)
    def test_context_only(self):
        x=normalize_free_throws(frame(foul(None),ft(None),ft(None))).iloc[0]
        self.assertEqual((x.attempts,x.numbering_status,x.penalty_type),(2,'CONTEXT_ONLY','UNKNOWN'))
    def test_technical(self):
        x=normalize_free_throws(frame(action('CFOUL','B',None,'Coach technical foul'),ft('1st free throw made'))).iloc[0]
        self.assertEqual(x.penalty_type,'TECHNICAL')
    def test_retained(self):
        x=normalize_free_throws(frame(foul('Unsportsmanlike foul, 2 free throws awarded'),ft('1st of 2 free throws made'),ft('2nd of 2 free throws missed',False))).iloc[0]
        self.assertEqual(x.penalty_type,'RETAINED')
    def test_and_one(self):
        x=normalize_free_throws(frame(action('P2',made=True),action('ASS'),foul('Personal foul, 1 free throw awarded'),ft('Free throw made 1 of 1'))).iloc[0]
        self.assertEqual(x.and_one_shot_event_index,1)
    def test_multiple_candidates(self):
        x=normalize_free_throws(frame(foul('Personal foul, 1 free throw awarded'),foul('Technical foul'),ft('Free throw made 1 of 1'))).iloc[0]
        self.assertEqual(x.penalty_type,'UNKNOWN')
    def test_reused_foul(self):
        x=normalize_free_throws(frame(foul('Personal foul, 1 free throw awarded'),ft('Free throw made 1 of 1'),ft('Free throw made 1 of 1')))
        self.assertEqual(x.penalty_type.tolist(),['UNKNOWN','UNKNOWN'])
    def test_out_of_order(self):
        with self.assertRaises(ValueError): normalize_free_throws(frame(ft(None),ft(None)).iloc[::-1])
    def test_overtime_period_boundary(self):
        x=normalize_free_throws(frame(ft(None,True,300,5),ft(None,True,300,6)))
        self.assertEqual(len(x),2)

if __name__=='__main__': unittest.main()
