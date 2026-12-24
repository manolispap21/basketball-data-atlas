import unittest,json
from dataclasses import replace
from importlib.util import find_spec
from types import SimpleNamespace
from dashboard.services import impact_profiles as ip
from dashboard.services.entity_catalog import Entry
from dashboard.services.queries import QueryInputError
from test_dashboard_single_rapm import page,fixture
from dashboard.services.player_impact import PRODUCTION

PATHS=['/players/1/6/1','/players/1/6/2']


def onoff(i):
    r=dict(zip(('competition_id','organisation_id','player_id'),i))
    for state,counts in [('on',(40,50,40,40)),('off',(20,20,20,22))]:
        p=state+'_supported_full_';op,pts,dp,dpts=counts
        r.update({p+'off_possessions':op,p+'off_points':pts,p+'def_possessions':dp,p+'def_points':dpts,p+'ortg':100*pts/op,p+'drtg':100*dpts/dp,p+'net_rating':100*pts/op-100*dpts/dp})
    r['supported_full_net_rating_diff']=35
    return r


def production(i):
    r=dict(zip(('competition_id','organisation_id','player_id'),i))
    for k in PRODUCTION:r.update({k:0,k+'_numerator':0,k+'_denominator':40,k+'_games':5,k+'_positive_exposure_games':5})
    return r


class Service:
    def __init__(self):self.calls=[];self.runs=0;self.mutate=lambda p,q:p
    def _run(self,work):
        self.runs+=1;self.session=object();return work(self.session),0,0,0
    def _read(self,s,q):
        assert s is self.session
        self.calls.append(q);c=q.competitions[0]
        if q.job=='rapm':
            _,pages=fixture();p=pages['summary' if q.table=='rapm_model_summary' else 'players']
            rows=[dict(r,competition_id=c) for r in p.rows]
            for r in rows:
                if 'player_id' not in r:r['bootstrap_reps']=20
                else:
                    r.update(bootstrap_valid_draws=20,loo_valid_fits=5)
                    for role in ('off','def','net'):
                        r.update({f'rapm_{role}_bootstrap_p025':-2.,f'rapm_{role}_bootstrap_p975':2.,f'rapm_{role}_loo_max_abs_shift':1.})
        else:
            fs=dict((k,v) for k,_,v in q.filters);i=(c,fs['organisation_id'],fs['player_id']);rows=[onoff(i) if q.job=='onoff' else production(i)]
        return self.mutate(page(q,rows,receipt=q.job+str(c)),q)


def catalog():
    return SimpleNamespace(detail=lambda kind,i:(None,Entry(kind,i,'Player '+str(i[2]),'Edition '+str(i[0]),(('team_name','Team '+str(i[1])),),'')))


