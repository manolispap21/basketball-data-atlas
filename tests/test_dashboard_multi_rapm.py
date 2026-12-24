import json
from pathlib import Path
from tempfile import TemporaryDirectory
from importlib.util import find_spec
from unittest import TestCase,skipUnless
from unittest.mock import patch
from types import SimpleNamespace
import pandas as pd
from analytics.materialization import multi_rapm as registry
from analytics.rapm_multi import checked_facts,design_sparse,COHORT
from analytics.rapm_final import refit_one
from test_rapm_multi import facts
from dashboard.services.multi_rapm import validate,ranked,filters,token,read_bundle,choices,window_choices,load
from dashboard.services.queries import QueryInputError


def fixture():
    f=checked_facts(facts());X,ids=design_sparse(f);y=f.points.to_numpy(float)
    entry=dict(cohort=COHORT,primary_window='ALL',as_of_exclusive='2026-12-02',games=int(f.game_id.nunique()),possessions=len(f),competitions=3,bootstrap_repeats=2)
    models=[];rows=[]
    for w,years,half in [('ALL',None,None),('4Y',4,None),('4Y_DECAY',4,365.25)]:
        r,m=refit_one(f,X,ids,y,entry['as_of_exclusive'],w,years,half,30.,repeats=2 if w=='ALL' else 0)
        r['selected_by_validation']=w=='ALL';m['selected_by_validation']=w=='ALL';models.append(m);rows.extend(json.loads(r.to_json(orient='records',double_precision=15)))
    return entry,json.loads(pd.DataFrame(models).to_json(orient='records',double_precision=15)),rows

class Service:
    def __init__(self,data):self.data=data
    def _run(self,work):return work(SimpleNamespace(data=self.data)),0,0,0

