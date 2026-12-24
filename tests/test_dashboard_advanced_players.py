"""Published player rate contracts and UI integration, no recomputation."""
import csv
import importlib.util
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock

from dashboard.player_display import PLAYER_VIEWS, PLAYER_POSSESSION_SOURCES
from dashboard.metric_display import metric_display, TABLE_NOTES
from dashboard.services.grid_queries import SPECS, grid_query
from dashboard.services.grid_outputs import Selection, csv_content, chart_selection
from dashboard.services.queries import MAX_COLUMNS, QueryService


def request(**kwargs):
    return dict(startRow=0,endRow=50,sortModel=[],filterModel={}) | kwargs


class AdvancedPlayerTests(TestCase):
    def test_exact_source_and_scope(self):
        expected = {'player_shooting':'players_box','player_role':'players_box','player_per40':'players_box',
                    'player_per100_estimated':'players_box','player_per100_candidate':'players',
                    'player_per100_reference':'players','player_per100_strict':'players'}
        self.assertEqual(set(expected),set(PLAYER_VIEWS))
        for d,job in expected.items():
            q=grid_query(d,208853,request())
            self.assertEqual((q.job,q.table,q.competitions),(job,'player_competition_stats',(208853,)))
            self.assertEqual(q.order_by,((SPECS[d].default_sort,'desc'),('organisation_id','asc'),('player_id','asc')))
            self.assertLessEqual(len(q.columns),MAX_COLUMNS)
            self.assertEqual(len(q.columns),len(set(q.columns)))

    def test_every_rate_has_sample(self):
        for d,(_,_,rates,_) in PLAYER_VIEWS.items():
            fields=grid_query(d,1,request()).columns
            for r in rates:
                self.assertIn(r.field,fields);self.assertIn(r.field+'_games',fields);self.assertIn(r.field+'_denominator',fields)
                self.assertIn('zero exposure',metric_display(d,r.field+'_games').definition)
                self.assertIn('Zero denominator',metric_display(d,r.field).definition)

    def test_shooting_and_role_definitions(self):
        self.assertIn('0.44',metric_display('player_shooting','ts_pct').definition)
        self.assertIn('s × team FGM − player FGM',metric_display('player_role','estimated_ast_pct').definition)
        self.assertIn('opponent FGA − opponent 3PA',metric_display('player_role','estimated_blk_pct').definition)
        self.assertIn('FGA + 0.44 × FTA + TOV',metric_display('player_role','tov_pct').definition)
        self.assertIn('not individual metric coverage',metric_display('player_role','team_player_box_coverage_pct').definition)
        self.assertIn('not observed on-court',TABLE_NOTES['player_role'])
        self.assertEqual(metric_display('player_role','assist_turnover_ratio').formatter,'bdaDecimal')

    def test_no_possession_source_mixing(self):
        for d,(source,job,label) in PLAYER_POSSESSION_SOURCES.items():
            q=grid_query(d,1,request())
            self.assertIn(source+'_points_per100_estimated',q.columns)
            for other,_,_ in PLAYER_POSSESSION_SOURCES.values():
                if other != source:
                    self.assertNotIn(other+'_points_per100_estimated',q.columns)
            self.assertIn('No fallback',TABLE_NOTES[d]); self.assertIn('estimated by minute share',TABLE_NOTES[d])

    def test_filter_rate_and_exposure(self):
        q=grid_query('player_shooting',1,request(filterModel={
            'ts_pct':{'filterType':'number','type':'greaterThanOrEqual','filter':55},
            'fg3_pct_denominator':{'filterType':'number','type':'greaterThanOrEqual','filter':20},
            'ts_pct_games':{'filterType':'number','type':'greaterThanOrEqual','filter':3}}))
        self.assertEqual(q.filters,(('ts_pct','>=',55),('fg3_pct_denominator','>=',20),('ts_pct_games','>=',3)))
        with self.assertRaises(ValueError):
            grid_query('player_per100_strict',1,request(sortModel=[{'colId':'estimated_points_per100_estimated','sort':'desc'}]))

    def test_chart_preserves_filters_and_player_identity(self):
        service=Mock();service.page.return_value=SimpleNamespace(rows=[],coverage=[{'receipt_sha256':'test','availability':'AVAILABLE'}],source_freshness='NOT_CHECKED',has_more=False)
        chart_selection(service,'player_role',1,request(filterModel={'estimated_usg_pct_games':{'filterType':'number','type':'greaterThan','filter':2}}),'test','estimated_usg_pct')
        q=service.page.call_args.args[0]
        self.assertEqual(q.filters,(('estimated_usg_pct_games','>',2),('estimated_usg_pct','not_null',None)))
        self.assertEqual(q.order_by,(('estimated_usg_pct','desc'),('organisation_id','asc'),('player_id','asc')))
        self.assertEqual(q.page_size,15)

    def test_csv_null_zero_precision_and_exposure(self):
        row={'first_name':'Test','organisation_id':5,'player_id':7,'ts_pct':None,'ts_pct_games':0,'ts_pct_denominator':0,'fg3_pct':33.3333333333}
        s=Selection([row],[],'NOT_CHECKED','test',False)
        out=next(csv.DictReader(io.StringIO(csv_content('player_shooting',1,s)[1:])))
        self.assertEqual(out['ts_pct'],'');self.assertEqual(out['ts_pct_games'],'0');self.assertEqual(out['ts_pct_denominator'],'0');self.assertEqual(out['fg3_pct'],'33.3333333333');self.assertEqual(out['player_id'],'7')

    def test_ranking_labels_and_sample(self):
        from dashboard.charts.ranking import ranking_figure
        field='estimated_usg_pct'
        fig=ranking_figure('player_role',field,[{'first_name':'A','last_name':'Player','team_name':'Team','games_played':9,field:23.456,field+'_games':3,field+'_denominator':17.5}])
        self.assertEqual(list(fig.data[0].x),[23.456]);self.assertIn('A Player · Team',fig.data[0].customdata[0]);self.assertIn('Metric sample GP: 3',fig.data[0].customdata[0]);self.assertIn('Pooled exposure: 17.5',fig.data[0].customdata[0])
        self.assertIn('%',fig.data[0].hovertemplate)


