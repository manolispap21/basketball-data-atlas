import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import shutil

import pandas as pd
from analytics.materialization import multi_rapm as m, catalog, access
from analytics.materialization.fingerprints import engine_identity, FileDigests


class MultiRapmIndexTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name).resolve()/'data'; self.data.mkdir()
        self.cohort=dict(gender='Men',age='Senior',type='National Teams',discipline='Basketball',official='Official')
        self.root=self.make('run',self.cohort)

    def make(self,name,cohort):
        root=self.data/'materialized/multi_rapm'/name
        for stage in ('sample','experiment','final'): (root/stage).mkdir(parents=True)
        def manifest(stage,**kw):
            p=root/stage/'manifest.json';p.write_text(json.dumps(dict(schema_version='1.0',cohort=cohort,**kw)),encoding='utf-8');return m.sha(p)
        sm=manifest('sample',format='parquet',sample='SUPPORTED_FULL_TEN_EVENT_CHECKED',games=5,possessions=40,competitions=[{}])
        pd.DataFrame({'a':[1]}).to_csv(root/'experiment/temporal_test_metrics.csv',index=False)
        em=manifest('experiment',selection='VALIDATION_ONLY',sample_manifest_sha256=sm,end_exclusive='2026-01-01',validation_start='2024-01-01',test_start='2025-01-01',rows={'temporal_test_metrics':1})
        frames={'final_player_ratings':pd.DataFrame({'player_id':[1,1,2],'window':['2Y','ALL','ALL'],'as_of_exclusive':['2026-01-01']*3,'rapm_net':[1.,2.,3.]}),
                'holdout_common_sample_diagnostics':pd.DataFrame({'subset':['ALL','RAPM_FULLY_KNOWN'],'coverage_pct':[100.,0.],'rapm_rmse':[1.,None]}),
                'validation_learning_curve':pd.DataFrame({'a':[1]}),'final_model_summary':pd.DataFrame({'window':['2Y']})}
        for name,frame in frames.items():frame.to_csv(root/'final'/(name+'.csv'),index=False)
        manifest('final',selection='FROZEN_VALIDATION_ONLY',sample_manifest_sha256=sm,experiment_manifest_sha256=em,as_of_exclusive='2026-01-01',primary_window='2Y',bootstrap_repeats=100,rows={k:len(v) for k,v in frames.items()})
        return root

    def test_registration_lookup_and_diagnostics(self):
        self.assertEqual(m.player(self.data,self.cohort,1)['status'],'NOT_PUBLISHED')
        r=m.register(self.data,[self.root],expected_count=1);self.assertEqual(m.load(self.data),r)
        s=m.player(self.data,self.cohort,1);self.assertEqual(s['status'],'AVAILABLE');self.assertEqual(len(s['rows']),2);self.assertEqual(s['holdout'][1]['coverage_pct'],0.)
        self.assertEqual(m.player(self.data,self.cohort,99)['status'],'NO_PLAYER_ROWS')
        self.assertEqual(m.player(self.data,dict(self.cohort,gender='Women'),1)['status'],'NO_COMPATIBLE_COHORT')
        self.assertEqual(m.player(self.data,{},1)['status'],'INCOMPLETE_COHORT')

    def test_portable(self):
        m.register(self.data,[self.root]); dest=self.data.parent/'moved';shutil.copytree(self.data,dest)
        self.assertEqual(m.player(dest,self.cohort,1)['status'],'AVAILABLE')
        self.assertNotIn(str(self.data),m.index_path(dest).read_text())

    def test_duplicates_and_atomic_failure(self):
        m.register(self.data,[self.root]); old=m.index_path(self.data).read_bytes()
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):m.register(self.data,[self.root,self.make('other',self.cohort)])
        with self.assertRaisesRegex(ValueError,'COUNT'):m.register(self.data,[self.root],expected_count=2)
        self.assertEqual(m.index_path(self.data).read_bytes(),old)

    def test_tampering(self):
        m.register(self.data,[self.root]);p=self.root/'final/final_player_ratings.csv';p.write_text(p.read_text().replace('1.0','9.0'))
        self.assertEqual(m.player(self.data,self.cohort,1)['status'],'INVALID_PUBLICATION')
        r=catalog.build(self.data);self.assertEqual(r['summary']['multi_rapm_cohorts'],0);self.assertEqual(r['errors'][0]['source'],'multi_rapm')

    def test_manifest_chain(self):
        p=self.root/'sample/manifest.json';p.write_text(p.read_text()+' ')
        with self.assertRaisesRegex(ValueError,'CHAIN'):m.register(self.data,[self.root])

    def test_path_escape(self):
        for path in ('../outside','materialized/multi_rapm/../other','/tmp/outside','materialized/multi_rapm/C:\\x'):
            with self.assertRaises(ValueError):m.safe_root(self.data,path)

    def test_access_catalog_and_fingerprint(self):
        m.register(self.data,[self.root]);r=catalog.build(self.data)
        self.assertEqual(r['summary']['multi_rapm_cohorts'],1);self.assertEqual(r['errors'],[])
        # Catalog snapshot is a separate, optional read view.
        snapshot=catalog.catalog_path(self.data);snapshot.write_text(json.dumps(dict(r,scope='ALL')),encoding='utf-8')
        s=access.AccessSession(self.data)
        with self.assertRaises(ValueError):s.multi_rapm(self.cohort,1)
        with s.open():
            self.assertEqual(s.multi_rapm(self.cohort,1)['status'],'AVAILABLE')
            self.assertEqual(len(s.catalog_rows('multi_rapm')[0]),1)
            with self.assertRaises(ValueError):s.catalog_rows('multi_rapm',competitions=[1])
        files=FileDigests();engine_identity(files);self.assertFalse(any('multi_rapm' in p.parts for p,_ in files.cache))
