import json
import unittest
from dataclasses import replace
from types import SimpleNamespace
from dashboard.services.tactical_splits import request, validate, splits, load, summarize, MAX_SOURCE_ROWS
from dashboard.services.queries import QueryInputError, PageResult
from dashboard.services.reconstruction_detail import validate as validate_snapshot, lineup, load as load_snapshot, TABLES
from tempfile import TemporaryDirectory
from pathlib import Path
import hashlib


def row(game=1,win=1,players='[1,2,3,4,5]',**changes):
    return dict(dict(competition_id=1,organisation_id=2,game_id=game,win=win,size=len(json.loads(players)),players=players,possession_eligible=True,seconds=60,points_for=8,points_against=5,terminal_off_possessions=5,terminal_def_possessions=4,terminal_off_points=8,terminal_def_points=5),**changes)


def page(q,rows,token='hash',more=False):
    return PageResult(rows,[dict(competition_id=1,receipt_sha256=token,availability='AVAILABLE',missing_columns=[])],{},q.job,q.table,'NOT_CHECKED',q.offset,q.page_size,more,0,0)


class TacticalTests(unittest.TestCase):
    def test_exact_query(self):
        q=request(1,2,'exact','terminal',[3,1,2]);self.assertIn(('players','=','[1,2,3]'),q.filters);self.assertIn(('size','=',3),q.filters)
        self.assertIn(('game_id','=',9),request(1,2,'exact','terminal',[1,2],game=9).filters)
    def test_invalid_selection(self):
        for args in [('exact','terminal',[1]),('exact','terminal',[1,1]),('custom','terminal',[1],[1]),('custom','terminal',[],[],[]),('custom','terminal',[True]),('onoff','terminal',[1])]:
            with self.assertRaises(QueryInputError):request(1,2,*args)
    def test_pooled_not_average(self):
        a=row(players='[1,2]');b=row(2,0,'[1,2]',terminal_off_possessions=15,terminal_off_points=15)
        q=request(1,2,'exact','terminal',[1,2]);validate([a,b],q)
        all_,w,l=splits([a,b],'exact','terminal',[1,2]);self.assertAlmostEqual(all_['ortg'],115);self.assertEqual(w['ortg'],160);self.assertEqual(l['ortg'],100);self.assertEqual(all_['games'],2)
    def test_custom_nonoverlap(self):
        rs=[row(),row(players='[1,2,3,4,6]'),row(2,0,'[1,2,3,6,7]')]
        q=request(1,2,'custom','terminal',[1,2],[5],[6]);validate(rs,q)
        out=splits(rs,'custom','terminal',[1,2],[5],[6]);self.assertEqual(out[0]['minutes'],2);self.assertEqual(out[1]['minutes'],1);self.assertEqual(out[0]['games'],2);self.assertEqual(out[1]['games'],1)
        self.assertEqual(out[0]['off_possessions']+out[1]['off_possessions'],15)
    def test_role_group_minimum(self):
        rs=[row(),row(players='[1,2,3,6,7]')]
        q=request(1,2,'custom','terminal',any_of=[5,6,7],group_min=2);validate(rs,q)
        out=splits(rs,'custom','terminal',any_of=[5,6,7],group_min=2)
        self.assertEqual(out[0]['minutes'],1);self.assertEqual(out[1]['minutes'],1)
        with self.assertRaises(QueryInputError):request(1,2,'custom','terminal',any_of=[5],group_min=2)
    def test_engine_parity(self):
        import pandas as pd
        from analytics.lineup_stats import VALUES, aggregate
        rs=[row(players='[1,2]'),row(2,0,'[1,2]',terminal_off_possessions=15,terminal_off_points=15)]
        frame=pd.DataFrame([dict({k:0 for k in VALUES},**r) for r in rs]);engine=aggregate(frame,['competition_id','organisation_id','players']).iloc[0]
        result=summarize(rs,'terminal')
        for k in ('ortg','drtg','net_rating'):self.assertAlmostEqual(result[k],engine['terminal_'+k])
        self.assertAlmostEqual(result['pm_per40'],engine['plus_minus_per40']);self.assertEqual(result['games'],engine['games'])
    def test_source_pagination_and_overflow(self):
        from unittest.mock import patch
        class Service:
            token='hash'
            def _run(self,op):return op(None),0,0,0
            def _read(self,s,q):
                rows=[row(i,players='[1,2]') for i in range(1,4)]
                return page(q,rows[q.offset:q.offset+q.page_size],self.token if q.offset else 'hash',q.offset+q.page_size<len(rows))
        service=Service()
        with patch('dashboard.services.tactical_splits.MAX_ROWS',2):
            self.assertEqual(load(service,1,2,'exact','terminal',[1,2])['source_rows'],3)
            service.token='different'
            with self.assertRaises(QueryInputError):load(service,1,2,'exact','terminal',[1,2])
            service.token='hash'
            with patch('dashboard.services.tactical_splits.MAX_SOURCE_ROWS',2):
                with self.assertRaises(QueryInputError):load(service,1,2,'exact','terminal',[1,2])
    def test_custom_full_no_incorrect_ratings(self):
        q=request(1,2,'custom','supported_full',exclude=[5]);self.assertNotIn('supported_full_off_possessions',q.columns)
        out=splits([row()],'custom','supported_full',exclude=[5]);self.assertNotIn('ortg',out[0]);self.assertIsNone(out[0]['minutes']);self.assertEqual(out[1]['minutes'],1)
    def test_no_exposure_is_undefined(self):
        a=row(terminal_off_possessions=0,terminal_off_points=0);self.assertIsNone(summarize([a],'terminal')['net_rating']);self.assertIsNone(summarize([],'terminal')['plus_minus'])
    def test_onoff_same_universe(self):
        q=request(1,2,'onoff','terminal',player=3);r={k:0 for k in q.columns};r.update(competition_id=1,organisation_id=2,game_id=9,win=1,player_id=3,unknown_seconds=10,possession_eligible=True,on_seconds=60,off_seconds=120,on_points_for=6,on_points_against=4,off_points_for=3,off_points_against=6,on_terminal_off_possessions=5,on_terminal_def_possessions=5,on_terminal_off_points=6,on_terminal_def_points=4,off_terminal_off_possessions=5,off_terminal_def_possessions=5,off_terminal_off_points=3,off_terminal_def_points=6)
        validate([r],q);out=splits([r],'onoff','terminal');self.assertEqual(out[2]['net_rating'],100);self.assertAlmostEqual(out[1]['unknown_minutes'],1/6);self.assertEqual(out[0]['games'],out[1]['games'])
    def test_duplicate_and_wrong_identity(self):
        q=request(1,2,'custom','terminal',exclude=[5]);a=row()
        for rs in [[a,a],[a,row(players='[1,2,3,4,6]',win=0)],[dict(a,organisation_id=9)],[dict(a,players='[5,4,3,2,1]')],[dict(a,seconds=None)],[dict(a,possession_eligible=False)]]:
            with self.assertRaises(QueryInputError):validate(rs,q)
    def test_receipt_must_be_verified(self):
        class Service:
            def _run(self,op):return op(None),0,0,0
            def _read(self,s,q):return page(q,[row(players='[1,2]')],None)
        with self.assertRaises(QueryInputError):load(Service(),1,2,'exact','terminal',[1,2])
    def test_read_valid(self):
        class Service:
            def _run(self,op):return op(None),0,0,0
            def _read(self,s,q):return page(q,[row(players='[1,2]')])
        self.assertEqual(load(Service(),1,2,'exact','terminal',[1,2])['rows'][0]['games'],1)


