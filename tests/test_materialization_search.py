from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import patch
import pandas as pd
from pandas.testing import assert_frame_equal
from analytics.materialization import catalog, checkpoints, search, storage
from analytics.materialization.adapters import Result
from analytics.materialization.executor import run
from analytics.materialization.fingerprints import engine_identity, FileDigests
from analytics.materialization.planner import state_path
from analytics.materialization.registry import REGISTRY
from analytics.materialization.state import State
from analytics.player_similarity import compare
from test_player_similarity import bundle, p
from test_materialization_executor import ExecutorTests

setup_fixture=ExecutorTests.setUp
del ExecutorTests


class SearchTests(TestCase):
    def setUp(self): setup_fixture(self)

    def go(self,keys=('players_box',),**kwargs):
        with redirect_stdout(StringIO()):return run(self.data,[1],keys,**kwargs)

    def put(self,comp,job,frames,meta):
        with State(state_path(self.data)) as db:
            token=db.start(comp,job,'test')
            path,sha=checkpoints.publish(self.data,Result(comp,job,frames,'COMPLETE','test',meta),'test',token)
            db.finish(comp,job,token,'COMPLETE',receipt_path=path,receipt_sha256=sha)

    def scout(self,comp,players,**kw):
        m,a,r=bundle(comp,players,**kw)
        allr=pd.concat([r,r.assign(scope='POSITION_FAMILY'),r.assign(scope='POSITION_EXACT')],ignore_index=True)
        self.put(comp,'scouting',{'scouting_player_profiles':a,'scouting_player_percentiles':allr,'scouting_shooting_benchmarks':pd.DataFrame()},m)
        return m,a,r

    def test_normalization(self):
        self.assertEqual(search.normalize('  Schröder  '),'schroder')
        self.assertEqual(search.normalize('ΓΙΆΝΝΗΣ'),'γιαννησ')
        self.assertEqual(search.normalize(pd.NA),'')

    def test_live_entities_and_career(self):
        catalog.build(self.data,write=True) # stale snapshot must not hide new publications
        self.go()
        with search.SearchSession(self.data).open() as s:
            r=s.entities('players',competitions=[1,2]);self.assertEqual(len(r.frame),2);self.assertEqual(r.summary,{'AVAILABLE':1,'NOT_MATERIALIZED':1})
            player=r.frame.iloc[0]; q=s.career(int(player.player_id),competitions=[1]);self.assertEqual(len(q.frame),1)
            t=s.entities('teams',competitions=[1]);self.assertEqual(len(t.frame),2)
            self.assertEqual(len(s.entities('players','does not exist',competitions=[1]).frame),0)

    def test_catalog_search(self):
        catalog.build(self.data,write=True)
        with search.SearchSession(self.data).open() as s:
            r=s.competitions();self.assertEqual(len(r.frame),1);self.assertTrue(r.catalog_created_utc)
            self.assertTrue(s.competitions(filters={'gender':'no match'}).frame.empty)
            with self.assertRaises(ValueError):s.competitions(filters={'unknown':'x'})

    def test_previous_and_corrupt(self):
        self.go(); pub=storage.publication(self.data,1,'players_box')
        with State(state_path(self.data)) as db:
            token=db.start(1,'players_box','new-fingerprint')
            db.finish(1,'players_box',token,'FAILED',detail='test')
        with search.SearchSession(self.data).open() as s:
            self.assertEqual(s.entities('players',competitions=[1]).summary,{'PREVIOUS_ONLY':1})
        (pub.path.parent/'player_competition_stats.parquet').write_bytes(b'bad')
        with search.SearchSession(self.data).open() as s:
            self.assertEqual(s.entities('players',competitions=[1]).summary,{'INVALID_PUBLICATION':1})

    def test_cross_competition_similarity_parity(self):
        b={1:self.scout(1,[p(1),p(2,70)]),2:self.scout(2,[p(1),p(3,53)])}
        self.scout(3,[p(4)],gender='Women')
        with search.SearchSession(self.data).open() as s:
            a,d,q=s.similarity(1,1,competitions=[1,2,3,4]);e,f,_=compare(b,1,1)
            assert_frame_equal(a,e);assert_frame_equal(d,f)
            self.assertEqual(q['skipped_competitions'],{'3':'INCOMPATIBLE_COHORT','4':'NOT_MATERIALIZED'})
            self.assertEqual(set(q['receipt_sha256']),{'1','2'})
            self.assertEqual(s.similarity(1,1,all_compatible=True)[0].player_id.tolist(),[3,2])

    def test_profile_sections_radar_and_no_writes(self):
        self.scout(1,[p(1),p(2,60)])
        frames={n:pd.DataFrame() for n in REGISTRY['onoff'].outputs}
        frames['onoff_competition_stats']=pd.DataFrame({'competition_id':[1,1],'player_id':[1,2],'minutes':[10.,20.]})
        self.put(1,'onoff',frames,{})
        with patch('analytics.materialization.executor.compute',side_effect=AssertionError('recomputed')):
            with search.SearchSession(self.data).open() as s:r=s.scouting(1,1,scope='POSITION_FAMILY')
        self.assertEqual(len(r['radar']),13);self.assertEqual(r['sections']['onoff_competition_stats']['rows'][0]['minutes'],10.)
        self.assertEqual(r['sections']['lineup_competition_stats']['status'],'NOT_MATERIALIZED')
        self.assertEqual(r['sections']['similarity_role']['status'],'AVAILABLE'); self.assertFalse((self.data/'analytics').exists())

    def test_low_sample_profile(self):
        self.scout(1,[p(1,base='LOW_GAMES'),p(2)])
        with search.SearchSession(self.data).open() as s:
            r=s.scouting(1,1);self.assertEqual(r['sections']['similarity_role']['status'],'TARGET_INELIGIBLE')
            self.assertTrue(all(x['percentile'] is None for x in r['radar']))
            with self.assertRaisesRegex(ValueError,'TARGET_NOT_ELIGIBLE'):s.similarity(1,1)

    def test_real_builder_bundle(self):
        self.go(('schedule_strength',))
        with search.SearchSession(self.data).open() as s:
            _,(_,a,_)=s._target(1);r=s.scouting(1,int(a.player_id.iloc[0]))
            self.assertEqual(len(r['radar']),13)
            self.assertIn(r['sections']['strength_player_adjustments']['status'],('AVAILABLE','NO_PLAYER_ROWS'))

    def test_policy_mismatch_and_invalid_bundle(self):
        self.scout(1,[p(1),p(2)])
        m,a,r=bundle(2,[p(3)])
        m['policy']['min_games']=4
        self.put(2,'scouting',{'scouting_player_profiles':a,'scouting_player_percentiles':r,'scouting_shooting_benchmarks':pd.DataFrame()},m)
        m,a,r=bundle(3,[p(4)])
        self.put(3,'scouting',{'scouting_player_profiles':a,'scouting_player_percentiles':pd.concat([r,r]),'scouting_shooting_benchmarks':pd.DataFrame()},m)
        with search.SearchSession(self.data).open() as s:
            _,_,info=s.similarity(1,1,competitions=[2,3])
            self.assertEqual(info['skipped_competitions']['2'],'INCOMPATIBLE_SCOUTING_POLICY')
            self.assertIn('DUPLICATE_PLAYER_OR_PERCENTILE',info['skipped_competitions']['3'])

    def test_scope_and_fingerprint(self):
        s=search.SearchSession(self.data)
        with self.assertRaises(ValueError):s.entities('players')
        with s.open():
            with self.assertRaises(ValueError):s.career(-1)
            with self.assertRaises(ValueError):s.entities('players',competitions=[])
        files=FileDigests();engine_identity(files);self.assertFalse(any('search' in path.parts for path,_ in files.cache))

    def test_auto_multi_rapm_index(self):
        self.scout(1,[p(1),p(2)])
        from analytics.materialization import multi_rapm
        with patch.object(multi_rapm,'index_path',return_value=self.data/'registered.json'):
            (self.data/'registered.json').touch()
            with patch.object(multi_rapm,'player',return_value={'status':'AVAILABLE','rows':[{'player_id':1}]}) as lookup:
                with search.SearchSession(self.data).open() as s:
                    r=s.scouting(1,1)
                self.assertEqual(r['sections']['multi_competition_rapm']['status'],'AVAILABLE')
                lookup.assert_called_once_with(self.data.resolve(),r['competition_metadata'],1)
