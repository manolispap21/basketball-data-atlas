"""Complete scopes, typed cells, and the interactive UI contract."""
import importlib.util
import unittest
from dataclasses import replace
from unittest.mock import Mock
from dashboard.services.queries import PageResult, QueryInputError
from dashboard.services.interactive_tables import collect_pages, complete_members, num, MAX_TABLE_ROWS
from tests import test_dashboard_queries as query_tests
request = query_tests.request


def reader(size, *, change=False, available=True):
    def read(q):
        rows=[{'player_id':i, 'points':i/10} for i in range(q.offset,min(size,q.offset+q.page_size))]
        return PageResult(rows,[{'availability':'AVAILABLE' if available else 'NOT_MATERIALIZED','receipt_sha256':'changed' if change and q.offset else 'abc'}],{},q.job,q.table,'NOT_CHECKED',q.offset,q.page_size,q.offset+len(rows)<size,1.0,2.0)
    return Mock(side_effect=read)


class CompleteScopeTests(unittest.TestCase):
    def test_multiple_pages_are_complete(self):
        read=reader(423)
        page=collect_pages(request(),read)
        self.assertEqual(len(page.rows),423)
        self.assertEqual([r['player_id'] for r in page.rows],list(range(423)))
        self.assertEqual([c.args[0].offset for c in read.call_args_list],[0,200,400])
        self.assertEqual(page.query_ms,3);self.assertFalse(page.has_more)

    def test_exact_limit_and_overflow(self):
        self.assertEqual(len(collect_pages(request(),reader(2000)).rows),2000)
        with self.assertRaisesRegex(QueryInputError,'No partial'):
            collect_pages(request(),reader(2001))

    def test_non_multiple_limit(self):
        read=reader(210);p=collect_pages(request(),read,limit=210)
        self.assertEqual(len(p.rows),210);self.assertEqual(read.call_args.args[0].page_size,10)
        with self.assertRaises(QueryInputError):collect_pages(request(),reader(211),limit=210)

    def test_publication_change(self):
        with self.assertRaisesRegex(QueryInputError,'Publication changed'):
            collect_pages(request(),reader(250,change=True))

    def test_unavailable_never_renders_rows(self):
        read=reader(12,available=False);p=collect_pages(request(),read)
        self.assertEqual(p.rows,[]);self.assertEqual(read.call_count,1)

    def test_nonzero_offset_rejected(self):
        with self.assertRaises(QueryInputError):collect_pages(request(offset=50),reader(100))

    def test_catalog_scope_cap(self):
        self.assertEqual(complete_members([1,2]),(1,2))
        with self.assertRaises(QueryInputError):complete_members(range(MAX_TABLE_ROWS+1))

    def test_raw_numeric_not_display(self):
        self.assertEqual(num(9.049,'9.0').raw,9.049)
        self.assertEqual(num(0,'0').raw,0)
        self.assertIsNone(num(None,'—').raw)
        self.assertIsNone(num(float('nan'),'—').raw)
        self.assertEqual(num('00','00').label,'00')
        self.assertEqual(num('12','12').raw,12)


# Reuse the mock fixture without inheriting its test methods.
class SessionTests(unittest.TestCase):
    def test_complete_reuses_one_verified_session(self):
        import pandas as pd
        from analytics.materialization.access import QueryResult
        fixture=query_tests.DashboardQueryTests('test_bounds_and_null');fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        def query(*args,**kw):
            end=min(423,kw['offset']+kw['limit'])
            return QueryResult(pd.DataFrame({'player_id':list(range(kw['offset'],end)),'points':[1.0]*(end-kw['offset'])}),[{'availability':'AVAILABLE','receipt_sha256':'test','missing_columns':[]}],'players_box','player_competition_stats')
        fixture.session.query.side_effect=query
        p=fixture.service.complete(request())
        self.assertEqual(len(p.rows),423)
        self.assertEqual(fixture.factory.call_count,1);self.assertEqual(fixture.session.query.call_count,3)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class InteractiveUITests(unittest.TestCase):
    def test_grid_raw_values_and_safe_links(self):
        from dash import dcc
        from dashboard.components.interactive_table import grid_data
        cols,rows=grid_data(('Player','PTS','TS%'),[[dcc.Link('Name',href='/players/1/5/7'),num(9.049,'9.0'),num(0,'0.0%')],[dcc.Link('<script>',href='javascript:alert(1)'),num(10,'10.0'),num(None,'—')]])
        self.assertEqual(cols[1]['filter'],'agNumberColumnFilter')
        self.assertEqual(cols[0]['filter'],'agTextColumnFilter')
        self.assertEqual(rows[0]['c1'],9.049);self.assertEqual(rows[1]['c1'],10)
        self.assertEqual(rows[0]['_links']['c0'],'/players/1/5/7');self.assertEqual(rows[1]['_links'],{})
        self.assertIsNone(rows[1]['c2']);self.assertEqual(rows[0]['c2'],0)

    def test_text_filter_supports_five_and_conditions(self):
        from dashboard.components.interactive_table import grid_data
        cols, _ = grid_data(('A lineup', 'Duration (s)'), [['A · B · C · D · E', num(60, '60')]])
        self.assertEqual(cols[0]['filterParams'], {'maxNumConditions': 5, 'defaultJoinOperator': 'AND'})
        self.assertEqual(cols[1]['filterParams']['maxNumConditions'], 2)

    def test_all_rows_passed_to_client_grid_and_column_controls(self):
        from dashboard.components.interactive_table import interactive_table
        panel=interactive_table(('PTS',),[[num(i,str(i))] for i in range(120)],'test-grid')
        grid=panel.children[-1]
        self.assertEqual(grid.rowModelType,'clientSide');self.assertEqual(len(grid.rowData),120)
        self.assertTrue(grid.dashGridOptions['pagination']);self.assertEqual(grid.rowData[-1]['c0'],119)
        self.assertIn('Visible columns',str(panel.children[1]))
        self.assertTrue(grid.columnDefs[0]['sortable'])

    def test_column_selection_registered(self):
        from dashboard.app import create_app
        app=create_app()
        self.assertTrue(any('profile-grid-table' in k and 'columnDefs' in k for k in app.callback_map))

    def test_player_minutes_are_decimal_for_filters_and_dnp_is_null(self):
        from dashboard.components.player_profile import render_box
        from types import SimpleNamespace
        rows=[dict(participation='PLAYED',seconds_played=95,game_id=1),dict(participation='DNP',seconds_played=0,points=999,game_id=2)]
        p=render_box(1,'games',SimpleNamespace(rows=rows),'abc','AVAILABLE')
        data=p.children[-1].children[-1].rowData
        self.assertAlmostEqual(data[0]['c6'],95/60);self.assertEqual(data[0]['_labels']['c6'],'1:35')
        self.assertIsNone(data[1]['c6']);self.assertIsNone(data[1]['c7'])
