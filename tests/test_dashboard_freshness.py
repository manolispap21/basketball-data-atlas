import hashlib
import json
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from analytics.materialization.fingerprints import FileDigests
from analytics.materialization.planner import build_plan,state_path
from analytics.materialization.state import State
from dashboard.services import freshness as f
from dashboard.services.queries import QueryBusy,QueryInputError


class FreshnessTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.data=Path(tmp.name)
        self.write('metadata/1/schedule.csv','game_id,status_code\n10,VALID\n11,INIT\n12,CLOS\n')
        for n in f.INPUT_NAMES:self.write(f'processed/1/10/{n}.csv',n+'\n1\n')
        with State(state_path(self.data)):pass

    def write(self,path,content):
        p=self.data/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf-8');return p

    def test_planner_dependency_order_and_all(self):
        r=f.FreshnessService(self.data).read('analytics',1,'scouting')
        self.assertEqual([x[0] for x in r.rows],['teams_box','players_box','scouting'])
        self.assertEqual(len(f.FreshnessService(self.data).read('analytics',1).rows),17)
        self.assertIn('output files are not fully verified',r.note)

    def test_stale_after_source_change(self):
        task=build_plan(self.data,[1],['teams_box'])[0]
        receipt=self.write('receipt.json','{}')
        with State(state_path(self.data)) as s:
            a=s.start(1,'teams_box',task.fingerprint)
            s.finish(1,'teams_box',a,'COMPLETE',receipt_path=receipt,receipt_sha256=FileDigests().file(receipt))
        svc=f.FreshnessService(self.data)
        self.assertEqual(svc.read('analytics',1,'teams_box').rows[0][1],'UP_TO_DATE')
        self.write('processed/1/10/box_teams.csv','changed')
        self.assertEqual(svc.read('analytics',1,'teams_box').rows[0][1],'STALE')

    def test_digest_matches_pipeline_contract(self):
        folder=self.data/'processed/1/10'
        hashes={n:hashlib.sha256((folder/(n+'.csv')).read_bytes()).hexdigest() for n in f.INPUT_NAMES}
        want=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
        self.assertEqual(f.game_digest(self.data,1,10,FileDigests()),(False,(),want))
        from reconstruction.pipeline import load_game
        _,_,engine_digest=load_game(1,10,self.data/'processed',self.data/'raw')
        self.assertEqual(engine_digest,want)
        raw=self.write('raw/1/10/raw.json','{}');hashes['raw']=hashlib.sha256(raw.read_bytes()).hexdigest()
        self.assertEqual(f.game_digest(self.data,1,10,FileDigests()),(True,(),hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()))
        self.write('raw/1/10/raw.json.gz','compressed example')
        self.assertNotEqual(f.game_digest(self.data,1,10,FileDigests())[2],want)

    def test_missing_and_future_games(self):
        r=f.FreshnessService(self.data).read('games',1)
        self.assertEqual([x[0] for x in r.rows],[10,12]);self.assertEqual(r.counts,{'NOT_RECONSTRUCTED':1,'MISSING_PROCESSED_INPUTS':1})
        self.assertFalse(r.rows[0][2]);self.assertIsNone(r.rows[1][-1])

    def test_classification(self):
        h='a'*64
        self.assertEqual(f.classify({'status':'REVIEW','source_sha256':h},False,(),h),'MATCHING_INPUTS')
        self.assertEqual(f.classify({'status':'SKIP','source_sha256':h},False,(),'b'*64),'INPUTS_CHANGED')
        self.assertEqual(f.classify({'status':'ERROR'},False,(),h),'EXCLUDED_OR_FAILED')
        self.assertEqual(f.classify({'status':'READY'},True,(),h),'EXCLUDED_OR_FAILED')
        self.assertEqual(f.classify({'status':'READY'},False,(),h),'NO_SOURCE_HASH')
        self.assertEqual(f.classify(None,False,('pbp',),None),'MISSING_PROCESSED_INPUTS')

    def test_game_scope_and_old_snapshot(self):
        digest=f.game_digest(self.data,1,10,FileDigests())[2]
        index={10:{'status':'REVIEW','source_sha256':digest},11:{'status':'ERROR','source_sha256':None}}
        with patch.object(f,'snapshot_index',return_value=(index,{11},'old','Old version')):
            r=f.game_check(self.data,1,FileDigests())
            self.assertEqual([x[:2] for x in r.rows],[(10,True),(11,False),(12,True)])
            self.assertEqual(r.rows[0][5],'MATCHING_INPUTS');self.assertIn('Old version',r.note)
            self.write('processed/1/10/pbp.csv','modified')
            self.assertEqual(f.game_check(self.data,1,FileDigests()).rows[0][5],'INPUTS_CHANGED')

    def test_no_manifest_and_scope_rejection(self):
        p=self.data/'analytics/reconstruction/partial/parquet/competitions/1';p.mkdir(parents=True)
        with self.assertRaises(QueryInputError):f.game_check(self.data,1,FileDigests())
        svc=f.FreshnessService(self.data)
        for args in [('unknown',1),('analytics',0),('analytics',1,'rapm_final'),('games',1,'teams_box')]:
            with self.assertRaises(QueryInputError):svc.read(*args)
        with patch.object(f,'MAX_GAMES',1):
            with self.assertRaises(QueryInputError):f.game_check(self.data,1,FileDigests())

    def test_busy_and_readonly(self):
        svc=f.FreshnessService(self.data);before=state_path(self.data).read_bytes()
        with patch.object(f,'writer_lock',side_effect=ValueError('Another materialization executor holds the writer lock')):
            with self.assertRaises(QueryBusy):svc.read('analytics',1)
        svc.read('analytics',1,'teams_box');self.assertEqual(state_path(self.data).read_bytes(),before)
        self.assertFalse((self.data/'materialized/competitions').exists())

    @skipUnless(find_spec('pyarrow'),'PyArrow absent')
    def test_real_game_manifest_and_hash(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        root=self.data/'analytics/reconstruction/partial/parquet/competitions/1';root.mkdir(parents=True)
        p=root/'game_manifest.parquet';digest=f.game_digest(self.data,1,10,FileDigests())[2]
        pq.write_table(pa.Table.from_pylist([dict(competition_id=1,game_id=10,status='REVIEW',source_sha256=digest)]),p)
        meta=dict(competition_id=1,schema_version='1.0',format='parquet',pipeline_version=f.VERSION,game_ids=[10],tables={'game_manifest':dict(file=p.name,rows=1,bytes=p.stat().st_size,sha256=FileDigests().file(p))})
        m=root/'manifest.json';m.write_text(json.dumps(meta),encoding='utf-8')
        a=root/'last_attempt.json';a.write_text(json.dumps(dict(status='PUBLISHED',manifest_sha256=FileDigests().file(m))),encoding='utf-8')
        self.assertEqual(f.game_check(self.data,1,FileDigests()).rows[0][5],'MATCHING_INPUTS')
        a.write_text(json.dumps(dict(status='FAILED')),encoding='utf-8')
        with self.assertRaises(QueryInputError):f.game_check(self.data,1,FileDigests())
        a.unlink();p.write_bytes(b'0'*p.stat().st_size)
        with self.assertRaises(QueryInputError):f.game_check(self.data,1,FileDigests())

    @skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash dependencies absent')
    def test_ui_integration(self):
        from dashboard.app import create_app
        from dashboard.layout import render_page
        from dashboard.services.catalog_status import CatalogStatusService
        from dashboard.components.freshness import render
        app=create_app();self.assertIn('freshness-result.children',app.callback_map)
        self.assertIn('freshness-load',str(render_page('/data',CatalogStatusService(self.data))))
        self.assertIn('freshness-games',str(render(f.FreshnessService(self.data).read('games',1),'games',1)))
