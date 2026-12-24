from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase, skipUnless
from unittest.mock import patch, Mock
from contextlib import contextmanager
import importlib.util
import pandas as pd

from dashboard.services import queries
from dashboard.services.queries import PageQuery, QueryService, QueryInputError, QueryBusy
from analytics.materialization.access import QueryResult, AccessError
from analytics.materialization.planner import state_path


def request(**kwargs):
    base=PageQuery('players_box','player_competition_stats',(1,),('player_id','points'),(('player_id','asc'),),page_size=2)
    return replace(base,**kwargs)


class DashboardQueryTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name); self.service=QueryService(self.data)
        state_path(self.data).parent.mkdir(parents=True); state_path(self.data).touch()
        self.session=Mock()
        self.session.query.return_value=QueryResult(pd.DataFrame({'player_id':[1,2,3],'points':[0.,None,4.]}),[{'availability':'AVAILABLE','receipt_sha256':'test','missing_columns':[]}],'players_box','player_competition_stats')
        self.factory=Mock()
        self.factory.return_value.open.side_effect=self.open_session
        self.patcher=patch('analytics.materialization.access.AccessSession',self.factory); self.patcher.start();self.addCleanup(self.patcher.stop)

    @contextmanager
    def open_session(self):
        yield self.session

    def test_bounds_and_null(self):
        p=self.service.page(request())
        self.assertEqual(p.rows,[{'player_id':1,'points':0.0},{'player_id':2,'points':None}]);self.assertTrue(p.has_more)
        self.assertEqual(p.summary,{'AVAILABLE':1});self.assertEqual(p.coverage[0]['receipt_sha256'],'test')
        self.assertEqual(self.session.query.call_args.kwargs['limit'],3)

    def test_last_page(self):
        self.session.query.return_value.frame=self.session.query.return_value.frame.iloc[:2]
        self.assertFalse(self.service.page(request(offset=2)).has_more)
        self.assertEqual(self.session.query.call_args.kwargs['offset'],2)

    def test_batch_and_no_cross_request_cache(self):
        self.service.batch((request(),request(offset=2)))
        self.assertEqual(self.factory.call_count,1);self.assertEqual(self.session.query.call_count,2)
        self.service.page(request());self.assertEqual(self.factory.call_count,2)

    def test_invalid_queries(self):
        for changes in ({'page_size':201},{'offset':-1},{'order_by':()},{'columns':('points','points')},{'competitions':()},{'competitions':(True,)},{'filters':(('points','>',float('nan')),)},{'filters':(('points','OR',1),)},{'table':'invalid'},{'table':'player_analytics_quality'}):
            with self.subTest(changes=changes),self.assertRaises(QueryInputError): request(**changes)
        with self.assertRaises(QueryInputError): self.service.batch((request(),)*9)
        self.factory.assert_not_called()

    def test_passes_options(self):
        q=request(filters=(('points','>=',1),),require_all=True,diagnostics=True,competitions=(2,1,1))
        self.service.page(q); kw=self.session.query.call_args.kwargs
        self.assertEqual(kw['competitions'],(1,2));self.assertTrue(kw['require_all']);self.assertTrue(kw['diagnostics']);self.assertEqual(kw['filters'],q.filters)

    def test_empty_coverage_preserved(self):
        self.session.query.return_value=QueryResult(pd.DataFrame(columns=['player_id','points']),[{'availability':'UNAVAILABLE'}],'players_box','player_competition_stats')
        p=self.service.page(request());self.assertEqual(p.rows,[]);self.assertEqual(p.summary,{'UNAVAILABLE':1});self.assertFalse(p.has_more)

    def test_no_dataset_not_created(self):
        root=self.data/'absent'
        with self.assertRaises(AccessError): QueryService(root).page(request())
        self.assertFalse(root.exists());self.factory.assert_not_called()

    def test_external_lock_busy_and_recovery(self):
        self.factory.return_value.open.side_effect=ValueError('Another materialization executor holds the writer lock')
        with self.assertRaises(QueryBusy): self.service.page(request())
        self.factory.return_value.open.side_effect=self.open_session
        self.service.page(request())

    def test_other_errors_not_masked(self):
        self.session.query.side_effect=AccessError('bad schema')
        with self.assertRaisesRegex(AccessError,'bad schema'): self.service.page(request())
        self.session.query.side_effect=None;self.service.page(request())

    def test_concurrent_services(self):
        entered=Event();release=Event();errors=[]
        original=self.session.query.return_value
        def query(*a,**kw):
            entered.set()
            if not release.wait(5): raise RuntimeError('Test timed out')
            return original
        self.session.query.side_effect=query
        def worker():
            try: self.service.page(request())
            except Exception as exc: errors.append(exc)
        t=Thread(target=worker);t.start()
        try:
            self.assertTrue(entered.wait(5))
            with self.assertRaises(QueryBusy): QueryService(self.data,wait_seconds=0).page(request())
            self.assertEqual(self.factory.call_count,1)
        finally:
            release.set();t.join(6)
        self.assertFalse(t.is_alive());self.assertEqual(errors,[])


