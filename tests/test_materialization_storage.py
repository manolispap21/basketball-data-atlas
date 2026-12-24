"""Storage management integration tests; reuse the executor's test codec fallback."""
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch
from analytics.materialization import storage
from analytics.materialization.executor import run, writer_lock
from analytics.materialization.fingerprints import engine_identity, FileDigests
from analytics.materialization.planner import state_path, build_plan
from analytics.materialization.state import State
from test_materialization_executor import ExecutorTests

setup_fixture = ExecutorTests.setUp
del ExecutorTests


class StorageTests(unittest.TestCase):
    def setUp(self):
        setup_fixture(self)

    def go(self, keys=('teams_box',), **kwargs):
        with redirect_stdout(StringIO()):
            return run(self.data,[1],keys,**kwargs)

    def pub(self, key='teams_box', **kwargs):
        return storage.publication(self.data,1,key,**kwargs)

    def test_empty_inventory_readonly(self):
        r=storage.inventory(self.data)
        self.assertEqual(r['summary']['jobs'],0)
        self.assertFalse((self.data/'materialized').exists())
        with self.assertRaises(storage.StorageError): storage.read_table(self.data,1,'teams_box','team_game_stats')
        self.assertFalse((self.data/'materialized').exists())

    def test_current_read_and_metadata(self):
        self.go()
        p=self.pub(); self.assertTrue(p.latest_attempt_matches)
        frame,info=storage.read_table(self.data,1,'teams_box','team_game_stats')
        self.assertEqual(len(frame),p.receipt['tables']['team_game_stats']['rows'])
        self.assertEqual(info.summary()['source_freshness'],'NOT_CHECKED')
        self.assertEqual(storage.inventory(self.data)['summary']['verified_publications'],1)
        with self.assertRaises(storage.StorageError):storage.read_table(self.data,1,'teams_box','../receipt.json')

    def test_previous_publication_explicit(self):
        self.go(); old=self.pub()
        with patch('analytics.materialization.executor.compute',side_effect=RuntimeError('test')):
            self.go(force=True)
        with self.assertRaisesRegex(storage.StorageError,'allow_previous'):self.pub()
        p=self.pub(allow_previous=True)
        self.assertEqual(p.path,old.path);self.assertEqual(p.record.status,'FAILED')
        self.assertFalse(p.latest_attempt_matches)
        self.assertEqual(p.receipt['status'],'COMPLETE')
        self.assertEqual(storage.inventory(self.data)['summary']['prune_candidates'],0)

    def test_unavailable_diagnostic(self):
        (self.data/'processed/1/1/box_players.csv').unlink()
        self.go(('players_box',))
        self.assertEqual(self.pub('players_box').receipt['status'],'UNAVAILABLE')
        args=(self.data,1,'players_box','player_analytics_quality')
        with self.assertRaisesRegex(storage.StorageError,'allow_unavailable'):storage.read_table(*args)
        frame,_=storage.read_table(*args,allow_unavailable=True)
        self.assertEqual(len(frame),2)

    def test_corruption_detected(self):
        self.go(); old=self.pub();self.go(force=True);p=self.pub()
        (p.path.parent/'team_game_stats.parquet').write_bytes(b'broken')
        with self.assertRaises(storage.StorageError):self.pub()
        r=storage.inventory(self.data,keep_previous=0)
        self.assertEqual(r['summary']['prune_candidates'],0)
        self.assertEqual({v['status'] for v in r['versions']},{'CURRENT_INVALID','UNREFERENCED'})
        self.assertTrue(old.path.exists())
        with self.assertRaisesRegex(storage.StorageError,'inventory errors'):
            storage.prune(self.data,[1],keep_previous=0,apply=True)

    def test_prune_dry_run_and_retention(self):
        self.go(); old=self.pub();self.go(force=True); middle=self.pub();self.go(force=True); current=self.pub()
        r=storage.prune(self.data,[1]);self.assertEqual(r['summary']['prune_candidates'],1)
        self.assertTrue(old.path.exists())
        r=storage.prune(self.data,[1],apply=True)
        self.assertEqual(len(r['deleted']),1);self.assertFalse(old.path.exists())
        self.assertTrue(middle.path.exists());self.assertTrue(current.path.exists())
        self.assertEqual(self.pub().path,current.path)
        self.assertEqual(build_plan(self.data,[1],['teams_box'])[0].status,'UP_TO_DATE')

    def test_protect_unknown_staging_and_invalid(self):
        self.go();old=self.pub();self.go(force=True);current=self.pub()
        root=current.path.parent.parent
        stage=root/'.stage-old';stage.mkdir();(stage/'partial').write_text('partial')
        strange=root/'unknown';strange.mkdir()
        (old.path.parent/'extra.txt').write_text('unexpected')
        r=storage.prune(self.data,[1],keep_previous=0,apply=True)
        self.assertEqual(r['deleted'],[])
        self.assertTrue(stage.exists() and strange.exists() and old.path.exists())

    def test_no_pointer_protects_orphan(self):
        self.go();p=self.pub()
        with State(state_path(self.data)) as db,db.db:
            db.db.execute('DELETE FROM jobs')
        r=storage.inventory(self.data,keep_previous=0)
        self.assertEqual(r['summary']['prune_candidates'],0)
        self.assertEqual(r['versions'][0]['status'],'UNREFERENCED')
        self.assertTrue(p.path.exists())

    def test_scope_and_lock(self):
        self.go()
        with self.assertRaises(storage.StorageError):storage.prune(self.data,None,apply=True)
        self.assertEqual(storage.inventory(self.data,[2])['summary']['jobs'],0)
        with writer_lock(self.data):
            with self.assertRaisesRegex(ValueError,'writer lock'):storage.prune(self.data,[1],apply=True)
            with self.assertRaisesRegex(ValueError,'writer lock'):storage.read_table(self.data,1,'teams_box','team_game_stats')

    def test_read_only_storage_package_does_not_invalidate_engine(self):
        # engine_identity hashes top-level analytics and materialization *.py,
        # not nested storage reader code. Preserve previously published hashes.
        package=Path(storage.__file__).resolve().parents[2]
        files=FileDigests();before=engine_identity(files,package)
        self.assertFalse(any('storage' in k[0].relative_to(package).parts for k in files.cache))
        self.assertEqual(before,engine_identity(FileDigests(),package))


if __name__=='__main__':unittest.main()
