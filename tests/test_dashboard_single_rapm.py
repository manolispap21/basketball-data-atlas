import unittest
from dataclasses import replace
from importlib.util import find_spec
from dashboard.services.single_rapm import requests, validate, ranked, load, EFFECTS
from dashboard.services.queries import PageResult, QueryInputError


def page(q,rows,availability='AVAILABLE',receipt='abc'):
    return PageResult(rows,[dict(competition_id=q.competitions[0],availability=availability,receipt_sha256=receipt,missing_columns=[])],{availability:1},q.job,q.table,'NOT_CHECKED',0,200,False,0,0)


def fixture():
    qs=requests(1)
    m=dict(competition_id=1,games=5,players=10,possessions=200,connected_components=1,design_columns=20,design_rank=8,rank_deficiency=12,alpha=30)
    rows=[dict(competition_id=1,player_id=i,component_id=1,games=5,off_possessions=100,def_possessions=100,alpha=30,sample_flag='ADEQUATE_EXPOSURE_HEURISTIC',rapm_off=float(i),rapm_def=-1.,rapm_net=float(i-1),apm_off=float(i*2),apm_def=1.,apm_net=float(i*2+1)) for i in range(1,11)]
    return qs,{'summary':page(qs['summary'],[m]),'players':page(qs['players'],rows)}


class SingleRapmDashboardTests(unittest.TestCase):
    def test_requests(self):
        q=requests(1)
        self.assertEqual(q['players'].order_by,(('component_id','asc'),('player_id','asc')))
        self.assertTrue(all(x.job=='rapm' and x.competitions==(1,) and not x.diagnostics for x in q.values()))
        for v in (0,-1,True,'1'):
            with self.assertRaises(QueryInputError):requests(v)

    def test_valid(self):
        q,p=fixture();m,r=validate(p,q);self.assertEqual(m['players'],len(r))

    def test_unavailable(self):
        q,p=fixture();self.assertEqual(validate({k:page(q[k],[],'NOT_MATERIALIZED',None) for k in q},q),(None,[]))

    def test_publication_mismatch(self):
        q,p=fixture()
        for bad in (replace(p['players'],coverage=[dict(p['players'].coverage[0],receipt_sha256='different')]),replace(p['players'],has_more=True),replace(p['players'],coverage=[dict(p['players'].coverage[0],missing_columns=['rapm_net'])]),replace(p['players'],rows=[])):
            with self.assertRaises(QueryInputError):validate(dict(p,players=bad),q)

    def test_inconsistent_rows(self):
        q,p=fixture();rows=p['players'].rows
        for change in (dict(player_id=2),dict(competition_id=2),dict(alpha=5),dict(rapm_net=9),dict(off_possessions=99),dict(component_id=2),dict(sample_flag='LOW_EXPOSURE')):
            with self.assertRaises(QueryInputError):validate(dict(p,players=replace(p['players'],rows=[dict(rows[0],**change),*rows[1:]])),q)

    def test_rank_components_and_ties(self):
        q,p=fixture();rows=p['players'].rows
        rows[0]['rapm_net']=rows[1]['rapm_net'];rows[2]['component_id']=2
        r=ranked(rows[:3],'rapm_net')
        self.assertEqual([(i,x['player_id']) for i,x in r],[(1,1),(1,2),(1,3)])
        self.assertEqual([(i,x['player_id']) for i,x in ranked(rows,'rapm_net',component=1,player=2)],[(8,2)])

    def test_filter_zero_and_missing(self):
        q,p=fixture();rows=p['players'].rows
        self.assertEqual(ranked(rows,'rapm_net')[-1][1]['rapm_net'],0)
        self.assertEqual(ranked(rows,'rapm_net',possessions=101),[])
        rows[0]['rapm_net']=None;self.assertEqual(len(ranked(rows,'rapm_net')),9)
        for args in [('bad',5,100,0,0),('rapm_net',-1,100,0,0),('rapm_net',5,None,0,0)]:
            with self.assertRaises(QueryInputError):ranked(rows,*args)

    def test_same_session(self):
        q,p=fixture()
        class Service:
            def _run(self,work):
                self.session=object();return work(self.session),0,0,0
            def _read(self,session,query):
                assert self.session is session
                return p['summary' if query.table=='rapm_model_summary' else 'players']
        m,r,c=load(Service(),1);self.assertEqual(len(r),10);self.assertIn('NOT_CHECKED',c['players'])

    def test_engine_parity(self):
        from test_rapm import model_facts
        from analytics.rapm import fit_models
        q=requests(1);r,_,_,m=fit_models(model_facts(),grid=(1.,30.,100.),reps=20)
        m=m.assign(competition_id=1);r=r.assign(competition_id=1,alpha=float(m.alpha.iloc[0]))
        r=r.astype(object).where(r.notna(),None)
        summary,rows=validate({'summary':page(q['summary'],m.to_dict('records')),'players':page(q['players'],r.to_dict('records'))},q)
        self.assertEqual(summary['possessions'],360)
        self.assertEqual(len(rows),14)
        for x in rows:self.assertAlmostEqual(x['rapm_net'],x['rapm_off']+x['rapm_def'])

    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash/AG Grid not installed')
    def test_ui(self):
        from dashboard.components.single_rapm import panel,render
        from dashboard.layout import render_page
        from types import SimpleNamespace
        self.assertIn('single-rapm-load',str(render_page('/rapm',None)))
        self.assertIn('single-rapm-load',str(panel(SimpleNamespace(kind='players',ids=(1,2,3)))))
        q,p=fixture();m,r=validate(p,q)
        self.assertIn('single-rapm-1-0',str(render(m,r,{},1,'rapm_net',5,100,0,0)))
