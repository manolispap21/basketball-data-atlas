import contextlib
from dataclasses import replace
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import pandas as pd
from analytics.materialization import batch, benchmark, checkpoints
from analytics.materialization.executor import run as serial, writer_lock
from analytics.materialization.fingerprints import engine_identity, FileDigests
from analytics.materialization.planner import state_path
from analytics.materialization.state import Record, State
from analytics.materialization.storage import publication
from test_materialization_adapters import AdapterTests

setup_fixture = AdapterTests.setUp
del AdapterTests
HAS_ARROW=importlib.util.find_spec('pyarrow') is not None


class BatchTests(unittest.TestCase):
    def setUp(self):
        setup_fixture(self)
        self.root=self.data
        if not HAS_ARROW:
            # Test only; production never uses pickle.
            for name, fn in [('_write_table',lambda df,p: df.to_pickle(p)),('_read_table',pd.read_pickle)]:
                p=patch.object(checkpoints,name,fn);p.start();self.addCleanup(p.stop)

    def plan_file(self):
        path=self.root/'plan.json';benchmark.write_json(path,benchmark.make_plan(self.data,[1]));return path

    def record(self):
        with State(state_path(self.data),readonly=True) as db:return db.get(1,'teams_box')

    def publish(self):
        with contextlib.redirect_stdout(io.StringIO()):serial(self.data,[1],['teams_box'])
        return self.record()

    def foreign(self, record):
        path=record.receipt_path.replace('\\','/') if sys.platform=='win32' else record.receipt_path.replace('/','\\')
        with State(state_path(self.data)) as db,db.db:
            db.db.execute('UPDATE jobs SET receipt_path=? WHERE competition_id=1 AND job=\'teams_box\'',(path,))
        return path

    def test_preview_eligible_and_engine_guard(self):
        path=self.plan_file()
        scope=batch.selection(self.data,path,all_eligible=True)
        self.assertEqual(scope['competition_ids'],[1]);self.assertEqual(scope['paired_box_files'],1)
        self.assertFalse(state_path(self.data).exists())
        for ids in ([2],[1,1],[]):
            with self.assertRaises(ValueError):batch.selection(self.data,path,ids)
        obj=json.loads(path.read_text());obj['engine_identity']='different';benchmark.write_json(path,obj)
        with self.assertRaisesRegex(ValueError,'ENGINE_IDENTITY_MISMATCH'):batch.selection(self.data,path,all_eligible=True)

    def test_inventory_change_and_attempts(self):
        path=self.plan_file();self.publish()
        self.assertEqual(batch.selection(self.data,path,[1])['competition_ids'],[1])
        (self.data/'processed/1/1/box_players.csv').unlink()
        with self.assertRaisesRegex(ValueError,'inventory differs'):batch.selection(self.data,path,[1])

    def test_path_preview_and_apply_keeps_fingerprint(self):
        rec=self.publish();foreign=self.foreign(rec)
        result=batch.paths(self.data);self.assertEqual(result['paths_to_normalize'],1);self.assertFalse(result['errors']);self.assertEqual(self.record().receipt_path,foreign)
        result=batch.paths(self.data,apply=True);self.assertTrue(result['applied']);self.assertEqual(self.record(),rec)
        self.assertTrue(publication(self.data,1,'teams_box').latest_attempt_matches)
        self.assertEqual(batch.paths(self.data,apply=True)['paths_to_normalize'],0)
        with patch('analytics.materialization.executor.compute',side_effect=AssertionError('recomputed')),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(serial(self.data,[1],['teams_box'])[(1,'teams_box')],'UP_TO_DATE')

    def test_corruption_blocks_migration(self):
        rec=self.publish();foreign=self.foreign(rec)
        (self.data/rec.receipt_path).write_text('corrupt',encoding='utf-8')
        result=batch.paths(self.data,apply=True);self.assertTrue(result['errors']);self.assertFalse(result['applied']);self.assertEqual(self.record().receipt_path,foreign)

    def test_reject_unsafe_paths(self):
        rec=Record(1,'teams_box','COMPLETE','f','a','','now','f','x','h')
        for path in ('../receipt.json','C:\\materialized\\receipt.json','/materialized/receipt.json','materialized/competitions/2/teams_box/versions/'+'a'*32+'/receipt.json','materialized\\competitions/1/teams_box/versions/'+'a'*32+'/receipt.json'):
            with self.assertRaises(ValueError):batch.native_receipt(replace(rec,receipt_path=path))
        with self.assertRaises(ValueError):batch.native_receipt(replace(rec,receipt_path=None))

    @unittest.skipUnless(sys.platform=='linux','Linux fork integration')
    def test_lock_compatible(self):
        with batch._linux_lock(self.data):
            with self.assertRaises(ValueError):
                with writer_lock(self.data):pass
        with writer_lock(self.data):
            with self.assertRaises(ValueError):
                with batch._linux_lock(self.data):pass

    @unittest.skipUnless(sys.platform=='linux','Linux fork integration')
    def test_real_two_competition_run_and_resume(self):
        for rel in ('metadata','processed'):
            for file in (self.data/rel/'1').rglob('*.csv'):
                frame=pd.read_csv(file)
                for col in ('competition_id','competition_competition_id'):
                    if col in frame:frame[col]=2
                dest=self.data/rel/'2'/file.relative_to(self.data/rel/'1');dest.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(dest,index=False)
        path=self.plan_file()
        with contextlib.redirect_stdout(io.StringIO()):
            report=batch.run(self.data,path,self.root/'report1',all_eligible=True,workers=2)
        self.assertTrue(report['complete']);self.assertEqual(len(report['results']),2)
        self.assertEqual(report['job_counts'].get('COMPLETE'),10) # five box-only jobs per comp
        self.assertEqual(report['job_counts'].get('FAILED',0),0)
        self.assertEqual(report['job_counts'].get('BLOCKED'),2) # full players depend on missing snapshot
        for c in (1,2):self.assertTrue(publication(self.data,c,'teams_box').latest_attempt_matches)
        with contextlib.redirect_stdout(io.StringIO()):
            report2=batch.run(self.data,path,self.root/'report2',all_eligible=True,workers=2)
        self.assertEqual(report2['job_counts'].get('UP_TO_DATE'),10)
        self.assertEqual(report2['job_counts'].get('COMPLETE',0),0)

    @unittest.skipUnless(sys.platform=='linux','Linux fork integration')
    def test_abrupt_worker_exit_and_recovery(self):
        import os
        path=self.plan_file()
        with patch('analytics.materialization.executor.compute',side_effect=lambda *a,**k:os._exit(7)),contextlib.redirect_stdout(io.StringIO()):
            first=batch.run(self.data,path,self.root/'crashed',all_eligible=True,workers=1)
        self.assertEqual(first['review_competitions'],[1]);self.assertEqual(first['results'][0]['exit_code'],7)
        self.assertEqual(first['results'][0]['error'],'MISSING_WORKER_REPORT')
        self.assertEqual(self.record().status,'RUNNING')
        with contextlib.redirect_stdout(io.StringIO()):
            second=batch.run(self.data,path,self.root/'recovered',all_eligible=True,workers=1)
        self.assertEqual(second['job_counts'].get('COMPLETE'),5)
        self.assertEqual(self.record().status,'COMPLETE')

    def test_subpackage_does_not_change_engine(self):
        p=self.root/'engine';(p/'materialization').mkdir(parents=True)
        (p/'materialization'/'executor.py').write_text('x=1');old=engine_identity(FileDigests(),p)
        (p/'materialization'/'batch').mkdir();(p/'materialization'/'batch'/'__init__.py').write_text('x=2')
        self.assertEqual(old,engine_identity(FileDigests(),p))
