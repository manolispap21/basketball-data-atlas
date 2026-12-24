import importlib.util
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase, skipUnless
from unittest.mock import patch, Mock
from pathlib import Path
import pandas as pd
from analytics.materialization import access, catalog, storage
from analytics.materialization.executor import run, writer_lock
from analytics.materialization.fingerprints import engine_identity, FileDigests
from test_materialization_executor import ExecutorTests

setup_fixture=ExecutorTests.setUp
del ExecutorTests
HAS_SQL=all(importlib.util.find_spec(m) is not None for m in ('duckdb','pyarrow'))


class AccessTests(TestCase):
    def setUp(self): setup_fixture(self)

    def go(self, keys=('players_box',), **kw):
        with redirect_stdout(StringIO()): return run(self.data,[1],keys,**kw)

    def test_scope_and_no_data(self):
        r=access.query_table(self.data,'players_box','player_competition_stats',columns=['player_id'])
        self.assertEqual(r.summary,{'NOT_MATERIALIZED':1});self.assertTrue(r.frame.empty)
        self.assertEqual(list(r.frame),['player_id'])
        with self.assertRaises(access.AccessError): access.query_table(self.data,'players_box','player_competition_stats',competitions=[])
        with self.assertRaises(access.AccessError): access.query_table(self.data,'players_box','player_competition_stats',require_all=True)

    def test_safe_sql(self):
        p,t,params,_,_=access._clauses(['player_id','team_code'],['player_id'], [('team_code','=','x\' OR 1=1 --')],[('player_id','desc')],10,1)
        self.assertEqual(p,'"player_id"');self.assertNotIn('OR 1=1',t)
        self.assertEqual(params,["x' OR 1=1 --",10,1]);self.assertIn('NULLS LAST',t)
        for cols,filters,order in [(['player_id; DROP TABLE x'],[],[]),(['player_id'],[('player_id','OR',1)],[]),(['player_id'],[],[('player_id','desc; DROP')])]:
            with self.assertRaises(access.AccessError):access._clauses(['player_id'],cols,filters,order,10,0)
        with self.assertRaises(access.AccessError):access._clauses(['player_id'],None,[],[],10,1)
        with self.assertRaises(access.AccessError):access._unique_columns([['ID'],['id']])

    def test_contract(self):
        for j,t in [('players_box','team_competition_stats'),('scouting_profile','scouting_profile.json'),('players_box','player_analytics_quality')]:
            with self.assertRaises(access.AccessError):access.query_table(self.data,j,t)

    def test_unavailable_and_empty(self):
        self.go(('opponents_box',))
        r=access.query_table(self.data,'opponents_box','lineup_shooting_game_stats')
        self.assertEqual(r.summary,{'EMPTY':1});self.assertTrue(r.frame.empty)
        (self.data/'processed/1/1/box_players.csv').unlink();self.go(('players_box',))
        r=access.query_table(self.data,'players_box','player_competition_stats')
        self.assertEqual(r.summary,{'UNAVAILABLE':1});self.assertTrue(r.frame.empty)

    def test_previous_and_corrupt_excluded(self):
        self.go(('teams_box',)); pub=storage.publication(self.data,1,'teams_box')
        with patch('analytics.materialization.executor.compute',side_effect=RuntimeError('test')):self.go(('teams_box',),force=True)
        r=access.query_table(self.data,'teams_box','team_game_stats');self.assertEqual(r.summary,{'PREVIOUS_ONLY':1})
        (pub.path.parent/'team_game_stats.parquet').write_bytes(b'bad')
        r=access.query_table(self.data,'teams_box','team_game_stats');self.assertEqual(r.summary,{'INVALID_PUBLICATION':1})

    def test_live_pointer_not_catalog_path_and_parameterization(self):
        self.go();catalog.build(self.data,write=True)
        old=storage.publication(self.data,1,'players_box').path
        self.go(force=True);new=storage.publication(self.data,1,'players_box').path
        self.assertNotEqual(old,new)
        con=Mock();con.execute.return_value.fetchdf.return_value=pd.DataFrame({'player_id':[1]})
        with patch.object(access,'_connect',return_value=con),patch.object(access,'_check_parquet'):
            r=access.query_table(self.data,'players_box','player_competition_stats',competitions=[1,2],columns=['player_id'],filters=[('player_id','=',1)])
        self.assertEqual(r.summary,{'AVAILABLE':1,'NOT_MATERIALIZED':1})
        sql,params=con.execute.call_args.args
        self.assertEqual(params,[[str(new.parent/'player_competition_stats.parquet')],1,1000]);self.assertNotIn(str(old),sql)
        con.close.assert_called_once()

    def test_lock_session_and_fingerprint(self):
        s=access.AccessSession(self.data)
        with self.assertRaises(access.AccessError):s.query('teams_box','team_game_stats')
        with s.open():
            with self.assertRaisesRegex(ValueError,'writer lock'):
                with writer_lock(self.data): pass
        self.assertFalse(s.active)
        f=FileDigests();engine_identity(f)
        self.assertFalse(any('access' in p.parts for p,_ in f.cache))

    def test_catalog_metadata_snapshot(self):
        self.go();catalog.build(self.data,write=True)
        with access.AccessSession(self.data).open() as s:
            frame,created=s.catalog_rows('players',competitions=[1]);self.assertEqual(len(frame),2);self.assertTrue(created)
            with self.assertRaises(access.AccessError):s.catalog_rows('untrusted')

    @skipUnless(HAS_SQL,'requires DuckDB and PyArrow')
    def test_real_duckdb_projection_filter_and_diagnostic(self):
        self.go()
        original,_=storage.read_table(self.data,1,'players_box','player_competition_stats')
        r=access.query_table(self.data,'players_box','player_competition_stats',competitions=[1],columns=['player_id','points'],filters=[('player_id','=',1)],order_by=[('points','desc')])
        self.assertEqual(r.summary,{'AVAILABLE':1});self.assertEqual(list(r.frame),['player_id','points'])
        self.assertEqual(r.frame.player_id.tolist(),[1]);self.assertEqual(r.frame.points.tolist(),original.loc[original.player_id.eq(1),'points'].tolist())
        (self.data/'processed/1/1/box_players.csv').unlink();self.go()
        r=access.query_table(self.data,'players_box','player_analytics_quality',competitions=[1],columns=['competition_id'],diagnostics=True)
        self.assertEqual(r.summary,{'DIAGNOSTIC':1});self.assertEqual(len(r.frame),2)

    @skipUnless(HAS_SQL,'requires DuckDB and PyArrow')
    def test_real_cross_competition_union(self):
        from analytics.materialization.adapters import Result
        from analytics.materialization import checkpoints
        from analytics.materialization.state import State
        from analytics.materialization.planner import state_path
        from analytics.materialization.registry import REGISTRY
        for comp in (1,2):
            frames={name:pd.DataFrame({'competition_id':[comp],'player_id':[comp]}) for name in REGISTRY['players_box'].outputs}
            frames['player_competition_stats']['metric_a' if comp==1 else 'metric_b']=float(comp)
            with State(state_path(self.data)) as db:
                token=db.start(comp,'players_box','fingerprint')
                path,sha=checkpoints.publish(self.data,Result(comp,'players_box',frames,'COMPLETE','test',{}),'fingerprint',token)
                db.finish(comp,'players_box',token,'COMPLETE',receipt_path=path,receipt_sha256=sha)
        r=access.query_table(self.data,'players_box','player_competition_stats',competitions=[1,2],columns=['competition_id','metric_a','metric_b'],order_by=[('competition_id','asc')])
        self.assertEqual(r.frame.competition_id.tolist(),[1,2]);self.assertTrue(pd.isna(r.frame.metric_a.iloc[1]));self.assertTrue(pd.isna(r.frame.metric_b.iloc[0]))
        self.assertEqual(r.coverage[0]['missing_columns'],['metric_b'])
        with self.assertRaises(access.AccessError):access.query_table(self.data,'players_box','player_competition_stats',competitions=[1,2],columns=['metric_a'],require_all=True)
