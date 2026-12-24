import unittest
from reconstruction.possessions import reconstruct_possessions
from tests.test_free_throws import frame


def game(*events):
    p=frame(*events); scores={'A':0,'B':0}; a=[];b=[]
    for r in p.itertuples(index=False):
        if r.action_code in ('P2','P3','FT') and r.made_effective:
            scores[r.team_side]+={'P2':2,'P3':3,'FT':1}[r.action_code]
        a.append(scores['A']);b.append(scores['B'])
    p['running_score_a']=a;p['running_score_b']=b
    return p


def e(code,side=None,clock=300,desc=None,made=None,player=None,period=1):
    return (code,side,player if player is not None else (1 if side=='A' else 2 if side=='B' else None),desc,made,clock,period)


def core(a):return a[a.actions.gt(0)]


class PossessionTests(unittest.TestCase):
    def test_empty(self):
        self.assertTrue(all(x.empty for x in reconstruct_possessions(game())))
    def test_made_baskets(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=True),e('P3','B',520,made=True),e('ENDP',clock=0)))
        self.assertEqual(core(a).points.tolist(),[2,3]);self.assertEqual(core(a).offense_team_side.tolist(),['A','B']);self.assertEqual(b.points_a.sum(),2)
    def test_offensive_rebound(self):
        a,b,c=reconstruct_possessions(game(e('P3','A',540,made=False),e('REB','A',538,'Offensive rebound'),e('P2','A',530,made=True)))
        self.assertEqual(core(a).points.tolist(),[2]);self.assertEqual(core(a).offensive_rebounds.tolist(),[1]);self.assertEqual(core(a).field_goal_attempts.tolist(),[2])
    def test_defensive_team_rebound(self):
        a,b,c=reconstruct_possessions(game(e('P3','A',540,made=False),e('TREB','B',538,'Defensive team rebound'),e('P2','B',530,made=True)))
        self.assertEqual(core(a).end_reason.tolist(),['DEFENSIVE_REBOUND','MADE_FIELD_GOAL']);self.assertEqual(a.iloc[0].end_clock,538)
    def test_steal_not_double_counted(self):
        a,b,c=reconstruct_possessions(game(e('TO','A',540),e('ST','B',540),e('P2','B',530,made=True)))
        self.assertEqual(core(a).turnovers.tolist(),[1,0]);self.assertEqual(len(core(a)),2)
    def test_two_free_throws(self):
        a,b,c=reconstruct_possessions(game(e('FOUL','B',540,'Personal foul; 2 free throws awarded'),e('FT','A',540,'1st of 2 free throws made',True),e('SUBST','A',540),e('FT','A',540,'2nd of 2 free throws made',True),e('P2','B',530,made=True)))
        self.assertEqual(core(a).points.tolist(),[2,2]);self.assertEqual(core(a).free_throw_attempts.tolist(),[2,0]);self.assertEqual(core(a).end_reason.iloc[0],'MADE_FINAL_FT')
    def test_missed_final_ft_offensive_rebound(self):
        a,b,c=reconstruct_possessions(game(e('FOUL','B',540,'Personal foul; 2 free throws awarded'),e('FT','A',540,'1st of 2 free throws made',True),e('FT','A',540,'2nd of 2 free throws missed',False),e('REB','A',539,'Offensive rebound'),e('P2','A',530,made=True)))
        self.assertEqual(core(a).points.tolist(),[3]);self.assertEqual(core(a).offensive_rebounds.tolist(),[1])
    def test_and_one(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=True),e('FOUL','B',540,'Personal foul; 1 free throw awarded'),e('FT','A',540,'Free throw made 1 of 1',True)))
        self.assertEqual(core(a).points.tolist(),[3]);self.assertEqual(core(a).free_throw_attempts.tolist(),[1])
    def test_and_one_clock_drift(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=True),e('FOUL','B',538,'Personal foul; 1 free throw awarded'),e('RFOUL','A',538),e('FT','A',538,'Free throw made 1 of 1',True)))
        self.assertEqual(core(a).points.tolist(),[3]);self.assertIn('AND_ONE_CLOCK_DRIFT',c.issue.tolist())
    def test_technical_other_side(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=False),e('REB','A',539,'Offensive rebound'),e('CFOUL','A',538,'Coach technical foul'),e('FT','B',538,'1st free throw made',True),e('P2','A',530,made=True)))
        self.assertEqual(core(a).points.tolist(),[2]);tech=b[b.point_allocation.eq('TECHNICAL')];self.assertEqual(tech.points_b.sum(),1);self.assertTrue(tech.possession_id.isna().all())
    def test_retained_penalty(self):
        a,b,c=reconstruct_possessions(game(e('FOUL','B',540,'Unsportsmanlike foul; 2 free throws awarded'),e('FT','A',540,'1st of 2 free throws made',True),e('FT','A',540,'2nd of 2 free throws missed',False),e('P2','A',530,made=True)))
        self.assertEqual(core(a).points.tolist(),[3]);self.assertNotIn('MISSING_REBOUND',c.issue.tolist())
    def test_unknown_penalty(self):
        a,b,c=reconstruct_possessions(game(e('FT','A',540,None,True),e('P2','B',530,made=True)))
        self.assertEqual(core(a).points.tolist(),[1,2]);self.assertIn('UNKNOWN_FT_PENALTY',c.issue.tolist());self.assertEqual(a.iloc[0].confidence,'REVIEW')
    def test_jump_ball(self):
        a,b,c=reconstruct_possessions(game(e('JB','A',600,'Jump ball won'),e('JB','B',600,'Jump ball lost'),e('P3','A',540,made=False),e('JS','B',538,'Alternating possession gained'),e('P2','B',530,made=True)))
        self.assertEqual(core(a).end_reason.tolist(),['JUMP_BALL','MADE_FIELD_GOAL'])
    def test_matched_js_turnover(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=False),e('JS','B',538,'Alternating possession gained'),e('TO','A',538),e('ST','B',538),e('P2','B',530,made=True)))
        self.assertEqual(core(a).end_reason.tolist(),['TURNOVER','MADE_FIELD_GOAL'])
        self.assertEqual(core(a).turnovers.tolist(),[1,0])
        self.assertEqual(b.event_role.iloc[1],'JS_TURNOVER_AUXILIARY')
        self.assertIn('MATCHED_JS_TURNOVER',c.issue.tolist())
    def test_unmatched_js_not_suppressed(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=False),e('JS','B',538,'Alternating possession gained'),e('TO','A',538),e('ST','B',537),e('P2','B',530,made=True)))
        self.assertEqual(core(a).end_reason.iloc[0],'JUMP_BALL')
        self.assertNotIn('JS_TURNOVER_AUXILIARY',b.event_role.tolist())
    def test_clock_reversal(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=False),e('REB','B',542,'Defensive rebound'),e('P2','B',530,made=True)))
        self.assertTrue((a.duration_seconds>=0).all());self.assertTrue(b.elapsed_seconds.is_monotonic_increasing);self.assertIn('CLOCK_ADJUSTED',c.issue.tolist())
    def test_period_end_and_overtime(self):
        events=[]
        for p in range(1,6):events += [e('P2','A',1,made=False,period=p),e('ENDP',clock=0,period=p)]
        a,b,c=reconstruct_possessions(game(*events));self.assertEqual(a.end_reason.tolist(),['PERIOD_END']*5);self.assertEqual(a.duration_seconds.tolist(),[600,600,600,600,300]);self.assertEqual(a.end_elapsed.iloc[-1],2700)
    def test_empty_tail_is_review(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',1,made=True),e('ENDP',clock=0)))
        self.assertEqual(a.iloc[-1].start_reason,'EXPECTED_TAIL');self.assertEqual(a.iloc[-1].confidence,'REVIEW');self.assertEqual(a.iloc[-1].duration_seconds,1)
    def test_bad_score(self):
        p=game(e('P2','A',540,made=True));p['running_score_a']=3
        with self.assertRaises(ValueError):reconstruct_possessions(p)
    def test_source_order(self):
        with self.assertRaises(ValueError):reconstruct_possessions(game(e('P2','A',540,made=True),e('P2','B',530,made=True)).iloc[::-1])
    def test_implicit_control(self):
        a,b,c=reconstruct_possessions(game(e('P2','A',540,made=False),e('P2','B',530,made=True)))
        self.assertEqual(a.iloc[0].end_reason,'IMPLICIT_CONTROL_CHANGE');self.assertTrue(core(a).confidence.eq('REVIEW').all())

if __name__=='__main__':unittest.main()
