import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from dashboard.services.game_quality import compare,audit
from dashboard.services.queries import QueryBusy,QueryInputError


def data(**sections):return {'sections':{k:{'rows':v,'receipt':'test','message':'AVAILABLE'} for k,v in sections.items()}}


def fixture():
    teams=[dict(team_side=s,organisation_id=o,points=p,fg_attempted=1,fg_made=1) for s,o,p in [('A',5,2),('B',6,3)]]
    periods=[dict(team_side=s,period_number=i,points=p if i==4 else 0) for i in range(1,5) for s,p in [('A',2),('B',3)]]
    players=[dict(organisation_id=o,participation='PLAYED',points=p) for o,p in [(5,2),(6,3)]]
    flow=data(summary=[dict(team_side='A',organisation_id=5),dict(team_side='B',organisation_id=6)],events=[dict(period_number=4,points_a=2,points_b=0,score_a_after=2,score_b_after=0),dict(period_number=4,points_a=0,points_b=3,score_a_after=2,score_b_after=3)],shots=[dict(organisation_id=5,opponent_organisation_id=6,made=1),dict(organisation_id=6,opponent_organisation_id=5,made=1)])
    flow['total_seconds']=2400
    pbp={'rows':[dict(team_side='A',organisation_id=5),dict(team_side='B',organisation_id=6,score_a=2,score_b=3,running_score_a=2,running_score_b=3)],'status':'PROCESSED_SOURCE','sequence':'EVENT_INDEX','sha256':'test','warnings':[]}
    return data(teams=teams,periods=periods,players=players),flow,pbp


def statuses(*args):return {r['check']:r['status'] for r in compare(*args)}


class GameQualityTests(unittest.TestCase):
    def test_match(self):
        self.assertEqual(set(statuses(*fixture()).values()),{'MATCH'})
    def test_missing_is_not_zero(self):
        self.assertEqual(set(statuses(None,None,None).values()),{'NOT_CHECKED'})
    def test_flow_identity_mismatch(self):
        b,f,p=fixture();f['sections']['summary']['rows'][0]['organisation_id']=7
        s=statuses(b,f,p);self.assertEqual(s['Team IDs A / B — flow'],'MISMATCH');self.assertEqual(s['Final score A / B — flow'],'NOT_CHECKED')
    def test_final_and_period_mismatch(self):
        b,f,p=fixture();f['sections']['events']['rows'][-1].update(points_b=4,score_b_after=4)
        s=statuses(b,f,p);self.assertEqual(s['Final score A / B — flow'],'MISMATCH');self.assertEqual(s['Period 4 points A / B'],'MISMATCH')
    def test_wrong_duration_withholds_period(self):
        b,f,p=fixture();f['total_seconds']=2700
        s=statuses(b,f,p);self.assertEqual(s['Game duration (seconds)'],'MISMATCH');self.assertEqual(s['Period 4 points A / B'],'NOT_CHECKED')
    def test_pbp_conflict_and_missing_last_score(self):
        b,f,p=fixture();p['rows'].append(dict(team_side='A',organisation_id=9))
        s=statuses(b,f,p);self.assertEqual(s['Team IDs A / B — processed PBP'],'MISMATCH');self.assertEqual(s['Last PBP row A / B — source'],'NOT_CHECKED')
        b,f,p=fixture();p['rows'].append({});s=statuses(b,f,p);self.assertEqual(s['Last PBP row A / B — source'],'NOT_CHECKED')
    def test_shot_counts_and_identity(self):
        b,f,p=fixture();f['sections']['shots']['rows'].append(dict(organisation_id=5,opponent_organisation_id=6,made=0))
        s=statuses(b,f,p);self.assertEqual(s['A FGA — shot facts'],'MISMATCH');self.assertEqual(s['A FGM — shot facts'],'MATCH')
        f['sections']['shots']['rows'][-1]['opponent_organisation_id']=7
        s=statuses(b,f,p);self.assertEqual(s['Shot team identity'],'MISMATCH');self.assertEqual(s['A FGA — shot facts'],'NOT_CHECKED')
    def test_unknown_player_and_empty_shot_side(self):
        b,f,p=fixture();b['sections']['players']['rows'].append(dict(organisation_id=5,participation='UNKNOWN',points=None));f['sections']['shots']['rows'].pop()
        s=statuses(b,f,p);self.assertEqual(s['A points — played player sum'],'NOT_CHECKED');self.assertEqual(s['B FGA — shot facts'],'NOT_CHECKED')
    def test_audit_same_session_and_independent_pbp(self):
        b,f,p=fixture();session=object();calls=[]
        svc=SimpleNamespace(data='unused',wait_seconds=5,_read=lambda sess,q:calls.append(sess),_run=lambda fn:(fn(session),0,0,1))
        with patch('dashboard.services.game_quality.game_profile.assemble_game',return_value=b),patch('dashboard.services.game_quality.game_flow.read_pages',side_effect=lambda service,sess,qs:calls.append(sess)),patch('dashboard.services.game_quality.game_flow.assemble_flow',return_value=f),patch('dashboard.services.game_quality.game_pbp.load_pbp',return_value=p):
            d=audit(svc,1,90)
        self.assertEqual(calls,[session]*4);self.assertFalse(d['errors']);self.assertEqual(d['sources'][-1]['source'],'Processed PBP')
    def test_busy_published_source_does_not_hide_pbp(self):
        _,_,p=fixture()
        def busy(fn):raise QueryBusy('locked')
        svc=SimpleNamespace(data='unused',wait_seconds=5,_run=busy)
        with patch('dashboard.services.game_quality.game_pbp.load_pbp',return_value=p):d=audit(svc,1,90)
        self.assertIn('Published analytics',d['errors']);self.assertEqual(len(d['sources']),1)

    @unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash dependencies not installed')
    def test_ui_registration(self):
        from dashboard.app import create_app
        from dashboard.components.game_quality import panel,render
        app=create_app();self.assertTrue(any('game-quality-content' in k for k in app.callback_map))
        self.assertIn('Run / refresh game quality checks',str(panel(SimpleNamespace(ids=(1,90)))))
        d=dict(checked_utc='now',checks=compare(*fixture()),errors={},sources=[])
        self.assertIn('MATCH',str(render(d)))
