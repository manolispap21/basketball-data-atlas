import unittest
from dataclasses import replace
from types import SimpleNamespace
from importlib.util import find_spec
from dashboard.services.comparisons import groups,metrics,request,queries,load,metric_value,merge_options,options
from dashboard.services.entity_catalog import Entry
from dashboard.services.leaderboards import METRICS
from dashboard.services.queries import QueryInputError,PageResult
from dashboard.charts.comparisons import comparison

KEY='players:players_box:fg3_pct'
GROUP=METRICS[KEY].group
PATHS=['/players/1/2/3','/players/2/4/3']

class ComparisonsTests(unittest.TestCase):
    def fixture(self):
        q=request('players',PATHS,GROUP,KEY)
        entries=[Entry('players',ids,'Player A',f'Edition {ids[0]}',(('team_name','Team A'),),'') for ids in q.ids]
        qs=queries(q); pages=[]
        for i,(query,ids) in enumerate(zip(qs,q.ids)):
            row=dict(zip(('competition_id','organisation_id','player_id'),ids))
            row.update(games_played=5,fg3_pct=0 if i==0 else 40,fg3_pct_games=4,fg3_pct_denominator=20)
            pages.append(PageResult([row],[dict(competition_id=ids[0],availability='AVAILABLE',receipt_sha256=str(i))],{'AVAILABLE':1},query.job,query.table,'NOT_CHECKED',0,2,False,1,1))
        service=SimpleNamespace(batch=lambda qs:SimpleNamespace(pages=pages))
        catalog=SimpleNamespace(detail=lambda kind,ids:(None,next((e for e in entries if e.ids==ids),None)))
        return q,entries,pages,service,catalog

    def test_contracts_and_limits(self):
        count=0
        for kind,paths in [('players',PATHS),('teams',['/teams/1/2','/teams/2/4'])]:
            for group in groups(kind):
                ms=metrics(kind,group);count+=len(ms)
                q=request(kind,paths,group,next(iter(ms)))
                qs=queries(q)
                self.assertEqual(len(qs),2)
                self.assertEqual(len({(m.job,m.table) for m in ms.values()}),1)
                for query,ids in zip(qs,q.ids):
                    self.assertLessEqual(len(query.columns),64)
                    self.assertEqual(query.competitions,(ids[0],))
                    self.assertIn(('organisation_id','=',ids[1]),query.filters)
                    for m in ms.values():
                        self.assertTrue({m.field,m.games,*(s for s,_ in m.samples)}<=set(query.columns))
        self.assertEqual(count,len(METRICS))

    def test_invalid_selection(self):
        for paths in [[],PATHS[:1],PATHS*3,[PATHS[0]]*2,['/teams/1/2',PATHS[1]],['/players/0/2/3',PATHS[1]],['/players/01/2/3',PATHS[1]]]:
            with self.assertRaises(QueryInputError):request('players',paths,GROUP,KEY)
        with self.assertRaises(QueryInputError):request('players',PATHS,'Traditional',KEY)

    def test_same_player_other_edition_and_team(self):
        q=request('players',PATHS+['/players/1/4/3'],GROUP,KEY)
        self.assertEqual(len(q.ids),3)

    def test_keep_selected_options(self):
        _,entries,*_=self.fixture();a,b=options(entries)
        self.assertEqual(merge_options([a],[a['value']],[b]),[a,b])
        self.assertEqual(merge_options([a],[],[b]),[b])
        self.assertIn('Team A',a['label'])

    def test_zero_and_missing_samples(self):
        m=METRICS[KEY];row=dict(fg3_pct=0,fg3_pct_games=3,fg3_pct_denominator=10)
        self.assertEqual(metric_value(row,m)['value'],0)
        for k in ('fg3_pct_games','fg3_pct_denominator'):
            self.assertIsNone(metric_value(dict(row,**{k:0}),m)['value'])
            self.assertIsNone(metric_value(dict(row,**{k:None}),m)['value'])
        self.assertIsNone(metric_value(dict(row,fg3_pct=float('nan')),m)['value'])

    def test_read_and_identity(self):
        q,_,pages,service,catalog=self.fixture();r=load(service,q,catalog)
        self.assertEqual([x['values'][KEY]['value'] for x in r],[0,40])
        self.assertEqual([x['edition'] for x in r],[1,2])
        self.assertEqual([x['receipt'] for x in r],['0','1'])
        pages[0].rows[0]['organisation_id']=99
        with self.assertRaises(QueryInputError):load(service,q,catalog)

    def test_missing_and_unavailable(self):
        q,_,pages,service,catalog=self.fixture()
        pages[0]=replace(pages[0],rows=[])
        pages[1]=replace(pages[1],rows=[],coverage=[dict(competition_id=2,availability='PREVIOUS_ONLY',receipt_sha256='old')])
        r=load(service,q,catalog)
        self.assertEqual([x['status'] for x in r],['NO_ENTITY_ROW','UNAVAILABLE'])
        self.assertEqual([x['values'][KEY]['value'] for x in r],[None,None])

    def test_duplicates_and_coverage(self):
        q,_,pages,service,catalog=self.fixture();p=pages[0]
        for bad in [replace(p,rows=p.rows*2),replace(p,has_more=True),replace(p,coverage=[dict(p.coverage[0],competition_id=99)]),replace(p,coverage=[])]:
            pages[0]=bad
            with self.assertRaises(QueryInputError):load(service,q,catalog)

    def test_same_edition_receipt(self):
        q,entries,pages,service,catalog=self.fixture()
        q=request('players',[PATHS[0],'/players/1/4/3'],GROUP,KEY)
        entries[1]=replace(entries[1],ids=q.ids[1]);pages[1]=replace(pages[1],rows=[dict(pages[1].rows[0],competition_id=1)],coverage=[dict(pages[1].coverage[0],competition_id=1)])
        with self.assertRaises(QueryInputError):load(service,q,catalog)
        pages[1]=replace(pages[1],coverage=[dict(pages[1].coverage[0],receipt_sha256='0')])
        self.assertEqual(len(load(service,q,catalog)),2)

    def test_chart_preserves_zero_and_missing(self):
        q,_,pages,service,catalog=self.fixture();pages[1]=replace(pages[1],rows=[])
        rows=load(service,q,catalog);f=comparison(rows,KEY,METRICS[KEY],'light')
        self.assertEqual(list(f.data[0].y),[0,None]);self.assertEqual(f.layout.yaxis.ticksuffix,'%')
        self.assertNotEqual(f.data[0].x[0],f.data[0].x[1])

    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash/AG Grid not installed')
    def test_ui(self):
        from dashboard.components.comparisons import panel,render
        q,_,_,service,catalog=self.fixture()
        self.assertIn('compare-selected',str(panel()))
        body=str(render(load(service,q,catalog),q))
        self.assertIn('compare-values',body);self.assertIn('compare-samples',body)
        self.assertIn('compare-figure',body)
        from dashboard.layout import render_page
        self.assertIn('compare-selected',str(render_page('/compare',None)))
