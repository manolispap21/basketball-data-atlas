"""Advanced-team grid contracts, independent of Dash where practical."""
import csv
import importlib.util
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock

from dashboard.metric_display import metric_display, TABLE_NOTES
from dashboard.services.grid_queries import SPECS, TEAM_RATING_SOURCES, grid_query
from dashboard.services.grid_outputs import Selection, csv_content, chart_selection
from dashboard.services.queries import QueryService


def request(**kwargs):
    return dict(startRow=0, endRow=50, sortModel=[], filterModel={}) | kwargs


class AdvancedTeamTests(TestCase):
    def test_exact_source_and_scope(self):
        expected = {'team_estimated': ('estimated','teams_box'), 'team_candidate': ('reconstructed_candidate','teams'),
                    'team_reference': ('reconstructed_reference_checked','teams'), 'team_strict': ('reconstructed_strict','teams')}
        for dataset,(source,job) in expected.items():
            q=grid_query(dataset,208853,request())
            self.assertEqual((q.job,q.table,q.competitions),(job,'team_competition_stats',(208853,)))
            self.assertEqual(q.order_by,((source+'_net_rating','desc'),('organisation_id','asc')))
            for k in ('games','coverage_pct','pace_games','possessions','opp_possessions','ortg','drtg','pace','tov_pct'):
                self.assertIn(source+'_'+k,q.columns)
            other={s[0] for d,s in TEAM_RATING_SOURCES.items() if d!=dataset}
            self.assertFalse(any(c.startswith(o+'_') for c in q.columns for o in other))

    def test_filter_and_sort_use_actual_columns(self):
        source='reconstructed_strict'
        q=grid_query('team_strict',1,request(filterModel={source+'_games':{'filterType':'number','type':'greaterThanOrEqual','filter':3},source+'_coverage_pct':{'filterType':'number','type':'greaterThanOrEqual','filter':75}},sortModel=[{'colId':source+'_drtg','sort':'asc'}]))
        self.assertEqual(q.filters,((source+'_games','>=',3),(source+'_coverage_pct','>=',75)))
        self.assertEqual(q.order_by,((source+'_drtg','asc'),('organisation_id','asc')))
        with self.assertRaises(ValueError):
            grid_query('team_strict',1,request(sortModel=[{'colId':'estimated_ortg','sort':'desc'}]))

    def test_factors_and_units(self):
        q=grid_query('team_factors',1,request())
        self.assertEqual(q.job,'teams_box')
        for field in ('efg_pct','oreb_pct','ft_made_rate_pct','ft_attempt_rate_pct','ts_pct'):
            self.assertIn(field,q.columns); self.assertIn('opp_'+field,q.columns)
        self.assertIn('estimated_tov_pct',q.columns); self.assertIn('estimated_opponent_tov_pct',q.columns)
        self.assertIn('FTM / FGA',metric_display('team_factors','ft_made_rate_pct').definition)
        self.assertIn('FTA / FGA',metric_display('team_factors','ft_attempt_rate_pct').definition)
        self.assertIn('different games',TABLE_NOTES['team_factors'])

    def test_coverage_and_precision(self):
        self.assertIn('not scheduled games',metric_display('team_estimated','estimated_coverage_pct').definition)
        self.assertIn('timed eligible games',metric_display('team_strict','reconstructed_strict_pace').definition)
        self.assertIn('empty tails',TABLE_NOTES['team_candidate'])
        self.assertEqual(metric_display('team_estimated','estimated_possessions').formatter,'bdaDecimal')
        self.assertEqual(metric_display('team_strict','reconstructed_strict_ppp').formatter,'bdaThreeDecimals')

    def test_chart_requests_match_selected_source_and_filter(self):
        service=Mock(); source='reconstructed_reference_checked'
        service.page.return_value=SimpleNamespace(rows=[],coverage=[{'receipt_sha256':'test','availability':'AVAILABLE'}],source_freshness='NOT_CHECKED',has_more=False)
        chart_selection(service,'team_reference',1,request(filterModel={source+'_games':{'filterType':'number','type':'greaterThan','filter':0}}),'test',source+'_net_rating')
        q=service.page.call_args.args[0]
        self.assertEqual(q.job,'teams');self.assertEqual(q.page_size,15)
        self.assertEqual(q.filters,((source+'_games','>',0),(source+'_net_rating','not_null',None)))

    def test_csv_null_and_zero_keep_distinct(self):
        source='reconstructed_strict'
        s=Selection([{'team_name':'A',source+'_games':0,source+'_net_rating':None}],[],'NOT_CHECKED','test',False)
        row=next(csv.DictReader(io.StringIO(csv_content('team_strict',1,s)[1:])))
        self.assertEqual(row[source+'_games'],'0');self.assertEqual(row[source+'_net_rating'],'')
        self.assertNotIn('estimated_net_rating',row)

    def test_chart_sample_and_precision(self):
        from dashboard.charts.ranking import ranking_figure
        source='reconstructed_strict'; field=source+'_ppp'
        fig=ranking_figure('team_strict',field,[{'team_name':'A',field:1.12345,source+'_games':2,source+'_pace_games':1,source+'_possessions':140,source+'_opp_possessions':141,source+'_coverage_pct':50}])
        self.assertEqual(list(fig.data[0].x),[1.12345]);self.assertIn('Rating GP: 2',fig.data[0].customdata[0]);self.assertIn('Pace GP: 1',fig.data[0].customdata[0]);self.assertIn('.3f',fig.data[0].hovertemplate)


