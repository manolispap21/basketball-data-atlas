"""Fresh-dataset workflow tests; remote provider calls are mocked."""
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock, patch

import pandas as pd
import config
from analytics.materialization.planner import state_path
from analytics.materialization.state import State
from dashboard.services import update_workflows as w
from dashboard import update_worker as worker
from dashboard.services.queries import QueryInputError
from scripts.demo.simulator import games, COMPETITION_ID
from collectors.raw_storage import write_gzip


class FirstImportTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name).resolve()/'data'
        self.req=w.request_from_ui('import_competition',str(COMPETITION_ID),None,True)
        self.service=w.WorkflowService(self.data,True)
        self.child=Mock()
        self.child.poll.return_value=None

    def launch(self,req):
        with patch.object(w,'DEFAULT_DATA_DIR',self.data),patch.object(w.subprocess,'Popen',return_value=self.child):
            return self.service.start(req,True)

    def test_explicit_scope_and_write_gates(self):
        self.assertTrue(self.req.can_initialize)
        self.assertEqual(self.req.stages,w.Request('update',1).stages)
        self.assertTrue(w.date_request(date.today().isoformat(),'discovered').can_initialize)
        self.assertFalse(w.date_request(date.today().isoformat()).can_initialize)
        self.assertFalse(w.Request('update',1).can_initialize)
        for value in ('0','../','2147483648',None):
            with self.assertRaises(QueryInputError):
                w.request_from_ui('import_competition',value,None,True)
        with patch.object(w,'DEFAULT_DATA_DIR',self.data):
            with self.assertRaises(QueryInputError):
                w.WorkflowService(self.data).start(self.req,True)
            with self.assertRaises(QueryInputError):
                self.service.start(self.req,False)
            with self.assertRaises(QueryInputError):
                self.service.start(w.date_request(date.today().isoformat()),True)
        with self.assertRaises(QueryInputError):
            self.service.start(self.req,True)
        self.assertFalse(self.data.exists())

    @unittest.skipUnless(find_spec('pyarrow'),'PyArrow absent')
    def test_discovered_scope_initializes_state_and_runs_stages(self):
        req=w.date_request(date.today().isoformat(),'discovered')
        rid=self.launch(req)
        self.assertFalse(state_path(self.data).exists())
        def execute(data,request,stage,progress):
            self.assertTrue(state_path(data).is_file())
            with State(state_path(data),readonly=True) as db:
                self.assertIsNone(db.get(1,'teams_box'))
        with patch.object(worker,'DEFAULT_DATA_DIR',self.data),patch.object(worker,'execute_stage',side_effect=execute) as stages:
            self.assertEqual(worker.run_worker(self.data,rid),0)
        self.assertEqual([x.args[2] for x in stages.call_args_list],['date_update','catalog'])

    @unittest.skipUnless(find_spec('pyarrow'),'PyArrow absent')
    def test_first_discovery_with_no_results_does_not_publish_empty_catalog(self):
        req=w.date_request(date.today().isoformat(),'discovered')
        rid=self.launch(req)
        modules={'collectors.competitions':SimpleNamespace(discover_competitions=Mock(return_value=[])),
                 'collectors.schedules':SimpleNamespace(get_schedule=Mock())}
        with patch.dict('sys.modules',modules),patch.object(worker,'DEFAULT_DATA_DIR',self.data),patch('dashboard.date_update.time.sleep'):
            self.assertEqual(worker.run_worker(self.data,rid),0)
        status=self.service.detail(rid)[0]
        self.assertEqual(status['status'],'COMPLETED_WITH_WARNINGS')
        self.assertFalse((state_path(self.data).parent/'global_catalog.json').exists())
        self.assertTrue(any('No competition schedules discovered' in v for v in status['warnings']))
        modules['collectors.schedules'].get_schedule.assert_not_called()

    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash dependencies absent')
    def test_ui_registration(self):
        from dashboard.components.update_workflows import panel
        from dashboard.app import create_app
        self.assertIn('workflow-import-id',str(panel()))
        self.assertIn('import_competition',str(panel()))
        self.assertTrue(any('workflow-import-field.hidden' in k for k in create_app().callback_map))

    @unittest.skipUnless(find_spec('pyarrow'),'PyArrow absent')
    def test_missing_state_with_previous_publication_rejected(self):
        path=state_path(self.data).parent/'global_catalog.json'
        path.parent.mkdir(parents=True)
        path.write_text('existing publication',encoding='utf-8')
        with self.assertRaisesRegex(QueryInputError,'Restore the existing state'):
            worker.initialize_dataset(self.data,self.req)
        self.assertEqual(path.read_text(encoding='utf-8'),'existing publication')
        self.assertFalse(state_path(self.data).exists())

    def test_schedule_validation(self):
        worker.validate_import_schedule(pd.DataFrame({'competition_discipline':['Basketball'],'competition_competition_id':[1]}),1)
        for frame in (pd.DataFrame({'competition_discipline':['3x3']}),
                      pd.DataFrame({'competition_competition_id':[2]})):
            with self.assertRaises(QueryInputError):
                worker.validate_import_schedule(frame,1)

    @unittest.skipUnless(find_spec('pyarrow'),'PyArrow absent')
    def test_first_import_from_empty_folder_to_published_catalog(self):
        raw,row,truth=next(games())
        gid=truth['game_id']
        def schedule(comp,overwrite):
            self.assertEqual((comp,overwrite),(COMPETITION_ID,True))
            frame=pd.DataFrame([row])
            path=self.data/'metadata'/str(comp)/'schedule.csv'
            path.parent.mkdir(parents=True,exist_ok=True)
            frame.to_csv(path,index=False,encoding='utf-8-sig')
            return frame
        def download(comp,game,overwrite=False):
            self.assertEqual((comp,game,overwrite),(COMPETITION_ID,gid,False))
            write_gzip(self.data/'raw'/str(comp)/str(game)/'raw.json.gz',
                       json.dumps(raw,allow_nan=False).encode('utf-8'))
        rid=self.launch(self.req)
        modules={'collectors.schedules':SimpleNamespace(get_schedule=Mock(side_effect=schedule)),
                 'collectors.games':SimpleNamespace(download_game=Mock(side_effect=download))}
        with patch.dict('sys.modules',modules),patch.object(config,'RAW_DIR',self.data/'raw'),patch.object(config,'PROCESSED_DIR',self.data/'processed'),patch.object(worker,'DEFAULT_DATA_DIR',self.data):
            rc=worker.run_worker(self.data,rid)
        status=self.service.detail(rid)[0]
        self.assertEqual(rc,0,status['message'])
        self.assertEqual(status['completed'],5)
        self.assertIn(status['status'],('SUCCEEDED','COMPLETED_WITH_WARNINGS'))
        report=json.loads((state_path(self.data).parent/'global_catalog.json').read_text(encoding='utf-8'))
        self.assertEqual(report['summary']['competitions'],1)
        self.assertEqual(report['summary']['games'],1)
        self.assertEqual(report['summary']['errors'],0)
        self.assertTrue((self.data/'processed'/str(COMPETITION_ID)/str(gid)/'box_players.csv').is_file())


if __name__=='__main__':unittest.main()
