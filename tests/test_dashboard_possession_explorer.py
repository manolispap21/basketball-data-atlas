import unittest
from copy import deepcopy
from dataclasses import replace
from dashboard.services.possession_explorer import (requests, validate_events, validate_profile, validate_quality, reconcile, assemble, selected, bucket, SAMPLES, DIMENSIONS)
from dashboard.services.queries import QueryInputError, PageResult
from dashboard.charts.possession_explorer import distribution


def facts():
    out=[]
    for i,(org,points,duration,confidence,tail,con) in enumerate([(2,2,8,'SUPPORTED',False,True),(3,0,14,'SUPPORTED',False,False),(2,0,0,'REVIEW',False,False),(3,0,2,'SUPPORTED',True,False)],1):
        out.append(dict(competition_id=1,game_id=9,possession_id=i,period_number=4 if i<4 else 5,organisation_id=org,opponent_organisation_id=5-org,team_code=str(org),opponent_team_code=str(5-org),points=points,duration_seconds=duration,field_goal_attempts=int(points>0),free_throw_attempts=0,turnovers=int(i==2),offensive_rebounds=0,start_reason='CONTROL',end_reason='MADE_FIELD_GOAL' if points else 'TURNOVER' if i==2 else 'PERIOD_END',origin='UNKNOWN',confidence=confidence,empty_tail=tail,supported=confidence=='SUPPORTED' and not tail,conservative=con))
    return out


def profiles(sample='supported',dim='TOTAL',rows=None):
    # Use the actual engine as an independent producer of the fixture.
    import json
    from analytics.possession_profiles import profile
    frame=profile(facts() if rows is None else rows)['possession_profile_game_stats']
    return json.loads(frame[(frame['sample']==sample)&(frame.dimension==dim)].to_json(orient='records',double_precision=15))


def quality():return [dict(competition_id=1,game_id=9,eligible=True,reason='REFERENCE_CHECKED',candidate_count=4,supported_count=2,conservative_count=1,technical_points_a=1,technical_points_b=0)]


def page(q,rows,token='abc',availability=None):
    return PageResult(rows,[dict(competition_id=1,receipt_sha256=token,availability=availability or ('DIAGNOSTIC' if q.diagnostics else 'AVAILABLE'),missing_columns=[])],{},q.job,q.table,'NOT_CHECKED',0,200,False,0,0)


class PossessionExplorerTests(unittest.TestCase):
    def test_scopes(self):
        self.assertEqual(len(requests(1)),1)
        self.assertIn(('organisation_id','=',2),requests(1,2)[0][1].filters)
        self.assertEqual(len(requests(1,game=9)),3)
        self.assertTrue(requests(1,game=9)[2][1].diagnostics)
        for args in [(0,), (1,2,9),(1,0,0,'strict'),(1,0,0,'supported','BAD')]:
            with self.assertRaises(QueryInputError):requests(*args)
    def test_engine_parity(self):
        for sample in SAMPLES:
            for dim in DIMENSIONS:
                rows=profiles(sample,dim);validate_profile(rows);reconcile(rows,facts(),sample,dim)
    def test_sample(self):
        self.assertEqual([sum(selected(r,s) for r in facts()) for s in ('candidate','supported','conservative')],[4,2,1])
    def test_sequence_and_overtime(self):
        validate_events(facts());r=facts();r[2]['possession_id']=2
        with self.assertRaises(QueryInputError):validate_events(r)
    def test_tail_and_quality(self):
        r=facts();r[-1]['supported']=True
        with self.assertRaises(QueryInputError):validate_events(r)
        validate_quality(quality(),facts(),True)
        q=quality();q[0]['supported_count']=3
        with self.assertRaises(QueryInputError):validate_quality(q,facts(),True)
    def test_ineligible(self):
        q=quality();q[0]['eligible']=False
        validate_quality(q,[],False)
        with self.assertRaises(QueryInputError):validate_quality(q,facts(),True)
    def test_missing_is_not_zero(self):
        r=next(r for r in profiles() if r['points']==0)
        self.assertIsNone(r['points_per_scoring_possession']);r['points_per_scoring_possession']=0
        with self.assertRaises(QueryInputError):validate_profile([r])
    def test_share_and_rate(self):
        r=profiles();r[0]['share_pct']=20
        with self.assertRaises(QueryInputError):validate_profile(r)
        r=profiles();r[0]['ppp']=100
        with self.assertRaises(QueryInputError):validate_profile(r)
    def test_reconcile(self):
        r=profiles();r[0]['fga']+=1
        with self.assertRaises(QueryInputError):reconcile(r,facts(),'supported','TOTAL')
    def test_receipts_and_identity(self):
        qs=requests(1,game=9);pages=[page(q,r) for (_,q),r in zip(qs,[profiles(),facts(),quality()])]
        self.assertEqual(len(assemble(qs,pages,'supported','TOTAL')['events']['rows']),4)
        for bad in [page(qs[1][1],facts(),'other'),replace(pages[1],has_more=True),page(qs[1][1],[dict(r,game_id=99) for r in facts()])]:
            with self.assertRaises(QueryInputError):assemble(qs,[pages[0],bad,pages[2]],'supported','TOTAL')
    def test_unavailable(self):
        qs=requests(1,game=9);pages=[page(q,[],None,'NOT_MATERIALIZED') for _,q in qs]
        self.assertEqual(assemble(qs,pages,'supported','TOTAL')['profile']['rows'],[])
    def test_chart(self):
        f=distribution(profiles('candidate','DURATION'),'DURATION','ppp','light')
        self.assertEqual(len(f.data),4)
        self.assertEqual(f.layout.xaxis.type,'category')
    def test_ui(self):
        try:import dash, dash_ag_grid
        except ImportError:self.skipTest('Dash/AG Grid not installed')
        from dashboard.components.possession_explorer import panel
        from types import SimpleNamespace
        for kind,ids in [('competitions',(1,)),('teams',(1,2)),('games',(1,9))]:
            self.assertEqual(panel(SimpleNamespace(kind=kind,ids=ids)).children[0].children,'Possession analytics')
