"""Global catalog integration tests using existing executor fixtures."""
from contextlib import redirect_stdout
from io import StringIO
import json
from unittest import TestCase
from unittest.mock import patch
from analytics.materialization import catalog, storage
from analytics.materialization.executor import run, writer_lock
from analytics.materialization.fingerprints import engine_identity, FileDigests
from test_materialization_executor import ExecutorTests

setup_fixture=ExecutorTests.setUp
del ExecutorTests


class CatalogTests(TestCase):
    def setUp(self): setup_fixture(self)

    def go(self,keys=('players_box',),**kw):
        with redirect_stdout(StringIO()): return run(self.data,[1],keys,**kw)

    def jobs(self,r): return {j['job']:j for j in r['jobs'] if j['competition_id']==1}

    def test_schedule_only(self):
        r=catalog.build(self.data)
        self.assertEqual(r['summary']['competitions'],1)
        self.assertEqual(r['summary']['games'],1)
        self.assertEqual(r['summary']['job_availability'],{'NOT_MATERIALIZED':17})
        self.assertFalse(catalog.catalog_path(self.data).exists())
        self.assertEqual(r['competitions'][0]['completed_games'],1)

    def test_published_entities_and_quality(self):
        self.go()
        with patch('analytics.materialization.executor.compute',side_effect=AssertionError('recomputed')):
            r=catalog.build(self.data,[1])
        self.assertEqual(len(r['teams']),2);self.assertEqual(len(r['players']),2)
        self.assertEqual(self.jobs(r)['players_box']['availability'],'COMPLETE')
        self.assertEqual(r['source_freshness'],'NOT_CHECKED')
        self.assertTrue(r['quality'])
        self.assertTrue(all(sum(c['rows'] for c in q['counts'])==q['total_rows'] for q in r['quality']))
        self.assertEqual(r['errors'],[])

    def test_unavailable_not_empty_not_materialized(self):
        (self.data/'processed/1/1/box_players.csv').unlink()
        self.go(); r=catalog.build(self.data)
        j=self.jobs(r);self.assertEqual(j['players_box']['availability'],'UNAVAILABLE')
        self.assertEqual(j['lineups']['availability'],'NOT_MATERIALIZED')
        t={t['table']:t for t in r['tables'] if t['job']=='players_box'}
        self.assertEqual(t['player_game_stats']['availability'],'UNAVAILABLE')
        self.assertEqual(t['player_analytics_quality']['availability'],'DIAGNOSTIC')
        self.assertFalse(r['players']);self.assertTrue(any(q['job']=='players_box' for q in r['quality']))

    def test_previous_and_corrupt_publications(self):
        self.go(('teams_box',)); pub=storage.publication(self.data,1,'teams_box')
        with patch('analytics.materialization.executor.compute',side_effect=RuntimeError('test')):
            self.go(('teams_box',),force=True)
        r=catalog.build(self.data);j=self.jobs(r)['teams_box']
        self.assertEqual(j['availability'],'PREVIOUS_ONLY');self.assertEqual(j['attempt_status'],'FAILED')
        self.assertFalse(r['teams'])
        (pub.path.parent/'team_game_stats.parquet').write_bytes(b'bad')
        r=catalog.build(self.data);self.assertEqual(self.jobs(r)['teams_box']['availability'],'INVALID_PUBLICATION')
        self.assertTrue(r['errors'])

    def test_empty_optional_table(self):
        self.go(('opponents_box',));r=catalog.build(self.data)
        t={t['table']:t for t in r['tables'] if t['job']=='opponents_box'}
        self.assertEqual(t['lineup_shooting_game_stats']['availability'],'EMPTY')
        self.assertEqual(self.jobs(r)['opponents_box']['availability'],'COMPLETE')

    def test_snapshot_metadata_not_verified(self):
        p=self.data/'analytics/reconstruction/partial/parquet/competitions/1';p.mkdir(parents=True)
        (p/'manifest.json').write_text(json.dumps(dict(competition_id=1,schema_version='1.0',format='parquet',game_ids=[1],status_counts={'SKIP':1})))
        r=catalog.build(self.data); self.assertEqual(r['competitions'][0]['snapshot_status'],'MANIFEST_ONLY')
        self.assertEqual(r['summary']['snapshot_manifests'],1)
        self.assertEqual(self.jobs(r)['lineups']['availability'],'NOT_MATERIALIZED')

    def test_atomic_snapshot_and_scope(self):
        self.go();r=catalog.build(self.data,write=True);path=catalog.catalog_path(self.data);old=path.read_bytes()
        self.assertEqual(catalog.load(self.data),r)
        with self.assertRaises(ValueError):catalog.build(self.data,[1],write=True)
        with patch('analytics.materialization.catalog.os.replace',side_effect=OSError('disk')):
            with self.assertRaises(OSError):catalog.build(self.data,write=True)
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual(list(path.parent.glob('.catalog-*')),[])

    def test_lock_and_fingerprint(self):
        files=FileDigests();engine_identity(files)
        self.assertFalse(any('catalog' in p.parts for p,_ in files.cache))
        with writer_lock(self.data):
            with self.assertRaisesRegex(ValueError,'writer lock'):catalog.build(self.data)
        with self.assertRaisesRegex(ValueError,'Unknown competition'):catalog.build(self.data,[999])

    def test_invalid_schedule_is_explicit(self):
        (self.data/'metadata/1/schedule.csv').write_text('game_id,status_code\n1,VALID\n')
        r=catalog.build(self.data)
        self.assertEqual(r['competitions'][0]['schedule_status'],'INVALID')
        self.assertFalse(r['games'])
        self.assertEqual(r['errors'][0]['source'],'schedule')

    def test_index_decode_error_reported(self):
        self.go(('teams_box',))
        with patch('analytics.materialization.catalog._read',side_effect=ValueError('decode')):
            r=catalog.build(self.data)
        self.assertFalse(r['teams'])
        self.assertTrue(r['errors'])
        self.assertTrue(any(t.get('index_error')=='decode' for t in r['tables']))