@skipUnless(all(importlib.util.find_spec(m) for m in ('duckdb','pyarrow')),'requires DuckDB and PyArrow')
class DashboardRealQueryTests(TestCase):
    def test_verified_publication_and_tampering(self):
        from analytics.materialization import checkpoints
        from analytics.materialization.adapters import Result
        from analytics.materialization.registry import REGISTRY
        from analytics.materialization.state import State
        with TemporaryDirectory() as tmp:
            data=Path(tmp);job='players_box';table='player_competition_stats'
            frames={n:pd.DataFrame({'competition_id':[1,1,1],'player_id':[1,2,3],'points':[0.,None,4.]}) for n in REGISTRY[job].outputs}
            with State(state_path(data)) as db:
                token=db.start(1,job,'test')
                path,sha=checkpoints.publish(data,Result(1,job,frames,'COMPLETE','test',{}),'test',token)
                db.finish(1,job,token,'COMPLETE',receipt_path=path,receipt_sha256=sha)
            svc=QueryService(data)
            p=svc.page(request());self.assertEqual(p.rows,[{'player_id':1,'points':0.0},{'player_id':2,'points':None}]);self.assertTrue(p.has_more)
            self.assertEqual(svc.page(request(offset=2)).rows,[{'player_id':3,'points':4.0}])
            (data/Path(path).parent/(table+'.parquet')).write_bytes(b'bad')
            p=svc.page(request());self.assertEqual(p.summary,{'INVALID_PUBLICATION':1});self.assertEqual(p.rows,[])


class DashboardLockTests(TestCase):
    def test_existing_os_lock_is_respected(self):
        from analytics.materialization.executor import writer_lock
        from analytics.materialization.state import State
        with TemporaryDirectory() as tmp:
            data=Path(tmp)
            with State(state_path(data)):
                pass
            with writer_lock(data):
                with self.assertRaises(QueryBusy): QueryService(data).page(request())
            p=QueryService(data).page(request())
            self.assertEqual(p.summary,{'NOT_MATERIALIZED':1})

    def test_benchmark_contract(self):
        from scripts.audits.benchmark_dashboard_queries import cases, measure
        groups=cases(208853)
        self.assertEqual(groups['players'][1].offset,50)
        self.assertEqual(groups['lineups'][0].filters,(('size','=',5),))
        mock=Mock(); mock.batch.return_value=queries.BatchResult((queries.PageResult([],[],{},'players_box','player_competition_stats','NOT_CHECKED',0,50,False,1,1),),0,1,2)
        report=measure(mock,groups['team'],2,False)
        self.assertEqual(len(report['runs']),2)
        self.assertEqual(report['runs'][0]['rows'],[0])