class MultiDashboardTests(TestCase):
    @classmethod
    def setUpClass(cls):cls.entry,cls.models,cls.rows=fixture()
    def test_engine_parity(self):
        by,groups=validate(self.entry,self.models,self.rows)
        self.assertEqual(by['ALL']['train_possessions'],312)
        self.assertEqual(sum(r['off_possessions'] for r in groups['ALL']),1560)
        self.assertLess(by['4Y_DECAY']['effective_weighted_possessions'],by['4Y_DECAY']['train_possessions'])
    def test_invalid_coefficient_exposure(self):
        for change in (dict(rapm_net=999),dict(off_possessions=0),dict(component_id=99),dict(player_id=0),dict(alpha=1),dict(component_players=1)):
            with self.assertRaises(QueryInputError):validate(self.entry,self.models,[dict(self.rows[0],**change),*self.rows[1:]])
    def test_invalid_summary(self):
        for change in (dict(train_games=1),dict(bootstrap_repeats=0),dict(selected_by_validation=False),dict(train_last_date='2026-12-03'),dict(players=0)):
            with self.assertRaises(QueryInputError):validate(self.entry,[dict(self.models[0],**change),*self.models[1:]],self.rows)
    def test_filter_inputs(self):
        self.assertEqual(filters(token(COHORT),'PRIMARY','rapm_net',5,100,-1,50,'99')[1],99)
        for args in [('bad','ALL','rapm_net',5,100,-1,50,None),(token(COHORT),'bad','rapm_net',5,100,-1,50,None),(token(COHORT),'ALL','rapm_net',5,100,-2,50,None),(token(COHORT),'ALL','rapm_net',5,100,-1,500,None),(token(COHORT),'ALL','rapm_net',5,100,-1,50,'bad')]:
            with self.assertRaises(QueryInputError):filters(*args)
    def test_components_and_ties(self):
        rows=[dict(player_id=i,component_id=c,games=5,off_possessions=100,def_possessions=100,rapm_net=n) for i,c,n in [(1,0,2),(2,0,2),(3,0,0),(4,1,100),(5,1,200)]]
        c,count,r=ranked(rows,'rapm_net',5,100,-1,25);self.assertEqual((c,count), (0,3));self.assertEqual([x[0] for x in r],[1,1,3]);self.assertEqual(r[-1][1]['rapm_net'],0)
        c,count,r=ranked(rows,'rapm_net',5,100,-1,25,4);self.assertEqual((c,count,r[0][0]),(1,2,2))
        self.assertFalse(ranked(rows,'rapm_net',5,101,0,25)[2])
    def test_missing_role_not_ranked(self):
        r=dict(self.rows[0],rapm_net=None);self.assertEqual(ranked([r],'rapm_net',0,0,-1,25)[2],[])
    def test_duplicate_rows(self):
        with self.assertRaises(QueryInputError):validate(self.entry,self.models,[*self.rows,self.rows[0]])
    def test_real_registration_and_tamper(self):
        with TemporaryDirectory() as tmp:
            data=Path(tmp).resolve();root=data/'materialized/multi_rapm/run'
            for stage in ('sample','experiment','final'):(root/stage).mkdir(parents=True)
            (data/'materialized/catalog').mkdir()
            def manifest(stage,**kw):
                p=root/stage/'manifest.json';p.write_text(json.dumps(dict(schema_version='1.0',cohort=COHORT,**kw)),encoding='utf-8');return registry.sha(p)
            sm=manifest('sample',format='parquet',sample='SUPPORTED_FULL_TEN_EVENT_CHECKED',games=self.entry['games'],possessions=self.entry['possessions'],competitions=[{}, {}, {}])
            pd.DataFrame({'a':[1]}).to_csv(root/'experiment/temporal_test_metrics.csv',index=False)
            em=manifest('experiment',selection='VALIDATION_ONLY',sample_manifest_sha256=sm,end_exclusive=self.entry['as_of_exclusive'],validation_start='2025-01-01',test_start='2025-11-27',rows={'temporal_test_metrics':1})
            frames={'final_player_ratings':pd.DataFrame(self.rows),'final_model_summary':pd.DataFrame(self.models),'holdout_common_sample_diagnostics':pd.DataFrame({'subset':['ALL','RAPM_FULLY_KNOWN'],'coverage_pct':[100.,50.]}),'validation_learning_curve':pd.DataFrame({'a':[1]})}
            for k,f in frames.items():f.to_csv(root/'final'/(k+'.csv'),index=False)
            manifest('final',selection='FROZEN_VALIDATION_ONLY',sample_manifest_sha256=sm,experiment_manifest_sha256=em,as_of_exclusive=self.entry['as_of_exclusive'],primary_window='ALL',bootstrap_repeats=2,rows={k:len(f) for k,f in frames.items()})
            service=Service(data);self.assertEqual(choices(service),[])
            registry.register(data,[root]);opts=choices(service);self.assertEqual(len(opts),1);key=opts[0]['value']
            self.assertEqual({x['value'] for x in window_choices(service,key)},{'PRIMARY','ALL','4Y','4Y_DECAY'})
            a,b,w,c,n,r=load(service,key,'PRIMARY','rapm_net',0,0,-1,25,None);self.assertEqual(w,'ALL');self.assertTrue(r)
            with self.assertRaisesRegex(QueryInputError,'Window not published'):load(service,key,'1Y','rapm_net',0,0,-1,25,None)
            p=root/'final/final_player_ratings.csv';p.write_text(p.read_text()+'\n')
            with self.assertRaisesRegex(ValueError,'INDEX_MISMATCH'):load(service,key,'PRIMARY','rapm_net',0,0,-1,25,None)
    @skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash/AG Grid not installed')
    def test_ui(self):
        from dashboard.layout import render_page
        from dashboard.components.multi_rapm import render
        self.assertIn('multi-rapm-load',str(render_page('/rapm',None)))
        by,groups=validate(self.entry,self.models,self.rows);c,n,r=ranked(groups['ALL'],'rapm_net',0,0,-1,25)
        self.assertIn('multi-rapm-ratings',str(render(self.entry,by,'ALL',c,n,r,{})))
