"""Date workflow regression tests; no remote requests."""
from datetime import date, timedelta
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import Mock, patch
import pandas as pd

try:
    import pyarrow as ARROW_MODULE
except ModuleNotFoundError as exc:
    if exc.name != 'pyarrow':
        raise
    ARROW_MODULE = types.ModuleType('pyarrow')
from dashboard.services import update_workflows as w
from dashboard import update_worker as worker, date_update as du
from dashboard.services.queries import QueryInputError
from analytics.materialization.planner import state_path


class DateUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name).resolve()
        self.start=(date.today()-timedelta(days=7)).isoformat()
        self.end=date.today().isoformat()
        self.before=(date.today()-timedelta(days=8)).isoformat()
        self.after=(date.today()+timedelta(days=1)).isoformat()
        self.req=w.date_request(self.start)
        self.p=Mock()
        self.p.status={}
        self.p.write.side_effect=lambda **changes:self.p.status.update(changes)
        state=state_path(self.data);state.parent.mkdir(parents=True);state.touch()

    def schedule(self,comp,rows):
        p=self.data/'metadata'/str(comp)/'schedule.csv';p.parent.mkdir(parents=True,exist_ok=True)
        data=[dict(competition_competition_id=comp,game_id=g,game_date_time_utc=d,game_date_time=local,status_code=s,team_a_score=a,team_b_score=b) for g,d,local,s,a,b in rows]
        pd.DataFrame(data).to_csv(p,index=False)
        return p

    def test_request_date_range_and_scope(self):
        self.assertEqual(self.req.stages,('date_update','catalog'))
        self.assertEqual(self.req.date_scope,'existing')
        self.assertEqual(w.date_request(self.start,'discovered').date_scope,'discovered')
        for scope in (None,'all',[],True):
            with self.subTest(scope=scope),self.assertRaises(QueryInputError):w.date_request(self.start,scope)
        with self.assertRaises(QueryInputError):w.Request('update',1,date_scope='discovered')
        self.assertEqual((self.req.competition,self.req.game,self.req.end_date),(None,None,self.end))
        for bad in (None,'../','2026-2-3',self.after,(date.today()-timedelta(days=366)).isoformat()):
            with self.subTest(bad=bad), self.assertRaises(QueryInputError): w.date_request(bad)
        with self.assertRaises(QueryInputError): w.Request('date_update',1,start_date=self.start,end_date=self.end)
        with self.assertRaises(QueryInputError): w.Request('update',1,start_date=self.start,end_date=self.end)
        with self.assertRaises(QueryInputError): w.request_from_ui('date_update',None,None,False)

    def test_date_selection_boundaries_completed_known_scores(self):
        self.schedule(1,[(1,self.before,None,'VALID',80,70),(2,self.start,None,'VALID',70,80),
            (3,self.end,None,'CLOS',70,80),(4,self.after,None,'VALID',70,80),
            (5,self.start,None,'INIT',None,None),(6,self.end,None,'VALID',None,80),
            (7,None,self.end,'CLOS',80,70)])
        games=du.games_in_range(self.data,1,self.start,self.end,self.p,worker.completed)
        self.assertEqual(games,(2,3,7))
        self.assertGreaterEqual(self.p.warn.call_count,2)

    def test_missing_date_rejected(self):
        self.schedule(1,[(1,None,None,'VALID',80,70)])
        with self.assertRaisesRegex(ValueError,'without a usable date'):
            du.games_in_range(self.data,1,self.start,self.end,self.p,worker.completed)

    def test_non_basketball_not_collected(self):
        path=self.schedule(1,[(1,self.start,None,'VALID',80,70)])
        frame=pd.read_csv(path);frame['competition_discipline']='3x3';frame.to_csv(path,index=False)
        self.assertEqual(du.games_in_range(self.data,1,self.start,self.end,self.p,worker.completed),())
        self.p.warn.assert_called_once()

    def test_local_candidate_span(self):
        self.schedule(1,[(1,self.before,None,'VALID',80,70),(2,self.after,None,'INIT',None,None)])
        self.schedule(2,[(1,self.before,None,'VALID',80,70)])
        self.schedule(3,[(1,self.end,None,'VALID',80,70)])
        self.assertEqual(du.local_candidates(self.data,self.start,self.end,self.p,{3}),{1})

    def test_collect_subset(self):
        self.schedule(1,[(1,self.before,None,'VALID',80,70),(2,self.start,None,'VALID',80,70)])
        with patch('collectors.games.download_game') as download,patch('processing.parsers.process_game',return_value={'box':pd.DataFrame({'a':[1]})}) as process:
            worker.collect(self.data,w.Request('collect',1),'collect',self.p,game_ids=(2,))
            download.assert_called_once_with(1,2,overwrite=False)
            process.assert_called_once_with(1,2)
            with self.assertRaises(QueryInputError):worker.collect(self.data,w.Request('collect',1),'collect',self.p,game_ids=(123,))

    def test_full_update_flow_and_retry(self):
        self.schedule(1,[(1,self.start,None,'VALID',80,70)])
        self.schedule(2,[(2,self.before,None,'VALID',80,70)])
        self.schedule(3,[(3,self.end,None,'VALID',80,70)])
        discovery=Mock(return_value=[1,1,2,99])
        schedule=Mock()
        collect=Mock()
        stage=Mock()
        modules={'collectors.competitions':types.SimpleNamespace(discover_competitions=discovery),
                 'collectors.schedules':types.SimpleNamespace(get_schedule=schedule),
                 'pyarrow':ARROW_MODULE}
        kwargs=dict(collect_games=collect,completed_games=worker.completed,run_stage=stage,stop_exception=worker.StopRequested)
        with patch.dict('sys.modules',modules),patch.object(du.time,'sleep'):
            du.update_range(self.data,self.req,self.p,**kwargs)
        discovery.assert_called_once_with(self.start,self.end)
        self.assertEqual([x.args[0] for x in schedule.call_args_list],[1,2,3])
        self.assertEqual([(x.args[1].competition,x.kwargs['game_ids']) for x in collect.call_args_list],[(1,(1,)),(3,(3,))])
        self.assertEqual([(x.args[1].competition,x.args[2]) for x in stage.call_args_list],[(1,'reconstruct'),(1,'analytics'),(3,'reconstruct'),(3,'analytics')])
        self.assertEqual(self.p.status['competition_updated'],2)
        self.assertEqual(self.p.status['competition_new_ignored'],1)
        self.assertFalse((self.data/'metadata'/'99').exists())
        # One failed edition does not stop the remaining editions. But a failure
        # propagates so the outer worker does not claim success or publish catalog.
        collect.reset_mock()
        stage.reset_mock()
        collect.side_effect=[ValueError('network'),None]
        with patch.dict('sys.modules',modules),patch.object(du.time,'sleep'),patch.object(du.traceback,'print_exc'):
            with self.assertRaisesRegex(ValueError,'catalog not republished'):
                du.update_range(self.data,self.req,self.p,**kwargs)
        self.assertEqual(self.p.status['competition_failed'],1)
        self.assertEqual(self.p.status['competition_updated'],1)
        self.assertEqual([x.args[1].competition for x in stage.call_args_list],[3,3])

    def test_existing_scope_refreshes_stale_active_but_never_new(self):
        self.schedule(1,[(1,self.before,None,'VALID',80,70)])
        self.schedule(2,[(2,self.before,None,'VALID',80,70)])
        (self.data/'metadata'/'target_competitions.csv').write_text(
            'competition_id,status\n1,In Progress\n2,Completed\n99,In Progress\n',
            encoding='utf-8')
        def refresh(comp,overwrite):
            self.schedule(comp,[(1,self.start,None,'VALID',80,70)])
        schedule=Mock(side_effect=refresh)
        collect=Mock();stage=Mock()
        modules={'collectors.competitions':types.SimpleNamespace(discover_competitions=Mock(return_value=[99])),
                 'collectors.schedules':types.SimpleNamespace(get_schedule=schedule),
                 'pyarrow':ARROW_MODULE}
        with patch.dict('sys.modules',modules),patch.object(du.time,'sleep'):
            du.update_range(self.data,self.req,self.p,collect_games=collect,
                            completed_games=worker.completed,run_stage=stage,stop_exception=worker.StopRequested)
        schedule.assert_called_once_with(1,overwrite=True)
        self.assertEqual(self.p.status['competition_new_ignored'],1)
        self.assertEqual(self.p.status['competition_updated'],1)
        self.assertFalse((self.data/'metadata'/'99').exists())

    def test_discovered_scope_requires_explicit_opt_in(self):
        self.schedule(1,[(1,self.before,None,'VALID',80,70)])
        def refresh(comp,overwrite):
            self.schedule(comp,[(99,self.start,None,'VALID',80,70)])
        schedule=Mock(side_effect=refresh)
        collect=Mock();stage=Mock()
        modules={'collectors.competitions':types.SimpleNamespace(discover_competitions=Mock(return_value=[99])),
                 'collectors.schedules':types.SimpleNamespace(get_schedule=schedule),
                 'pyarrow':ARROW_MODULE}
        with patch.dict('sys.modules',modules),patch.object(du.time,'sleep'):
            du.update_range(self.data,w.date_request(self.start,'discovered'),self.p,collect_games=collect,
                            completed_games=worker.completed,run_stage=stage,stop_exception=worker.StopRequested)
        schedule.assert_called_once_with(99,overwrite=True)
        self.assertEqual(self.p.status['competition_new_ignored'],0)
        self.assertEqual(self.p.status['competition_updated'],1)

    def test_discovered_scope_includes_known_stale_active_editions(self):
        self.schedule(1,[(1,self.before,None,'VALID',80,70)])
        self.schedule(2,[(2,self.before,None,'VALID',80,70)])
        (self.data/'metadata'/'target_competitions.csv').write_text(
            'competition_id,status\n1,In Progress\n2,Completed\n',encoding='utf-8')
        def refresh(comp,overwrite):
            self.schedule(comp,[(comp,self.start,None,'VALID',80,70)])
        schedule=Mock(side_effect=refresh)
        collect=Mock();stage=Mock()
        modules={'collectors.competitions':types.SimpleNamespace(discover_competitions=Mock(return_value=[99])),
                 'collectors.schedules':types.SimpleNamespace(get_schedule=schedule),
                 'pyarrow':ARROW_MODULE}
        with patch.dict('sys.modules',modules),patch.object(du.time,'sleep'):
            du.update_range(self.data,w.date_request(self.start,'discovered'),self.p,collect_games=collect,
                            completed_games=worker.completed,run_stage=stage,stop_exception=worker.StopRequested)
        self.assertEqual([x.args[0] for x in schedule.call_args_list],[1,99])
        self.assertEqual(self.p.status['competition_updated'],2)
        self.assertEqual(self.p.status['competition_new_ignored'],0)

    def test_stop_propagated_without_categorizing_as_failure(self):
        self.schedule(1,[(1,self.start,None,'VALID',80,70)])
        modules={'collectors.competitions':types.SimpleNamespace(discover_competitions=Mock(return_value=[1])),
                 'collectors.schedules':types.SimpleNamespace(get_schedule=Mock()),
                 'pyarrow':ARROW_MODULE}
        with patch.dict('sys.modules',modules),patch.object(du.time,'sleep'):
            with self.assertRaises(worker.StopRequested):
                du.update_range(self.data,self.req,self.p,collect_games=Mock(side_effect=worker.StopRequested()),
                              completed_games=worker.completed,run_stage=Mock(),stop_exception=worker.StopRequested)
        self.p.warn.assert_not_called()

    def test_read_only_default_and_status_roundtrip(self):
        with self.assertRaises(QueryInputError):
            w.WorkflowService(self.data).start(self.req,True)
        with self.assertRaises(QueryInputError):
            w.WorkflowService(self.data,True).start(self.req,True)
        child=Mock();child.poll.return_value=None
        with patch.object(w,'DEFAULT_DATA_DIR',self.data),patch.object(w.subprocess,'Popen',return_value=child):
            service=w.WorkflowService(self.data,True)
            rid=service.start(self.req,True)
            status=service.detail(rid)[0]
            self.assertEqual((status['start_date'],status['end_date']),(self.start,self.end))
            self.assertEqual(status['date_scope'],'existing')
            with self.assertRaises(w.QueryBusy):service.start(self.req,True)
        with patch.object(worker,'DEFAULT_DATA_DIR',self.data),patch.object(worker,'execute_stage') as stage:
            self.assertEqual(worker.run_worker(self.data,rid),0)
            self.assertEqual([c.args[2] for c in stage.call_args_list],['date_update','catalog'])
            self.assertEqual(stage.call_args_list[0].args[1],self.req)

    def test_ui_when_available(self):
        from importlib.util import find_spec
        if not find_spec('dash') or not find_spec('dash_ag_grid'):
            self.skipTest('Dash dependencies absent')
        from dashboard.components.update_workflows import panel
        from dashboard.app import create_app
        self.assertIn('date-update-start',str(panel()))
        self.assertIn('date-update-scope',str(panel()))
        app=create_app()
        self.assertTrue(any('date-update-start.disabled' in k for k in app.callback_map))


if __name__=='__main__':unittest.main()
