import importlib.util
import math
import json
from unittest.mock import patch
from types import SimpleNamespace
import tempfile
import unittest
from dashboard.services.grid_queries import (SPECS, grid_query, competition_id, block_response, block_status, check_receipt)
from dashboard.services.queries import QueryInputError


def req(**changes):
    return dict(startRow=0,endRow=50,sortModel=[],filterModel={}) | changes


class GridQueryTests(unittest.TestCase):
    def test_all_specs_valid(self):
        for name,spec in SPECS.items():
            q=grid_query(name,208853,req())
            self.assertEqual((q.job,q.table),(spec.job,spec.table))
            self.assertEqual(q.page_size,50)
            self.assertTrue(set(spec.keys)<=set(x[0] for x in q.order_by))

    def test_order_and_offset(self):
        q=grid_query('players','208853',req(startRow=50,endRow=100,sortModel=[{'colId':'assists_per_game','sort':'asc'}]))
        self.assertEqual(q.offset,50)
        self.assertEqual(q.order_by,(('assists_per_game','asc'),('organisation_id','asc'),('player_id','asc')))

    def test_fixed_lineup_scope(self):
        q=grid_query('lineups',1,req(filterModel={'minutes':{'filterType':'number','type':'greaterThanOrEqual','filter':10}}))
        self.assertEqual(q.filters,(('size','=',5),('minutes','>=',10)))

    def test_range_and_null(self):
        q=grid_query('players',1,req(filterModel={'games_played':{'filterType':'number','type':'inRange','filter':3,'filterTo':8},'ts_pct':{'filterType':'number','type':'notBlank'}}))
        self.assertEqual(q.filters,(('games_played','>=',3),('games_played','<=',8),('ts_pct','not_null',None)))

    def test_invalid_ids_and_blocks(self):
        for comp in (True,0,-1,'abc','1.2','2'*100,1.0):
            with self.assertRaises(QueryInputError): competition_id(comp)
        for r in (req(startRow=1),req(endRow=100),req(startRow=False),req(startRow=-50,endRow=0)):
            with self.assertRaises(QueryInputError): grid_query('players',1,r)

    def test_invalid_sort(self):
        for sort in ([{'colId':'x','sort':'desc'}],[{'colId':'points_per_game','sort':'DROP'}],[{'colId':'player_id','sort':'asc'}]*2):
            with self.assertRaises(QueryInputError): grid_query('players',1,req(sortModel=sort))

    def test_invalid_filters(self):
        for field,item in [('last_name',{'filterType':'text','type':'contains','filter':'a'}),('points_per_game',{'filterType':'number','type':'equals','filter':math.nan}),('points_per_game',{'filterType':'number','type':'equals','filter':True}),('points_per_game',{'filterType':'number','operator':'OR'}),('points_per_game',{'filterType':'number','type':'inRange','filter':8,'filterTo':3})]:
            with self.assertRaises(QueryInputError): grid_query('players',1,req(filterModel={field:item}))

    def test_response_unknown_and_final_count(self):
        p=SimpleNamespace(rows=[{'x':0},{'x':None}],offset=50,has_more=True)
        self.assertEqual(block_response(p),{'rowData':p.rows})
        p.has_more=False
        self.assertEqual(block_response(p),{'rowData':p.rows,'rowCount':52})

    def test_receipt_change_detected(self):
        p=SimpleNamespace(coverage=[{"receipt_sha256":"a"}])
        self.assertEqual(check_receipt(p,None),(True,"a"))
        self.assertEqual(check_receipt(p,"a"),(True,"a"))
        self.assertEqual(check_receipt(p,"b"),(False,"b"))
        p.coverage=[{"receipt_sha256":None}]
        self.assertEqual(check_receipt(p,"a"),(False,"a"))

    def test_empty_vs_unavailable(self):
        p=SimpleNamespace(rows=[],offset=0,summary={'AVAILABLE':1},source_freshness='NOT_CHECKED',query_ms=1)
        self.assertIn('No matching rows',block_status(p))
        p.summary={'INVALID_PUBLICATION':1}
        self.assertIn('No available rows',block_status(p))
        self.assertIn('INVALID_PUBLICATION',block_status(p))


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class GridComponentTests(unittest.TestCase):
    def test_community_grid_config(self):
        from dashboard.components.analytics_grid import make_grid
        g=make_grid('players',208853,1).children[-1]
        self.assertFalse(g.enableEnterpriseModules)
        self.assertEqual(g.rowModelType,'infinite')
        self.assertEqual(g.dashGridOptions['cacheBlockSize'],50)
        self.assertEqual(g.dashGridOptions['maxBlocksInCache'],2)
        self.assertEqual(g.id['competition'],208853)

    def test_page_and_local_resources(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        with tempfile.TemporaryDirectory() as root:
            app=create_app(DashboardConfig(root))
            with app.server.test_client() as client:
                response=client.get('/')
                index=response.get_data(as_text=True); response.close()
                self.assertIn('dash_ag_grid',index)
                self.assertNotRegex(index,r'(?:src|href)=[\"\']https?://')
                response=client.post('/_dash-update-component',json={'output':'page-content.children','outputs':{'id':'page-content','property':'children'},'inputs':[{'id':'dashboard-url','property':'pathname','value':'/leaders'},{'id':'refresh-catalog','property':'n_clicks','value':0},{'id':'dashboard-url','property':'search','value':''}],'state':[],'changedPropIds':['dashboard-url.pathname']})
                self.assertEqual(response.status_code,200)
                self.assertIn('Statistical leaderboards',response.get_data(as_text=True)); response.close()
                response=client.post('/_dash-update-component',json={'output':'grid-host.children','outputs':{'id':'grid-host','property':'children'},'inputs':[{'id':'grid-apply','property':'n_clicks','value':1}],'state':[{'id':'grid-competition','property':'value','value':'208853'},{'id':'grid-dataset','property':'value','value':'players'}],'changedPropIds':['grid-apply.n_clicks']})
                self.assertEqual(response.status_code,200,response.get_data(as_text=True))
                self.assertIn('infinite',response.get_data(as_text=True)); response.close()

    def test_block_callback_and_publication_change(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        with tempfile.TemporaryDirectory() as root:
            app=create_app(DashboardConfig(root))
            identity={'dataset':'players','competition':208853,'revision':1}
            grid={'type':'analytics-grid',**identity}
            status={'type':'analytics-grid-status',**identity}
            receipt={'type':'analytics-grid-receipt',**identity}
            key=next(k for k in app.callback_map if 'getRowsResponse' in k)
            outputs=[{'id':grid,'property':'getRowsResponse'},{'id':status,'property':'children'},{'id':receipt,'property':'data'}]
            page=SimpleNamespace(rows=[{'points_per_game':0}],offset=0,has_more=False,summary={'AVAILABLE':1},coverage=[{'receipt_sha256':'test'}],source_freshness='NOT_CHECKED',query_ms=3)
            with patch('dashboard.services.queries.QueryService.page',return_value=page) as read, app.server.test_client() as client:
                for previous in (None,'old'):
                    response=client.post('/_dash-update-component',json={'output':key,'outputs':outputs,'inputs':[{'id':grid,'property':'getRowsRequest','value':req()}],'state':[{'id':grid,'property':'id','value':grid},{'id':receipt,'property':'data','value':previous}],'changedPropIds':[json.dumps(grid,sort_keys=True,separators=(',',':'))+'.getRowsRequest']})
                    self.assertEqual(response.status_code,200,response.get_data(as_text=True))
                    result=response.get_json()['response']
                    got=result[json.dumps(grid,sort_keys=True,separators=(',',':'))]['getRowsResponse']
                    self.assertEqual(got['rowData'],page.rows if previous is None else [])
                    response.close()
                self.assertEqual(read.call_count,2)
