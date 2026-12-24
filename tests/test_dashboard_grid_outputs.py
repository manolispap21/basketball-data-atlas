import csv
import io
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from dashboard.services.grid_outputs import (chart_selection, export_selection, csv_content, Selection, EXPORT_LIMIT, CHART_LIMIT)
from dashboard.services.queries import QueryInputError
from dashboard.charts.palette import palette


def request():
    return {'startRow':50,'endRow':100,'sortModel':[{'colId':'assists_per_game','sort':'asc'}], 'filterModel':{'games_played':{'filterType':'number','type':'greaterThanOrEqual','filter':3}}}


def page(rows=(),offset=0,more=False,receipt='abc',state='AVAILABLE',missing=()):
    return SimpleNamespace(rows=list(rows),offset=offset,has_more=more,coverage=[{'receipt_sha256':receipt,'availability':state,'missing_columns':list(missing)}],source_freshness='NOT_CHECKED')


class OutputTests(unittest.TestCase):
    def test_chart_scope_and_sort(self):
        s=Mock(); s.page.return_value=page([{'points_per_game':2}])
        result=chart_selection(s,'players',1,request(),'abc','points_per_game')
        q=s.page.call_args.args[0]
        self.assertEqual((q.offset,q.page_size),(0,CHART_LIMIT))
        self.assertEqual(q.order_by[0],('points_per_game','desc'))
        self.assertIn(('games_played','>=',3),q.filters)
        self.assertIn(('points_per_game','not_null',None),q.filters)
        self.assertEqual(result.rows,[{'points_per_game':2}])

    def test_lineup_scope(self):
        s=Mock(); s.page.return_value=page()
        chart_selection(s,'lineups',1,{'startRow':0,'endRow':50},'abc','minutes')
        self.assertIn(('size','=',5),s.page.call_args.args[0].filters)

    def test_reject_invalid_metric_or_unloaded(self):
        s=Mock()
        for metric,receipt in [('team_name','abc'),('points_per_game',None)]:
            with self.assertRaises(QueryInputError): chart_selection(s,'players',1,request(),receipt,metric)
        s.page.assert_not_called()

    def test_reject_publication_change_and_missing(self):
        s=Mock()
        for p in (page(receipt='other'),page(state='PREVIOUS_ONLY'),page(missing=['points_per_game']),page(state='INVALID_PUBLICATION')):
            s.page.return_value=p
            with self.assertRaises(QueryInputError): chart_selection(s,'players',1,request(),'abc','points_per_game')

    def test_export_batch_and_filters(self):
        s=Mock(); s.batch.return_value=SimpleNamespace(pages=(page([{'i':i} for i in range(200)],more=True),page([{'i':200}],offset=200),page(offset=400),page(offset=600),page(offset=800)))
        result=export_selection(s,'players',1,request(),'abc')
        q=s.batch.call_args.args[0]
        self.assertEqual([x.offset for x in q],[0,200,400,600,800])
        self.assertTrue(all(x.order_by[0]==('assists_per_game','asc') and ('games_played','>=',3) in x.filters for x in q))
        self.assertEqual(len(result.rows),201)
        s.batch.assert_called_once(); s.page.assert_not_called()

    def test_export_limit_no_truncation(self):
        s=Mock(); s.batch.return_value=SimpleNamespace(pages=tuple(page([{}]*200,offset=i,more=True) for i in range(0,EXPORT_LIMIT,200)))
        with self.assertRaisesRegex(QueryInputError,'no partial'): export_selection(s,'players',1,request(),'abc')
        s.batch.return_value.pages=tuple(page([{}]*200,offset=i,more=i<800) for i in range(0,EXPORT_LIMIT,200))
        self.assertEqual(len(export_selection(s,'players',1,request(),'abc').rows),1000)

    def test_export_reject_changed_or_inconsistent(self):
        s=Mock()
        for p in (page(offset=200,receipt='other'),page([{}],offset=200)):
            s.batch.return_value=SimpleNamespace(pages=(page(),p,page(offset=400),page(offset=600),page(offset=800)))
            with self.assertRaises(QueryInputError): export_selection(s,'players',1,request(),'abc')

    def test_csv_raw_numbers_null_unicode_and_formula(self):
        sel=Selection([{'first_name':'Γιάννης','last_name':' =HYPERLINK("x")','points_per_game':27.25,'reb_total_per_game':0,'assists_per_game':None}],[],'NOT_CHECKED','abc',False)
        content=csv_content('players',1,sel)
        self.assertTrue(content.startswith('\ufeff'))
        row=next(csv.DictReader(io.StringIO(content[1:])))
        self.assertEqual(row['first_name'],'Γιάννης'); self.assertEqual(row['points_per_game'],'27.25')
        self.assertEqual(row['reb_total_per_game'],'0'); self.assertEqual(row['assists_per_game'],'')
        self.assertTrue(row['last_name'].startswith("'")); self.assertEqual(row['publication_receipt_sha256'],'abc')
        sel.rows[0]['plus_minus']=-12
        self.assertEqual(next(csv.DictReader(io.StringIO(csv_content('lineups',1,sel)[1:])))['plus_minus'],'-12')