@skipUnless(all(importlib.util.find_spec(m) for m in ('duckdb','pyarrow')),'DuckDB and PyArrow required')
class PlayerPublicationTests(TestCase):
    def test_verified_publications_do_not_fallback(self):
        import pandas as pd
        from analytics.materialization import checkpoints
        from analytics.materialization.adapters import Result
        from analytics.materialization.registry import REGISTRY
        from analytics.materialization.state import State
        from analytics.materialization.planner import state_path
        with TemporaryDirectory() as tmp:
            data=Path(tmp)
            for job in ('players_box','players'):
                fields={c.field for spec in SPECS.values() if spec.job==job and spec.table=='player_competition_stats' for c in spec.columns}
                row=dict.fromkeys(fields,0.0);row.update(competition_id=1,organisation_id=5,player_id=7,first_name='Test',last_name='Player',team_name='A',position='G',games_played=2)
                if job=='players_box':row.update(estimated_points_per100_estimated=24.75,ts_pct=55.678)
                else:row.update(reconstructed_strict_points_per100_estimated=None,reconstructed_strict_points_per100_estimated_games=0,reconstructed_candidate_points_per100_estimated=26.5)
                frame=pd.DataFrame([row]);frames={n:frame for n in REGISTRY[job].outputs}
                with State(state_path(data)) as db:
                    token=db.start(1,job,'test');path,sha=checkpoints.publish(data,Result(1,job,frames,'COMPLETE','test',{}),'test',token);db.finish(1,job,token,'COMPLETE',receipt_path=path,receipt_sha256=sha)
            svc=QueryService(data)
            est=svc.page(grid_query('player_per100_estimated',1,request()));strict=svc.page(grid_query('player_per100_strict',1,request()));candidate=svc.page(grid_query('player_per100_candidate',1,request()))
            self.assertEqual(est.rows[0]['estimated_points_per100_estimated'],24.75)
            self.assertEqual(candidate.rows[0]['reconstructed_candidate_points_per100_estimated'],26.5)
            self.assertIsNone(strict.rows[0]['reconstructed_strict_points_per100_estimated']);self.assertEqual(strict.rows[0]['reconstructed_strict_points_per100_estimated_games'],0)
            self.assertEqual(strict.summary,{'AVAILABLE':1})


@skipUnless(all(importlib.util.find_spec(m) for m in ('dash','dash_ag_grid')),'Dash and AG Grid required')
class AdvancedPlayerUITests(TestCase):
    def test_dropdown_and_grid_contract(self):
        from dashboard.components.analytics_grid import preview,make_grid
        from dashboard.components.grid_outputs import output_panel
        options=preview(208853).children[2].children[1].children[1].options
        self.assertTrue(set(PLAYER_VIEWS)<= {o['value'] for o in options})
        d='player_role';g=make_grid(d,208853,1).children[-1]
        columns={c['field']:c for c in g.columnDefs}
        self.assertEqual(columns['estimated_usg_pct']['valueFormatter']['function'],'bdaPercent(params.value)')
        self.assertEqual(columns['estimated_usg_pct_denominator']['filter'],'agNumberColumnFilter')
        self.assertTrue(columns['player_id']['hide'])
        self.assertIn('Export filtered CSV',str(output_panel(d,{'dataset':d,'competition':208853,'revision':1})))
