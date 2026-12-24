import json
from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec
from unittest import TestCase,skipUnless
from types import SimpleNamespace
import pandas as pd
from analytics.rapm import fit_models
from analytics.rapm_multi import checked_facts,design_sparse,temporal_experiments
from analytics.rapm_final import diagnostics,learning_curve,frozen_choices,refit_one
from test_rapm import model_facts
from test_rapm_multi import facts
from test_dashboard_single_rapm import page
from dashboard.services import rapm_reliability as rr
from dashboard.services.queries import QueryInputError
from dashboard.services.multi_rapm import validate


def records(frame):return json.loads(frame.to_json(orient='records',double_precision=15))


class ReliabilityTests(TestCase):
    @classmethod
    def setUpClass(cls):
        p,a,n,m=fit_models(model_facts(),grid=(1.,30.,100.),reps=20)
        cls.m=records(m.assign(competition_id=1))[0];cls.p=records(p.assign(competition_id=1,alpha=cls.m['alpha']))
        cls.a=records(a.assign(competition_id=1));cls.n=records(n.assign(competition_id=1))
        f=checked_facts(facts());X,ids=design_sparse(f);T,_=design_sparse(f,team=True);y=f.points.to_numpy(float)
        windows={'ALL':(None,None),'4Y_DECAY':(4,365.25)}
        tables=temporal_experiments(facts(),grid=(10.,100.),windows=[(k,*v) for k,v in windows.items()]);choices,winners=frozen_choices(tables['temporal_alpha_validation'],tables['temporal_test_metrics']);primary=winners['RAPM']
        tables['holdout_common_sample_diagnostics']=diagnostics(f,X,T,y,choices,winners,windows,'2025-11-27','2026-12-02',repeats=20)
        tables['validation_learning_curve']=learning_curve(f,X,T,y,choices,'2025-01-01','2025-11-27')
        rows=[];models=[]
        for w,(years,half) in windows.items():
            p,m=refit_one(f,X,ids,y,'2026-12-02',w,years,half,choices[w,'RAPM'][1],repeats=10 if w==primary else 0)
            rows.append(p.assign(selected_by_validation=w==primary));models.append(dict(m,selected_by_validation=w==primary))
        cls.entry=dict(primary_window=primary,as_of_exclusive='2026-12-02',games=f.game_id.nunique().item() if hasattr(f.game_id.nunique(),'item') else f.game_id.nunique(),possessions=len(f),bootstrap_repeats=10,validation_start='2025-01-01',test_start='2025-11-27')
        cls.by,cls.groups=validate(cls.entry,records(pd.DataFrame(models)),records(pd.concat(rows,ignore_index=True)))
        cls.tables=tables

    def read(self,stage,name,cols):return records(self.tables[name][list(cols)])

    def test_single_engine(self):
        d=rr.single_diagnostics(self.m,self.p,self.a,self.n)
        self.assertAlmostEqual(d['nested_scores']['RAPM'],self.m['rapm_nested_cv_rmse_ppp']);self.assertEqual(len(d['nested']),20)

    def test_single_intervals(self):
        for change in (dict(bootstrap_valid_draws=21),dict(loo_valid_fits=-1),dict(rapm_net_bootstrap_p025=1000,rapm_net_bootstrap_p975=0),dict(rapm_net_loo_max_abs_shift=-1)):
            with self.assertRaises(QueryInputError):rr.validate_single_uncertainty(self.m,[dict(self.p[0],**change)])
        # A percentile interval need not contain the point estimate.
        r=dict(self.p[0],bootstrap_valid_draws=20,rapm_net_bootstrap_p025=1000.,rapm_net_bootstrap_p975=1001.)
        rr.validate_single_uncertainty(self.m,[r])

    def test_single_low_support(self):
        r=dict(self.p[0],bootstrap_valid_draws=0,loo_valid_fits=0)
        for role in rr.ROLES:
            for k in ('bootstrap_p025','bootstrap_p975','loo_max_abs_shift'):r[f'rapm_{role}_{k}']=None
        rr.validate_single_uncertainty(self.m,[r])
        r['rapm_off_bootstrap_p025']=0
        with self.assertRaises(QueryInputError):rr.validate_single_uncertainty(self.m,[r])

    def test_fold_integrity(self):
        for rows in (self.n[:-1], [*self.n,self.n[0]], [dict(self.n[0],rmse_ppp=999),*self.n[1:]], [dict(self.n[0],test_game_ids='[]'),*self.n[1:]]):
            with self.assertRaises(QueryInputError):rr.single_diagnostics(self.m,self.p,self.a,rows)
        with self.assertRaises(QueryInputError):rr.single_diagnostics(dict(self.m,rapm_nested_cv_rmse_ppp=999),self.p,self.a,self.n)

    def test_single_session(self):
        qs=rr.single_requests(1);m=self.m;p=self.p;a=self.a;n=self.n
        pages={k:page(qs[k],v) for k,v in [('summary',[m]),('players',p),('alpha',a),('nested',n)]}
        class Service:
            def _run(self,work):self.s=object();return work(self.s),0,0,0
            def _read(self,s,q):
                assert s is self.s
                return next(pages[k] for k,v in qs.items() if v.table==q.table)
        self.assertEqual(len(rr.load_single(Service(),1)[3]['nested']),20)
        pages['nested']=replace(pages['nested'],coverage=[dict(pages['nested'].coverage[0],receipt_sha256='different')])
        with self.assertRaises(QueryInputError):rr.load_single(Service(),1)

    def test_multi_engine(self):
        d=rr.multi_diagnostics(self.entry,self.by,self.groups,self.read)
        h={r['subset']:r for r in d['holdout']}
        self.assertEqual(h['ALL']['possessions'],48);self.assertIsNone(h['BOTH_FULLY_KNOWN']['rapm_rmse']);self.assertEqual(len(d['curve']),20)

    def test_multi_support(self):
        g=deepcopy(self.groups);w=self.entry['primary_window'];g[w][0]['bootstrap_net_coverage']=1.1
        with self.assertRaises(QueryInputError):rr.validate_multi_uncertainty(self.entry,self.by,g)
        g=deepcopy(self.groups);other=next(x for x in g if x!=w);g[other][0]['bootstrap_net_coverage']=0.
        with self.assertRaises(QueryInputError):rr.validate_multi_uncertainty(self.entry,self.by,g)

    def test_holdout_integrity(self):
        h=self.read('final','holdout_common_sample_diagnostics',rr.HOLDOUT)
        for change in (dict(coverage_pct=99),dict(rapm_minus_team_rmse=99),dict(delta_p025=1000,delta_p975=-1000)):
            with self.assertRaises(QueryInputError):rr.validate_holdout([dict(h[0],**change),*h[1:]])

    def test_frozen_selection_and_curve(self):
        def bad(stage,name,cols):
            r=self.read(stage,name,cols)
            if name=='validation_learning_curve':r[0]['alpha']=999
            return r
        with self.assertRaises(QueryInputError):rr.multi_diagnostics(self.entry,self.by,self.groups,bad)
        by=deepcopy(self.by);by[self.entry['primary_window']]['alpha']=999
        with self.assertRaises(QueryInputError):rr.multi_diagnostics(self.entry,by,self.groups,self.read)

    def test_registered_bundle_diagnostics(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from analytics.materialization import multi_rapm as registry
        from analytics.rapm_multi import COHORT
        from dashboard.services.multi_rapm import load,token
        from test_dashboard_multi_rapm import Service
        with TemporaryDirectory() as tmp:
            data=Path(tmp).resolve();root=data/'materialized/multi_rapm/run'
            for stage in ('sample','experiment','final'):(root/stage).mkdir(parents=True)
            (data/'materialized/catalog').mkdir()
            def manifest(stage,**kw):
                path=root/stage/'manifest.json';path.write_text(json.dumps(dict(schema_version='1.0',cohort=COHORT,**kw)),encoding='utf-8');return registry.sha(path)
            sm=manifest('sample',format='parquet',sample='SUPPORTED_FULL_TEN_EVENT_CHECKED',games=self.entry['games'],possessions=self.entry['possessions'],competitions=[{}, {}, {}])
            ex={k:v for k,v in self.tables.items() if k.startswith('temporal_')}
            for k,v in ex.items():v.to_csv(root/'experiment'/(k+'.csv'),index=False)
            em=manifest('experiment',selection='VALIDATION_ONLY',sample_manifest_sha256=sm,end_exclusive=self.entry['as_of_exclusive'],validation_start=self.entry['validation_start'],test_start=self.entry['test_start'],rows={k:len(v) for k,v in ex.items()})
            final={k:v for k,v in self.tables.items() if not k.startswith('temporal_')}
            final.update(final_player_ratings=pd.DataFrame([r for group in self.groups.values() for r in group]),final_model_summary=pd.DataFrame(self.by.values()))
            for k,v in final.items():v.to_csv(root/'final'/(k+'.csv'),index=False)
            manifest('final',selection='FROZEN_VALIDATION_ONLY',sample_manifest_sha256=sm,experiment_manifest_sha256=em,as_of_exclusive=self.entry['as_of_exclusive'],primary_window=self.entry['primary_window'],bootstrap_repeats=10,rows={k:len(v) for k,v in final.items()})
            registry.register(data,[root]);args=(Service(data),token(COHORT),'PRIMARY','rapm_net',0,0,-1,25,None)
            result=load(*args,reliability=True);self.assertEqual(result[6]['holdout'][0]['possessions'],48)
            path=root/'final/validation_learning_curve.csv';path.write_text(path.read_text()+'\n')
            with self.assertRaisesRegex(ValueError,'INDEX_MISMATCH'):load(*args,reliability=True)

    @skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash/AG Grid not installed')
    def test_ui(self):
        from dashboard.components.rapm_reliability import single_panel,multi_panel,single_columns,single_cells,multi_columns,multi_cells
        d=rr.single_diagnostics(self.m,self.p,self.a,self.n);self.assertIn('Nested game-held-out CV',str(single_panel(self.m,d,'test')))
        d=rr.multi_diagnostics(self.entry,self.by,self.groups,self.read);self.assertIn('Common-sample holdout',str(multi_panel(self.entry,'ALL',d)))
        self.assertEqual(len(single_columns()),len(single_cells(self.p[0])));self.assertEqual(len(multi_columns()),len(multi_cells(self.groups['ALL'][0])))
