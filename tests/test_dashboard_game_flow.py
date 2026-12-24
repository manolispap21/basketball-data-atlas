import importlib.util
import unittest
from types import SimpleNamespace
from dashboard.services.game_flow import queries,checked,validate_flow,validate_shots,located,select_shots,load,FRAME
from dashboard.services.queries import QueryInputError,PageResult
from dashboard.charts.game_flow import score_chart,shot_chart
from analytics.game_flow import scoring_runs


def ev(i,p,t,a,b,pa,pb):
    end=p*600 if p<=4 else 2400+(p-4)*300
    return dict(competition_id=1,game_id=90,event_index=i,period_number=p,elapsed_seconds=t,clock_seconds=end-t,score_a_before=a,score_b_before=b,points_a=pa,points_b=pb,score_a_after=a+pa,score_b_after=b+pb)

def fixture():
    events=[ev(1,1,0,0,0,0,0),ev(2,1,20,0,0,2,0),ev(3,1,20,2,0,1,0),ev(4,4,2399,3,0,0,3),ev(5,5,2410,3,3,2,0)]
    summary=[dict(competition_id=1,game_id=90,team_side=s,organisation_id=o,opponent_organisation_id=opp,final_margin=m,leading_seconds=l,trailing_seconds=t,tied_seconds=31) for s,o,opp,m,l,t in [('A',5,6,2,2669,0),('B',6,5,-2,0,2669)]]
    runs=[dict(r,competition_id=1,game_id=90,organisation_id=5 if r['team_side']=='A' else 6) for r in scoring_runs(events)]
    return events,summary,runs

def shot(**kw):
    return dict(dict(competition_id=1,game_id=90,event_index=2,period_number=1,elapsed_seconds=20,clock_seconds=580,organisation_id=5,opponent_organisation_id=6,player_id=7,player_identity_verified=True,shot_value=2,made=1,points=2,spatial_frame=FRAME,geometry_status='EMPIRICAL_CONSISTENT',court_x_m_est=1.0,court_y_m_est=2.0),**kw)

def page(q,rows,receipt='flow',status='AVAILABLE',more=False):
    return PageResult(rows,[dict(competition_id=1,availability=status,receipt_sha256=receipt,missing_columns=[])],{status:1},q.job,q.table,'NOT_CHECKED',q.offset,q.page_size,more,1,1)

class GameFlowTests(unittest.TestCase):
    def test_contracts(self):
        qs=queries(1,90);self.assertEqual(len(qs),5);self.assertTrue(qs[-1].diagnostics)
        self.assertTrue(all(q.filters==(('game_id','=',90),) and q.competitions==(1,) for q in qs))
        for c,g in [(False,90),(1,0)]:
            with self.assertRaises(QueryInputError):queries(c,g)
    def test_score_chain_overtime_same_clock_and_adjusted(self):
        e,s,r=fixture();self.assertEqual(validate_flow(e,s,r),2700)
        e[2]['clock_seconds']=581 # original clock reversal corrected in elapsed time
        self.assertEqual(validate_flow(e,s,r),2700)
    def test_broken_chain(self):
        e,s,r=fixture();e[2]['score_a_before']=0
        with self.assertRaises(QueryInputError):validate_flow(e,s,r)
    def test_broken_runs(self):
        e,s,r=fixture();r[0]['points']=4
        with self.assertRaises(QueryInputError):validate_flow(e,s,r)
    def test_incomplete_flow(self):
        e,s,r=fixture()
        with self.assertRaises(QueryInputError):validate_flow(e,s[:1],r)
        self.assertIsNone(validate_flow([],[],[]))
    def test_shot_geometry(self):
        self.assertTrue(located(shot(),True));self.assertFalse(located(shot(),False))
        for r in [shot(court_x_m_est=None),shot(court_y_m_est=15),shot(geometry_status='SHOT_VALUE_CONFLICT'),shot(spatial_frame='OTHER')]:self.assertFalse(located(r,True))
        self.assertTrue(located(shot(geometry_status='NEAR_THREE_LINE'),True))
    def test_shot_facts_and_filter(self):
        rows=[shot(),shot(event_index=3,made=0,points=0,player_identity_verified=False,player_id=None)]
        validate_shots(rows);self.assertEqual(select_shots(rows,team='5',player='7'),rows[:1]);self.assertEqual(select_shots(rows,outcome='0'),rows[1:]);self.assertEqual(select_shots(rows,period='2'),[])
        with self.assertRaises(QueryInputError):validate_shots([shot(points=3)])
    def test_receipt_and_diagnostic(self):
        q=queries(1,90)[-1];r=dict(competition_id=1,game_id=90,frame_eligible=True,frame_reason='OK')
        self.assertEqual(checked(page(q,[r],status='DIAGNOSTIC'),q)['rows'],[r]);self.assertFalse(checked(page(q,[r],status='PREVIOUS_ONLY'),q)['rows'])
        with self.assertRaises(QueryInputError):checked(page(q,[r,r],status='DIAGNOSTIC'),q)
    def test_complete_read_and_receipts(self):
        e,s,r=fixture();qs=queries(1,90);tables=dict(zip([q.table for q in qs],[e,s,r,[shot()],[dict(competition_id=1,game_id=90,frame_eligible=True,frame_reason='OK')]]))
        def read(session,q):return page(q,tables[q.table],receipt=q.job,status='DIAGNOSTIC' if q.diagnostics else 'AVAILABLE')
        svc=SimpleNamespace(_run=lambda f:(f(None),0,0,1),_read=read)
        d=load(svc,1,90);self.assertTrue(d['frame_eligible']);self.assertEqual(d['total_seconds'],2700)
        svc._read=lambda sess,q:page(q,tables[q.table],receipt=q.table,status='DIAGNOSTIC' if q.diagnostics else 'AVAILABLE')
        with self.assertRaises(QueryInputError):load(svc,1,90)
    def test_charts(self):
        e,s,r=fixture();f=score_chart(e,2700,['A','B'],'dark');self.assertEqual(f.data[0].line.shape,'hv');self.assertEqual(f.data[0].x[-1],45);self.assertEqual(f.data[0].y[-1],5)
        f=score_chart(e,2700,['A','B'],'light',True);self.assertEqual(f.data[0].y[-1],2)
        f=shot_chart([shot(),shot(event_index=3,court_x_m_est=None)],True,'light');self.assertEqual(sum(len(t.x) for t in f.data),1);self.assertEqual(f.layout.yaxis.scaleanchor,'x')
        self.assertEqual(len(shot_chart([shot()],False,'dark').data),0)
    @unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash dependencies not installed')
    def test_registration(self):
        from dashboard.app import create_app
        from dashboard.components.game_flow import panel
        from dashboard.config import DashboardConfig
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            app=create_app(DashboardConfig(data_dir=d))
            self.assertTrue(any('game-flow-data' in k for k in app.callback_map))
            self.assertIn('Game flow',str(panel(SimpleNamespace(ids=(1,90)))))