class ChartTests(unittest.TestCase):
    def test_chart_duplicates_zero_null_and_theme(self):
        from dashboard.charts.ranking import ranking_figure
        rows=[{'team_name':'A','points_per_game':2},{'team_name':'A','points_per_game':0},{'team_name':'B','points_per_game':None}]
        fig=ranking_figure('teams','points_per_game',rows,'light',1)
        self.assertEqual(list(fig.data[0].x),[2,0]); self.assertEqual(list(fig.data[0].y),[0,1])
        self.assertEqual(fig.layout.paper_bgcolor,palette('light').surface); self.assertIn('Competition 1',fig.layout.title.text)
        self.assertEqual(ranking_figure('teams','points_per_game',rows).layout.paper_bgcolor,palette('dark').surface)

    def test_percent_and_empty(self):
        from dashboard.charts.ranking import ranking_figure
        fig=ranking_figure('players','ts_pct',[{'ts_pct':55.75}])
        self.assertEqual(list(fig.data[0].x),[55.75]); self.assertEqual(fig.layout.xaxis.ticksuffix,'%')
        self.assertIn('No matching',ranking_figure('players','ts_pct',[]).layout.annotations[0].text)

    def test_signed_and_limit(self):
        from dashboard.charts.ranking import ranking_figure
        fig=ranking_figure('lineups','full_net_rating',[{'full_net_rating':-4,'players':'[1,2,3,4,5]'}]*20)
        self.assertEqual(len(fig.data[0].x),15); self.assertEqual(fig.data[0].marker.color[0],palette('dark').negative)
        self.assertIn('Full off/def poss.',fig.data[0].customdata[0])


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class OutputComponentTests(unittest.TestCase):
    def test_registered_callbacks_and_panel(self):
        from dashboard.app import create_app
        from dashboard.components.grid_outputs import output_panel
        app=create_app()
        self.assertTrue(any('output-download' in k for k in app.callback_map))
        self.assertTrue(any('output-chart-view' in k for k in app.callback_map))
        self.assertIn('Export filtered CSV',str(output_panel('players',{'dataset':'players','competition':1,'revision':1})))

    def test_csv_http_callback(self):
        import json
        from dashboard.app import create_app
        app=create_app(); identity={'dataset':'players','competition':1,'revision':1}
        def k(t): return {'type':t,**identity}
        def item(t,p,v): return {'id':k(t),'property':p,'value':v}
        output=next(x for x in app.callback_map if 'output-download' in x)
        body={'output':output,'outputs':[{'id':k('output-download'),'property':'data'},{'id':k('output-export-status'),'property':'children'}], 'inputs':[item('output-csv-button','n_clicks',1)],'state':[item('analytics-grid','getRowsRequest',request()),item('analytics-grid-receipt','data','abc'),item('analytics-grid','id',k('analytics-grid'))], 'changedPropIds':[json.dumps(k('output-csv-button'),sort_keys=True,separators=(',',':'))+'.n_clicks']}
        with patch('dashboard.components.grid_outputs.export_selection',return_value=Selection([{'points_per_game':27.25}],[],'NOT_CHECKED','abc',False)), app.server.test_client() as client:
            with client.post('/_dash-update-component',json=body) as response:
                self.assertEqual(response.status_code,200,response.get_data(as_text=True))
                self.assertIn('27.25',response.get_data(as_text=True))