@skipUnless(all(importlib.util.find_spec(m) for m in ('duckdb','pyarrow')),'DuckDB and PyArrow required')
class AdvancedPublicationTests(TestCase):
    def test_verified_sources_and_no_fallback(self):
        import pandas as pd
        from analytics.materialization import checkpoints
        from analytics.materialization.adapters import Result
        from analytics.materialization.registry import REGISTRY
        from analytics.materialization.state import State
        from analytics.materialization.planner import state_path
        with TemporaryDirectory() as tmp:
            data=Path(tmp)
            for job in ('teams_box','teams'):
                fields={c.field for spec in SPECS.values() if spec.job==job and spec.table=='team_competition_stats' for c in spec.columns}
                row=dict.fromkeys(fields,0.0);row.update(competition_id=1,organisation_id=5,team_name='A',games_played=2,estimated_net_rating=7.25)
                if job=='teams': row.update(reconstructed_strict_games=0,reconstructed_strict_net_rating=None,reconstructed_candidate_net_rating=9.0)
                frame=pd.DataFrame([row]);frames={n:frame for n in REGISTRY[job].outputs}
                with State(state_path(data)) as db:
                    token=db.start(1,job,'test');path,sha=checkpoints.publish(data,Result(1,job,frames,'COMPLETE','test',{}),'test',token);db.finish(1,job,token,'COMPLETE',receipt_path=path,receipt_sha256=sha)
            svc=QueryService(data)
            est=svc.page(grid_query('team_estimated',1,request()));strict=svc.page(grid_query('team_strict',1,request()));candidate=svc.page(grid_query('team_candidate',1,request()))
            self.assertEqual(est.rows[0]['estimated_net_rating'],7.25);self.assertEqual(candidate.rows[0]['reconstructed_candidate_net_rating'],9.0)
            self.assertEqual(strict.rows[0]['reconstructed_strict_games'],0);self.assertIsNone(strict.rows[0]['reconstructed_strict_net_rating'])
            self.assertEqual(strict.summary,{'AVAILABLE':1})


@skipUnless(all(importlib.util.find_spec(m) for m in ('dash','dash_ag_grid')),'Dash and AG Grid required')
class AdvancedGridUITests(TestCase):
    def test_dropdown_and_grid_contract(self):
        from dashboard.components.analytics_grid import preview,make_grid
        from dashboard.components.grid_outputs import output_panel
        panel=preview(208853);controls=panel.children[2].children
        self.assertTrue(controls[0].children[1].readOnly)
        options=controls[1].children[1].options
        self.assertEqual({o['value'] for o in options},set(SPECS))
        g=make_grid('team_reference',208853,1).children[-1]
        self.assertEqual(g.columnDefs[6]['field'],'reconstructed_reference_checked_net_rating')
        self.assertIn('Export filtered CSV',str(output_panel('team_reference',{'dataset':'team_reference','competition':208853,'revision':1})))
