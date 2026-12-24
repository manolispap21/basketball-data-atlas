import unittest
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch
from analytics.player_similarity import FEATURES, compare
from dashboard.services.player_similarity import request,load,target_options
from dashboard.services.queries import QueryInputError
from dashboard.charts.player_similarity import comparison
from test_player_similarity import bundle,p


class FakeService:
    def __init__(self,bundles,skipped=None):self.bundles=bundles;self.skipped=skipped or {};self.args=None
    def _run(self,op,*,session_type):
        from analytics.materialization.search import SearchSession
        assert session_type is SearchSession
        return op(self),0,0,0
    def similarity(self,c,pid,**kw):
        self.args=(c,pid,kw)
        a,d,m=compare(self.bundles,c,pid,kw['mode'],kw['position'],kw['top'],kw['min_coverage'])
        m.update(receipt_sha256={str(c):'abc' for c in self.bundles},skipped_competitions=self.skipped,source_freshness='NOT_CHECKED')
        return a,d,m


class SimilarityDashboardTests(unittest.TestCase):
    def q(self,**changes):
        args=dict(target='1:1',extra=['2'],mode='role',position='family',top=10,coverage=.8);args.update(changes);return request(**args)
    def service(self):return FakeService({1:bundle(1,[p(1),p(2,70)]),2:bundle(2,[p(1),p(3,53)])})
    def test_request(self):
        self.assertEqual(self.q(extra=['2','1','2']).editions,(1,2));self.assertEqual(self.q(extra=None).editions,(1,))
    def test_invalid_request(self):
        for kw in [dict(target=None),dict(target='1:0'),dict(target='1:2:3'),dict(target='0:1'),dict(extra='2'),dict(extra=list(range(2,18))),dict(mode='x'),dict(position='x'),dict(top=100),dict(coverage=.5),dict(coverage=True)]:
            with self.subTest(kw=kw),self.assertRaises(QueryInputError):self.q(**kw)
    def test_catalog_target_dedup(self):
        rows=[SimpleNamespace(ids=(1,org,9),title='Player',competition='Edition') for org in (4,5)]
        self.assertEqual(len(target_options(rows)),1);self.assertEqual(target_options(rows)[0]['value'],'1:9')
    def test_engine_parity(self):
        svc=self.service();r=load(svc,self.q());self.assertEqual([x['player_id'] for x in r['rows']],[3,2]);self.assertEqual(r['rows'][0]['similarity_score'],97);self.assertEqual(len(r['details']),12)
        self.assertEqual(svc.args[2]['competitions'],(1,2))
    def test_production(self):
        r=load(self.service(),self.q(mode='production'));self.assertEqual(len(r['details']),14)
    def test_missing_not_zero(self):
        svc=FakeService({1:bundle(1,[p(1),p(2,missing=FEATURES['role'][:1])])})
        r=load(svc,self.q(extra=[]));x=next(x for x in r['details'] if not x['shared']);self.assertIsNone(x['candidate_percentile']);self.assertIsNone(x['absolute_percentile_gap']);self.assertLess(r['rows'][0]['similarity_score'],100)
        self.assertEqual(load(svc,self.q(extra=[],coverage=1.))['rows'],[])
    def test_coverage(self):
        svc=self.service();svc.skipped={'3':'INCOMPATIBLE_COHORT'}
        self.assertEqual(load(svc,self.q(extra=[2,3]))['meta']['skipped_competitions'],svc.skipped)
        with self.assertRaises(QueryInputError):load(svc,self.q(extra=[2,3,4]))
    def test_ineligible(self):
        svc=FakeService({1:bundle(1,[p(1,base='LOW_GAMES'),p(2)])})
        with self.assertRaisesRegex(ValueError,'TARGET_NOT_ELIGIBLE'):load(svc,self.q(extra=[]))
    def test_chart_gaps(self):
        d=[dict(metric=FEATURES['role'][0],target_percentile=0,candidate_percentile=None)]
        f=comparison(d,'Target','Candidate','light');self.assertEqual(list(f.data[0].x),[0]);self.assertEqual(list(f.data[1].x),[None]);self.assertEqual(tuple(f.layout.xaxis.range),(0,100))
    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash/AG Grid not installed')
    def test_ui(self):
        from dashboard.components.player_similarity import panel,render,detail
        row=SimpleNamespace(ids=(1,2,1),title='Target',competition='Edition 1')
        self.assertIn('1:1',str(panel(row)));r=load(self.service(),self.q());self.assertIn('similarity-ranked',str(render(r)));self.assertIn('similarity-features',str(detail(r,'2:3','dark')))
