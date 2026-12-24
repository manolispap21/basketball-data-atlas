import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from dashboard.metric_display import metric_display, TABLE_NOTES, coverage_message
from dashboard.services.grid_queries import SPECS, block_status, grid_query


class MetricDisplayTests(unittest.TestCase):
    def test_every_column_has_definition(self):
        for dataset, spec in SPECS.items():
            for col in spec.columns:
                with self.subTest(dataset=dataset, column=col.field):
                    m = metric_display(dataset, col.field)
                    self.assertTrue(m.tooltip and m.unit and m.definition)
                    self.assertGreaterEqual(m.width, 75)

    def test_percentage_scale_and_formula(self):
        for dataset in ('players','teams'):
            for field in ('fg3_pct','ts_pct'):
                m = metric_display(dataset,field)
                self.assertEqual(m.formatter,'bdaPercent')
                self.assertIn('0–100',m.unit)
            self.assertIn('0.44',metric_display(dataset,'ts_pct').definition)

    def test_scope_and_denominators(self):
        self.assertIn('DNP',metric_display('players','games_played').definition)
        self.assertIn('box scores',metric_display('teams','games_played').definition)
        self.assertIn('differ from GP',metric_display('players','points_per_game').definition)
        self.assertIn('not possession coverage',metric_display('teams','box_coverage_pct').definition)
        self.assertIn('100 possessions',metric_display('lineups','full_net_rating').unit)
        self.assertIn('not supported-full',TABLE_NOTES['lineups'])
        self.assertNotIn('supported-full',TABLE_NOTES['players'])

    def test_raw_numeric_filter(self):
        q = grid_query('players',208853,{'startRow':0,'endRow':50,'filterModel':{'ts_pct':{'filterType':'number','type':'greaterThan','filter':55.75}}})
        self.assertEqual(q.filters,(('ts_pct','>',55.75),))

    def test_coverage_not_freshness(self):
        text = coverage_message({'AVAILABLE':1},'NOT_CHECKED',[{'missing_columns':['x']}])
        self.assertIn('AVAILABLE: 1',text)
        self.assertIn('NOT_CHECKED',text)
        self.assertIn('columns are absent',text)
        self.assertNotIn('validated',text.lower())

    def test_empty_vs_unavailable(self):
        for state, expected in [('AVAILABLE','No matching rows'),('EMPTY','No matching rows'),('UNAVAILABLE','No available rows'),('INVALID_PUBLICATION','No available rows'),('PREVIOUS_ONLY','No available rows')]:
            page=SimpleNamespace(rows=[],offset=0,summary={state:1},source_freshness='NOT_CHECKED',query_ms=2,coverage=[])
            self.assertIn(expected,block_status(page))
            self.assertIn(state,block_status(page))

    def test_unknown_metric_does_not_invent_definition(self):
        with self.assertRaises(KeyError): metric_display('players','invented_metric')

    def test_formatters_registered_locally(self):
        js=(Path(__file__).resolve().parents[1]/'dashboard/assets/dashAgGridFunctions.js').read_text(encoding='utf-8')
        for dataset,spec in SPECS.items():
            for col in spec.columns:
                self.assertIn('f.'+metric_display(dataset,col.field).formatter+' = function',js)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class MetricGridTests(unittest.TestCase):
    def test_column_contract_and_glossary(self):
        from dashboard.components.analytics_grid import make_grid
        for dataset,spec in SPECS.items():
            panel=make_grid(dataset,208853,1)
            grid=panel.children[-1]
            expected_fields = [col.field for col in spec.columns]
            if dataset == 'lineups':
                expected_fields.insert(expected_fields.index('players'), 'lineup_names')
            self.assertEqual([d['field'] for d in grid.columnDefs], expected_fields)
            definitions = {d['field']: d for d in grid.columnDefs}
            if dataset == 'lineups':
                names = definitions['lineup_names']
                self.assertFalse(names['sortable'])
                self.assertFalse(names['filter'])
                self.assertTrue(names['headerTooltip'])
                self.assertTrue(definitions['players']['hide'])
            for col in spec.columns:
                definition = definitions[col.field]
                meta=metric_display(dataset,col.field)
                self.assertEqual(definition['headerTooltip'],meta.tooltip)
                self.assertEqual(definition['valueFormatter']['function'],meta.formatter+'(params.value)')
                self.assertFalse(definition['useValueFormatterForExport'])
                self.assertEqual(definition['filter']=='agNumberColumnFilter',col.kind in ('number','integer'))
            self.assertIn('Metric definitions',str(panel))

    def test_local_formatter_asset(self):
        from dashboard.app import create_app
        app=create_app()
        with app.server.test_client() as client:
            with client.get('/assets/dashAgGridFunctions.js') as response:
                self.assertEqual(response.status_code,200)
                self.assertIn('bdaPercent',response.get_data(as_text=True))
