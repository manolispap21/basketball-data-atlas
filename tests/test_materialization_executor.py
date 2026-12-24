"""Executor integration tests on fixture data; real Parquet tests when available."""
import importlib.util
import json
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import pandas as pd
from pandas.testing import assert_frame_equal
from analytics.materialization import checkpoints
from analytics.materialization.adapters import compute
from analytics.materialization.executor import run, writer_lock
from analytics.materialization.planner import build_plan, state_path
from analytics.materialization.state import State
from test_materialization_adapters import AdapterTests

# Reuse fixture setup without collecting AdapterTests a second time.
setup_fixture=AdapterTests.setUp
del AdapterTests
HAS_ARROW=importlib.util.find_spec('pyarrow') is not None


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        setup_fixture(self)
        # Only the tests use an alternative serialization codec when PyArrow is
        # absent. Production always requires Parquet, never reads pickle.
        if not HAS_ARROW:
            for name, fn in [('_write_table',lambda df,p: df.to_pickle(p)),('_read_table',pd.read_pickle)]:
                p=patch.object(checkpoints,name,fn);p.start();self.addCleanup(p.stop)

    def go(self,keys=('schedule_strength',),**kw):
        with redirect_stdout(StringIO()):return {j:s for (_,j),s in run(self.data,[1],keys,**kw).items()}

    def record(self,key='teams_box'):
        with State(state_path(self.data),readonly=True) as db:return db.get(1,key)

    def bundle(self,key='teams_box'):
        r=self.record(key);return checkpoints.inspect(self.data,1,key,r.good_fingerprint,r)

    def test_roundtrip_resume_dependencies(self):
        first=self.go(('teams_box',));self.assertEqual(first,{'teams_box':'COMPLETE'})
        orig=compute(self.data,1,'teams_box',{})
        loaded=checkpoints.load(self.bundle())
        for name,df in orig.frames.items():assert_frame_equal(df,loaded.frames[name],check_dtype=False)
        def reuse(data,comp,key,deps):
            self.assertNotEqual(key,'teams_box');return compute(data,comp,key,deps)
        with patch('analytics.materialization.executor.compute',side_effect=reuse):
            self.assertEqual(self.go(),{'teams_box':'UP_TO_DATE','players_box':'COMPLETE','scouting':'COMPLETE','schedule_strength':'COMPLETE'})
        with patch('analytics.materialization.executor.compute',side_effect=AssertionError('recomputed')):
            self.assertTrue(all(v=='UP_TO_DATE' for v in self.go().values()))
        self.assertFalse((self.data/'analytics').exists())

    def test_corruption_rebuild(self):
        self.go(('teams_box',));old=self.record();p,_=self.bundle()
        (p.parent/'team_game_stats.parquet').write_bytes(b'broken')
        self.assertEqual(self.go(('teams_box',))['teams_box'],'COMPLETE')
        self.assertNotEqual(old.receipt_path,self.record().receipt_path)
        self.bundle()

    def test_failure_retains_receipt_retry(self):
        self.go(('teams_box',));old=self.record()
        with patch('analytics.materialization.executor.compute',side_effect=RuntimeError('test')):
            self.assertEqual(self.go(('scouting',),force=True),{'teams_box':'FAILED','players_box':'BLOCKED','scouting':'BLOCKED'})
        self.assertEqual(old.receipt_path,self.record().receipt_path)
        self.assertTrue((self.data/old.receipt_path).is_file())
        self.assertEqual(self.go(('scouting',))['teams_box'],'FAILED')
        self.assertTrue(all(v=='COMPLETE' for v in self.go(('scouting',),retry_failed=True).values()))

    def test_write_failure_retains_receipt(self):
        self.go(('teams_box',));old=self.record()
        with patch.object(checkpoints,'_write_table',side_effect=OSError('disk')):
            self.assertEqual(self.go(('teams_box',),force=True)['teams_box'],'FAILED')
        self.assertEqual(old.receipt_path,self.record().receipt_path)
        self.assertTrue((self.data/old.receipt_path).exists())
        self.assertFalse(list((self.data/old.receipt_path).parent.parent.glob('.stage-*')))

    def test_interruption_recovery(self):
        self.go(('teams_box',));old=self.record()
        with patch('analytics.materialization.executor.compute',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):
            self.go(('teams_box',),force=True)
        self.assertEqual(self.record().status,'RUNNING');self.assertEqual(self.record().receipt_path,old.receipt_path)
        self.assertEqual(self.go(('teams_box',))['teams_box'],'COMPLETE')
        self.assertNotEqual(self.record().receipt_path,old.receipt_path)

    def test_unavailable_quality_cached(self):
        (self.data/'processed/1/1/box_players.csv').unlink()
        self.assertEqual(self.go(('scouting',)),{'teams_box':'COMPLETE','players_box':'UNAVAILABLE','scouting':'BLOCKED'})
        r=self.record('players_box');self.assertEqual(r.status,'UNAVAILABLE')
        result=checkpoints.load(self.bundle('players_box'))
        self.assertEqual(len(result.frames['player_analytics_quality']),2)
        with patch('analytics.materialization.executor.compute',side_effect=AssertionError('recomputed')):
            self.assertEqual(self.go(('scouting',)),{'teams_box':'UP_TO_DATE','players_box':'UNAVAILABLE','scouting':'BLOCKED'})
        self.assertEqual(r.receipt_path,self.record('players_box').receipt_path)

    def test_source_change_mid_execution(self):
        path=self.data/'processed/1/1/box_teams.csv'
        def mutate(data,comp,key,deps):
            r=compute(data,comp,key,deps);path.write_bytes(path.read_bytes()+b'\n');return r
        with patch('analytics.materialization.executor.compute',side_effect=mutate):
            self.assertEqual(self.go(('teams_box',))['teams_box'],'FAILED')
        self.assertIn('INPUTS_CHANGED',self.record().detail);self.assertIsNone(self.record().receipt_path)
        self.assertEqual(self.go(('teams_box',))['teams_box'],'COMPLETE')

    def test_lock_scope(self):
        with writer_lock(self.data),self.assertRaisesRegex(ValueError,'writer lock'):
            self.go(('teams_box',))
        with self.assertRaises(ValueError):run(self.data,[],None)
        with self.assertRaises(ValueError):run(self.data,[1],['rapm'])
        self.assertFalse(state_path(self.data).exists())

    def test_no_snapshot_no_event_publication(self):
        self.assertEqual(self.go(('lineups',)),{'lineups':'UNAVAILABLE'})
        self.assertIsNone(self.record('lineups'))

    @unittest.skipUnless(HAS_ARROW,'PyArrow required for actual Parquet roundtrip')
    def test_real_parquet_all_box_chain(self):
        from pyarrow.parquet import ParquetFile
        self.assertTrue(all(v=='COMPLETE' for v in self.go(('schedule_strength','opponents_box')).values()))
        for key in ('teams_box','players_box','scouting','schedule_strength','opponents_box'):
            path,info=self.bundle(key)
            for m in info['tables'].values():self.assertEqual(ParquetFile(path.parent/m['file']).metadata.num_rows,m['rows'])
        self.assertTrue(all(v=='UP_TO_DATE' for v in self.go(('schedule_strength','opponents_box')).values()))


if __name__=='__main__':unittest.main()
