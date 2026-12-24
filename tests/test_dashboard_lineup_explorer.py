import importlib.util
import unittest
from types import SimpleNamespace
from dashboard.services.lineup_explorer import (scope_spec, lineup_query, exact_players, validate_page, METHODS)
from dashboard.services.lineup_labels import label_rows
from dashboard.services.queries import QueryInputError


def config(**kw):
    return dict(scope='teams',org=6,game=0,size=2,method='supported_full',minutes=5,possessions=10,players=None,period=None) | kw


def req(**kw):
    return dict(startRow=0,endRow=50,sortModel=[],filterModel={}) | kw


def page(rows,token='receipt'):
    return SimpleNamespace(rows=rows,coverage=[dict(availability='AVAILABLE',receipt_sha256=token)])


class LineupExplorerTests(unittest.TestCase):
    def test_sizes_and_methods(self):
        for size in (2,3,4,5):
            for method in METHODS:
                q=lineup_query(1,config(size=size,method=method),req())
                self.assertIn(('size','=',size),q.filters)
                self.assertIn((method+'_off_possessions','>=',10),q.filters)
                self.assertIn((method+'_def_possessions','>=',10),q.filters)
                self.assertIn(method+'_net_rating',q.columns)
                self.assertEqual(q.table,'lineup_competition_stats')
                self.assertIn(('organisation_id','=',6),q.filters)

    def test_competition_and_game_scopes(self):
        q=lineup_query(1,config(scope='competitions',org=0),req())
        self.assertNotIn('organisation_id',[x[0] for x in q.filters])
        for period in (None,4,5):
            q=lineup_query(1,config(scope='games',org=0,game=99,period=period),req())
            self.assertEqual(q.table,'lineup_game_stats' if period is None else 'lineup_period_stats')
            self.assertIn(('game_id','=',99),q.filters)
            if period is not None:self.assertIn(('period_number','=',period),q.filters)

    def test_exact_canonical(self):
        self.assertEqual(exact_players(' 22, 7 ',2),'[7,22]')
        self.assertEqual(exact_players([22,7],2),'[7,22]')
        self.assertIsNone(exact_players([],2))
        q=lineup_query(1,config(players=[22,7]),req())
        self.assertIn(('players','=','[7,22]'),q.filters)

    def test_invalid_combinations(self):
        for bad in ([1],[1,1],[True,2],[0,2],['1',2],'1,abc','1,2,3',[[1],2]):
            with self.assertRaises((QueryInputError,TypeError)):exact_players(bad,2)

    def test_invalid_scope_and_thresholds(self):
        for kw in (dict(size=1),dict(size=True),dict(method='bogus'),dict(minutes=-1),dict(minutes=float('nan')),dict(possessions=1.5),dict(org=0),dict(period=1),dict(game=3)):
            with self.assertRaises(QueryInputError):lineup_query(1,config(**kw),req())

    def test_global_sort_and_filter(self):
        q=lineup_query(1,config(),req(startRow=150,endRow=200,sortModel=[dict(colId='supported_full_net_rating',sort='desc')],filterModel={'minutes':dict(filterType='number',type='greaterThanOrEqual',filter=20)}))
        self.assertEqual(q.offset,150)
        self.assertEqual(q.order_by,(('supported_full_net_rating','desc'),('organisation_id','asc'),('size','asc'),('players','asc')))
        self.assertIn(('minutes','>=',20),q.filters)

    def test_reject_display_name_sort(self):
        with self.assertRaises(QueryInputError):lineup_query(1,config(),req(sortModel=[dict(colId='lineup_names',sort='asc')]))

    def test_validated_identity_and_receipt(self):
        q=lineup_query(1,config(),req()); row=dict(competition_id=1,organisation_id=6,size=2,players='[7,22]')
        self.assertEqual(validate_page(page([row]),q),'receipt')
        for rows in ([dict(row,organisation_id=8)],[dict(row,competition_id=2)],[dict(row,players='[22,7]')],[dict(row,players='[7,7]')],[row,row]):
            with self.assertRaises(QueryInputError):validate_page(page(rows),q)
        with self.assertRaises(QueryInputError):validate_page(page([row],None),q)
        self.assertIsNone(validate_page(page([],None),q))

    def test_labels_all_sizes(self):
        for n in (2,3,4,5):
            import json
            ids=list(range(1,n+1));r={'size':n,'players':json.dumps(ids),'organisation_id':6}
            names={(1,6,p):SimpleNamespace(fields=(('first_name',str(p)),('last_name','Name'))) for p in ids}
            self.assertEqual(label_rows(1,[r],names)[0]['lineup_names'],' · '.join(f'{p} Name' for p in ids))
            self.assertEqual(label_rows(2,[r],names)[0]['lineup_names'],' · '.join(f'ID {p}' for p in ids))


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class LineupExplorerUITests(unittest.TestCase):
    def test_grid_is_infinite_and_callbacks_registered(self):
        from dashboard.components.lineup_explorer import make_grid, ident
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        import tempfile
        g=make_grid(ident('load','teams',1,6,0,1),config()).children[-1]
        self.assertEqual(g.rowModelType,'infinite')
        self.assertFalse(g.enableEnterpriseModules)
        self.assertEqual(g.dashGridOptions['cacheBlockSize'],50)
        with tempfile.TemporaryDirectory() as root:
            app=create_app(DashboardConfig(root))
            self.assertTrue(any('lineup-explorer-grid' in k and 'getRowsResponse' in k for k in app.callback_map))
