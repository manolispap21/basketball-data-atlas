import json
from datetime import datetime, timezone, timedelta
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from dashboard.services import update_workflows as w
from dashboard import update_worker as worker
from dashboard.services.queries import QueryInputError, QueryBusy


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name).resolve();w.root(self.data).mkdir()

    def seed(self,req=None,**changes):
        req=req or w.Request('offline_update',1)
        rid='a'*32;folder=w.run_folder(self.data,rid);folder.mkdir()
        r=dict(id=rid,status='STARTING',created=w.now(),updated=w.now(),workflow=req.workflow,competition=req.competition,game=req.game,retry_failed=req.retry_failed,stages=list(req.stages),completed=0,stage=None,game_done=0,game_total=0,message='Starting',warnings=[])
        r.update(changes);w.save_status(folder,r);return folder,r

    def test_request_allowlist_and_scope(self):
        self.assertEqual(w.request_from_ui('refresh_game','1','10',False),w.Request('refresh_game',1,10))
        self.assertEqual(w.request_from_ui('catalog','1',None,False).competition,None)
        self.assertEqual(w.Request('update',1).stages,('schedule','collect','reconstruct','analytics','catalog'))
        self.assertEqual(w.Request('offline_update',1).stages,('reconstruct','analytics','catalog'))
        for args in [('unknown',1),('analytics',True),('analytics',0),('catalog',1),('refresh_game',1),('analytics',1,2),('collect',1,None,True),('analytics',1,None,'true')]:
            with self.subTest(args=args),self.assertRaises(QueryInputError):w.Request(*args)
        with self.assertRaises(QueryInputError):w.run_folder(self.data,'../outside')

    def test_read_only_and_confirmation(self):
        for service,confirm in [(w.WorkflowService(self.data),True),(w.WorkflowService(self.data,True),False)]:
            with self.assertRaises(QueryInputError):service.start(w.Request('catalog',None),confirm)
        with self.assertRaises(QueryInputError):w.WorkflowService(self.data,True).start(w.Request('update',1),True)
        self.assertEqual(list(w.root(self.data).iterdir()),[])

    def test_launch_command_no_shell_and_prevent_double_launch(self):
        child=Mock();child.poll.return_value=None
        service=w.WorkflowService(self.data,True)
        with patch.object(w.subprocess,'Popen',return_value=child) as popen:
            rid=service.start(w.Request('offline_update',1),True)
            argv=popen.call_args.args[0];kwargs=popen.call_args.kwargs
            self.assertEqual(argv,[w.sys.executable,'-u','-m','dashboard.update_worker','--data-dir',str(self.data),'--run-id',rid]);self.assertNotIn('shell',kwargs)
            self.assertEqual(service.detail(rid)[0]['status'],'STARTING')
            with self.assertRaises(QueryBusy):service.start(w.Request('catalog',None),True)
            with self.assertRaises(QueryBusy):w.WorkflowService(self.data,True).start(w.Request('catalog',None),True)
            self.assertEqual(popen.call_count,1)

    def test_launch_failure_is_persisted(self):
        service=w.WorkflowService(self.data,True)
        with patch.object(w.subprocess,'Popen',side_effect=OSError('launch error')),self.assertRaises(OSError):service.start(w.Request('catalog',None),True)
        self.assertEqual(service.history()[0]['status'],'FAILED')
        self.assertIn('launch error',service.history()[0]['message'])

    def test_worker_stages_and_warning(self):
        f,r=self.seed();seen=[]
        def execute(data,req,stage,progress):
            seen.append(stage);self.assertEqual(w.read_status(f)['stage'],stage)
            if stage=='analytics':progress.warn('missing optional data')
        with patch.object(worker,'execute_stage',side_effect=execute):self.assertEqual(worker.run_worker(self.data,r['id']),0)
        out=w.read_status(f);self.assertEqual(seen,r['stages']);self.assertEqual(out['completed'],3);self.assertEqual(out['status'],'COMPLETED_WITH_WARNINGS');self.assertEqual(out['warnings'],['missing optional data'])

    def test_worker_failure_stops_downstream(self):
        f,r=self.seed();seen=[]
        def execute(data,req,stage,progress):
            seen.append(stage)
            if stage=='analytics':raise ValueError('bad data')
        with patch.object(worker,'execute_stage',side_effect=execute),patch.object(worker.traceback,'print_exc'):self.assertEqual(worker.run_worker(self.data,r['id']),1)
        out=w.read_status(f);self.assertEqual(seen,['reconstruct','analytics']);self.assertEqual(out['completed'],1);self.assertEqual(out['status'],'FAILED');self.assertIn('bad data',out['message'])

    def test_safe_stop_after_stage(self):
        f,r=self.seed();seen=[]
        def execute(data,req,stage,progress):
            seen.append(stage);w.WorkflowService(self.data,True).stop(r['id'])
        with patch.object(worker,'execute_stage',side_effect=execute):self.assertEqual(worker.run_worker(self.data,r['id']),2)
        self.assertEqual(seen,['reconstruct']);self.assertEqual(w.read_status(f)['status'],'STOPPED');self.assertEqual(w.read_status(f)['completed'],1)

    def test_stale_running_and_starting(self):
        f,r=self.seed(status='RUNNING');self.assertEqual(w.observed_status(f)['status'],'INTERRUPTED')
        with w.exclusive(f/'owner.lock'):self.assertEqual(w.observed_status(f)['status'],'RUNNING')
        r.update(status='STARTING',created=(datetime.now(timezone.utc)-timedelta(seconds=w.START_GRACE+10)).isoformat());w.save_status(f,r)
        self.assertEqual(w.observed_status(f)['status'],'INTERRUPTED')
        with patch.object(worker,'execute_stage') as call,patch.object(worker.traceback,'print_exc'):
            self.assertEqual(worker.run_worker(self.data,r['id']),1);call.assert_not_called()

    def test_worker_global_lock_conflict(self):
        f,r=self.seed()
        with w.exclusive(w.root(self.data)/'workflow.lock'),patch.object(worker,'execute_stage') as call,patch.object(worker.traceback,'print_exc'):
            self.assertEqual(worker.run_worker(self.data,r['id']),1);call.assert_not_called()
        self.assertEqual(w.read_status(f)['status'],'FAILED')

    def test_log_tail_and_history(self):
        f,r=self.seed(status='SUCCEEDED');log=f/'execution.log';log.write_bytes(b'old\n'*20000+b'last line\n')
        service=w.WorkflowService(self.data)
        status,tail=service.detail(r['id']);self.assertIn('Earlier output omitted',tail);self.assertTrue(tail.endswith('last line\n'));self.assertLess(len(tail),w.MAX_LOG_BYTES+100);self.assertEqual(service.history(),[status]);self.assertGreater(log.stat().st_size,w.MAX_LOG_BYTES)

    def test_completed_scores_and_status(self):
        p=self.data/'metadata/1/schedule.csv';p.parent.mkdir(parents=True)
        p.write_text('game_id,status_code,team_a_score,team_b_score\n1,VALID,80,70\n2,INIT,,\n3,CLOS,78,79\n4,VALID,,\n',encoding='utf-8')
        self.assertEqual(worker.completed(self.data,1),(1,3))
        with patch.object(worker,'MAX_GAMES',1),self.assertRaises(QueryInputError):worker.completed(self.data,1)

    def test_offline_worker_uses_existing_engine_parameters(self):
        f,r=self.seed();p=worker.Progress(f,r)
        with patch('reconstruction.pipeline.discover_games',return_value=[(1,10)]),patch('reconstruction.pipeline.run_batch',return_value=0) as run:
            m=self.data/'analytics/reconstruction/partial/parquet/competitions/1/manifest.json';m.parent.mkdir(parents=True);m.write_text(json.dumps({'excluded_game_ids':[10],'possession_only_game_ids':[]}))
            worker.execute_stage(self.data,w.Request('offline_update',1),'reconstruct',p)
            run.assert_called_once_with(1,allow_partial=True,processed_root=self.data/'processed',raw_root=self.data/'raw',output_root=self.data/'analytics/reconstruction')
            self.assertTrue(p.status['warnings'])

    def test_collection_skips_existing_and_refreshes_explicit_game(self):
        import pandas as pd
        f,r=self.seed();p=worker.Progress(f,r)
        raw=self.data/'raw/1/10/raw.json';raw.parent.mkdir(parents=True);raw.write_text('{}')
        folder=self.data/'processed/1/10';folder.mkdir(parents=True)
        for name in worker.INPUT_NAMES:(folder/(name+'.csv')).write_text('fixture')
        with patch.object(worker,'completed',return_value=(10,11)),patch('collectors.games.download_game') as download,patch('processing.parsers.process_game',return_value={'box':pd.DataFrame({'a':[1]})}) as process:
            worker.collect(self.data,w.Request('collect',1),'collect',p)
            download.assert_called_once_with(1,11,overwrite=False);process.assert_called_once_with(1,11)
            download.reset_mock();process.reset_mock()
            worker.collect(self.data,w.Request('refresh_game',1,10),'refresh_game',p)
            download.assert_called_once_with(1,10,overwrite=True);process.assert_called_once_with(1,10)
            self.assertEqual(p.status['game_done'],1)

    def test_real_worker_catalog_success_and_failure(self):
        service=w.WorkflowService(self.data,True)
        rid=service.start(w.Request('catalog',None),True);child=service._children[rid]
        try:self.assertEqual(child.wait(timeout=60),1)
        finally:
            if child.poll() is None:child.kill();child.wait()
        status,log=service.detail(rid);self.assertEqual(status['status'],'FAILED');self.assertIn('Traceback',log)
        p=self.data/'metadata/1/schedule.csv';p.parent.mkdir(parents=True)
        p.write_text('competition_competition_id,game_id,status_code,team_a_score,team_b_score\n1,10,VALID,80,70\n',encoding='utf-8')
        rid=service.start(w.Request('catalog',None),True);child=service._children[rid]
        try:self.assertEqual(child.wait(timeout=60),0)
        finally:
            if child.poll() is None:child.kill();child.wait()
        status,log=service.detail(rid);self.assertEqual(status['status'],'SUCCEEDED');self.assertIn('Published global catalog',log)
        report=json.loads((self.data/'materialized/catalog/global_catalog.json').read_text(encoding='utf-8'));self.assertEqual(report['summary']['games'],1)

    @unittest.skipUnless(find_spec('pyarrow'),'PyArrow absent')
    def test_executor_no_force_and_explicit_rapm(self):
        from analytics.materialization.planner import state_path
        s=state_path(self.data);s.parent.mkdir(parents=True);s.touch()
        f,r=self.seed();p=worker.Progress(f,r)
        with patch('analytics.materialization.executor.run',return_value={(1,'teams_box'):'UP_TO_DATE'}) as run:
            worker.execute_stage(self.data,w.Request('analytics',1,None,True),'analytics',p)
            run.assert_called_once_with(self.data,[1],None,retry_failed=True,allow_selective=False)
            run.reset_mock();worker.execute_stage(self.data,w.Request('rapm',1),'rapm',p)
            run.assert_called_once_with(self.data,[1],['rapm'],retry_failed=False,allow_selective=True)
            run.return_value={(1,'rapm'):'BLOCKED'}
            with self.assertRaises(ValueError):worker.execute_stage(self.data,w.Request('rapm',1),'rapm',p)

    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash dependencies absent')
    def test_ui_integration(self):
        from dashboard.app import create_app
        from dashboard.layout import render_page
        from dashboard.services.catalog_status import CatalogStatusService
        from dashboard.components.update_workflows import render_detail
        app=create_app();self.assertTrue(any('workflow-feedback.children' in k for k in app.callback_map));self.assertIn('workflow-start',str(render_page('/data',CatalogStatusService(self.data))))
        f,r=self.seed();self.assertIn('0/3 stages complete',str(render_detail(r,'sample log')))

if __name__=='__main__':unittest.main()