def snapshot():
    a='[1,2,3,4,5]';b='[6,7,8,9,10]'
    s=dict(period_number=1,stint_id=1,start_elapsed=0,end_elapsed=600,duration_seconds=600,lineup_a=a,lineup_b=b,points_a=2,points_b=0,status_a='STARTERS',status_b='STARTERS',first_event_index=1,last_event_index=9)
    p=dict(period_number=1,possession_id=1,offense_team_side='A',start_elapsed=0,end_elapsed=15,duration_seconds=15,points=2,start_reason='START',end_reason='MADE',confidence='SUPPORTED',first_event_index=1,last_event_index=3,flags='')
    link=dict(period_number=1,stint_id=1,possession_id=1,offense_team_side='A',start_elapsed=0,end_elapsed=15,duration_seconds=15,lineup_a=a,lineup_b=b,status_a='STARTERS',status_b='STARTERS',offense_points=2,linked_events=3,terminal_event_link=True,both_lineups_known=True)
    return {'game_manifest':[dict(status='READY',lineup_status='VERIFIED_EXACT',possession_status='STRUCTURAL_PASS',stints=1,possessions=1,segments=1,source_sha256='src')],'stints':[s],'possessions':[p],'possession_stints':[link]}

class SnapshotTests(unittest.TestCase):
    def test_valid(self):self.assertEqual(validate_snapshot(snapshot())['stints'][0]['stint_id'],1)
    def test_unknown_lineup(self):
        data=snapshot();data['stints'][0]['lineup_a']=None;data['possession_stints'][0]['lineup_a']=None;data['possession_stints'][0]['both_lineups_known']=False
        self.assertEqual(lineup(None),());validate_snapshot(data)
    def test_missing_and_invalid_intervals(self):
        for table,key,v in [('game_manifest','stints',2),('stints','duration_seconds',599),('possession_stints','stint_id',9),('possession_stints','lineup_a','[1,2,3,4,11]'),('stints','lineup_a','[1,1,2,3,4]')]:
            data=snapshot();data[table][0][key]=v
            with self.assertRaises(QueryInputError):validate_snapshot(data)
    def test_missing_snapshot(self):
        with TemporaryDirectory() as d:self.assertEqual(load_snapshot(d,1,2)['rows'],{})
    def test_parquet_receipts(self):
        try:import pyarrow as pa;import pyarrow.parquet as pq
        except ImportError:self.skipTest('PyArrow not installed')
        with TemporaryDirectory() as d:
            root=Path(d)/'analytics/reconstruction/partial/parquet/competitions/1';root.mkdir(parents=True)
            m=dict(competition_id=1,schema_version='1.0',format='parquet',game_ids=[2],tables={})
            for k,rs in snapshot().items():
                path=root/(k+'.parquet');pq.write_table(pa.Table.from_pylist([dict(r,competition_id=1,game_id=2) for r in rs]),path);m['tables'][k]=dict(file=path.name,rows=len(rs),bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            (root/'manifest.json').write_text(json.dumps(m));self.assertEqual(len(load_snapshot(d,1,2)['rows']['stints']),1)
            with (root/'stints.parquet').open('ab') as f:f.write(b'x')
            with self.assertRaises(QueryInputError):load_snapshot(d,1,2)
    def test_ui(self):
        try:import dash, dash_ag_grid
        except ImportError:self.skipTest('Dash/AG Grid not installed')
        from dashboard.components.tactical_splits import panel,render
        from dashboard.components.reconstruction_detail import panel as sp,render as sr
        class Entities:
            def team_members(self,*a,**kw):return None,[SimpleNamespace(ids=(1,2,3),title='Player')],None
        self.assertIsNotNone(panel(SimpleNamespace(ids=(1,2,3),kind='players'),Entities()))
        self.assertIsNotNone(sp(SimpleNamespace(ids=(1,2))))
        self.assertIsNotNone(sr(dict(rows=snapshot(),message='test',receipt='hash'),1,2))
        self.assertIsNotNone(render(dict(rows=splits([row()],'exact','terminal'),message='test',source_rows=1),'exact','terminal',1,2,0,'selection'))