class ImpactProfileTests(unittest.TestCase):
    def test_scopes_and_bounds(self):
        for p in ([],PATHS[:1],PATHS*3,[PATHS[0]]*2,['/teams/1/2',PATHS[0]]):
            with self.assertRaises(QueryInputError):ip.selection(p)
        self.assertEqual(ip.selection(PATHS[:1],profile=True),((1,6,1),))
        for q in (*ip.model_queries(1).values(),*ip.team_queries((1,6,1)).values()):self.assertLessEqual(len(q.columns),64)
        self.assertNotIn('organisation_id',ip.model_queries(1)['players'].columns)
        for q in ip.team_queries((1,6,1)).values():self.assertIn(('organisation_id','=',6),q.filters)

    def test_one_session_model_reuse_and_zero(self):
        s=Service();r=ip.load(s,catalog(),PATHS)
        self.assertEqual(s.runs,1);self.assertEqual(len(s.calls),6)
        self.assertEqual(r[0]['rapm']['rapm_net'],0);self.assertEqual(r[0]['production']['supported_full_points_per100'],0)
        self.assertEqual(r[0]['onoff']['supported_full_net_rating_diff'],35)
        self.assertTrue(ip.common_model(r));self.assertFalse(ip.model_duplicates(r))

    def test_multi_team_model_identity(self):
        r=ip.load(Service(),catalog(),[PATHS[0],'/players/1/8/1'])
        self.assertEqual(r[0]['rapm'],r[1]['rapm']);self.assertNotEqual(r[0]['onoff']['organisation_id'],r[1]['onoff']['organisation_id']);self.assertTrue(ip.model_duplicates(r))

    def test_cross_edition_comparability(self):
        r=ip.load(Service(),catalog(),[PATHS[0],'/players/2/6/2']);self.assertFalse(ip.common_model(r))
        r[1]['ids']=r[0]['ids'];r[1]['sources']['rapm']['receipt']=r[0]['sources']['rapm']['receipt'];r[1]['rapm']['component_id']=2
        self.assertFalse(ip.common_model(r))

    def test_absence_does_not_remove_other_families(self):
        s=Service();s.mutate=lambda p,q:replace(p,rows=[],coverage=[dict(p.coverage[0],availability='NOT_MATERIALIZED',receipt_sha256=None)]) if q.job=='rapm' else replace(p,rows=[]) if q.job=='onoff' else p
        r=ip.load(s,catalog(),PATHS[:1],profile=True)[0]
        self.assertEqual(r['sources']['rapm']['state'],'UNAVAILABLE');self.assertEqual(r['sources']['onoff']['state'],'NO_PLAYER_ROW');self.assertEqual(r['sources']['production']['state'],'AVAILABLE')
        self.assertEqual(r['rapm'],{});self.assertEqual(r['onoff'],{})

    def test_corrupt_rows_fail_closed(self):
        for change in (lambda p:replace(p,rows=p.rows*2),lambda p:replace(p,rows=[dict(p.rows[0],player_id=99)]),lambda p:replace(p,has_more=True),lambda p:replace(p,coverage=[dict(p.coverage[0],receipt_sha256=None)]),lambda p:replace(p,rows=[dict(p.rows[0],supported_full_net_rating_diff=99)])):
            s=Service();s.mutate=lambda p,q:change(p) if q.job=='onoff' else p
            with self.assertRaises(QueryInputError):ip.load(s,catalog(),PATHS)

    def test_receipt_consistency(self):
        s=Service();s.mutate=lambda p,q:replace(p,coverage=[dict(p.coverage[0],receipt_sha256='different')]) if q.job=='onoff' and ('player_id','=',2) in q.filters else p
        with self.assertRaises(QueryInputError):ip.load(s,catalog(),PATHS)

    def test_engine_rate_components_and_onoff(self):
        from analytics.oncourt_rates import write_components
        from analytics.onoff_stats import add_onoff_rates,ADDITIVE
        import pandas as pd
        r={};k='supported_full_points_per100';write_components(r,{k:(10,20)});r[k+'_games']=3
        self.assertEqual(ip.valid_rate(r,k),50)
        write_components(r,{k:(0,0)});r[k]=None;self.assertIsNone(ip.valid_rate(r,k))
        r[k]=0
        with self.assertRaises(QueryInputError):ip.valid_rate(r,k)
        raw={k:0 for k in ADDITIVE};raw.update({k:v for k,v in onoff((1,6,1)).items() if k in raw});raw['on_seconds']=60;raw['off_seconds']=60
        row=json.loads(add_onoff_rates(pd.DataFrame([raw])).to_json(orient='records',double_precision=15))[0]
        ip.validate_onoff(row);self.assertAlmostEqual(row['supported_full_net_rating_diff'],35)

    def test_published_engine_model(self):
        from analytics.rapm import fit_models
        from test_rapm import model_facts
        ratings,_,_,summary=fit_models(model_facts(),grid=(1.,30.,100.),reps=20)
        models=json.loads(summary.assign(competition_id=1).to_json(orient='records',double_precision=15))
        rows=json.loads(ratings.assign(competition_id=1,alpha=models[0]['alpha']).to_json(orient='records',double_precision=15))
        s=Service()
        s.mutate=lambda p,q:replace(p,rows=models if q.table=='rapm_model_summary' else rows) if q.job=='rapm' else p
        pid=rows[0]['player_id'];r=ip.load(s,catalog(),[f'/players/1/6/{pid}'],profile=True)[0]
        self.assertEqual(r['rapm'],rows[0]);self.assertEqual(r['model']['possessions'],360)

    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash dependencies required')
    def test_ui(self):
        from dashboard.components.impact_profiles import render,panel
        from dashboard.components.comparisons import panel as compare
        from dashboard.app import create_app
        r=ip.load(Service(),catalog(),PATHS)
        self.assertIn('ON−OFF NetRtg',str(render(r,'test')))
        self.assertIn('Combined player impact profile',str(panel(SimpleNamespace(ids=(1,6,1)))))
        self.assertIn('combined-impact-compare-load',str(compare()))
        self.assertTrue(any('combined-impact-results' in k for k in create_app().callback_map))
