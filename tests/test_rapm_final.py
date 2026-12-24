import json
import unittest
import numpy as np
import pandas as pd
from analytics.rapm_multi import checked_facts,design_sparse,train_mask,temporal_experiments
from analytics.rapm_final import frozen_choices,known_count,game_bootstrap_deltas,diagnostics,refit_one,learning_curve
from test_rapm_multi import facts

class FinalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f=checked_facts(facts());cls.X,cls.ids=design_sparse(cls.f);cls.T,_=design_sparse(cls.f,team=True);cls.y=cls.f.points.to_numpy(float)
        cls.windows={'ALL':(None,None),'4Y_DECAY':(4,365.25)}
        cls.r=temporal_experiments(facts(),grid=(10.,100.),windows=[(k,*v) for k,v in cls.windows.items()])
    def test_selection_validation_only(self):
        t=self.r['temporal_alpha_validation'];m=self.r['temporal_test_metrics'].copy();a=frozen_choices(t,m);m['test_rmse_ppp']=100-m.test_rmse_ppp;self.assertEqual(a,frozen_choices(t,m))
    def test_inconsistent_selection(self):
        t=self.r['temporal_alpha_validation'];m=self.r['temporal_test_metrics'].copy();m['selected_by_validation']=False
        with self.assertRaisesRegex(ValueError,'SELECTION_MISMATCH'):frozen_choices(t,m)
    def test_unknown_roles(self):
        tr=train_mask(self.f,'2025-11-27',None);te=~tr
        self.assertTrue((known_count(self.X,tr,te)>=1).all());self.assertTrue((known_count(self.T,tr,te)==0).all())
    def test_paired_bootstrap(self):
        y=np.array([0.,2.,1.,3.]);p=y+1;q=y+2;d,lo,hi=game_bootstrap_deltas(y,p,q,np.array([1,1,2,2]),repeats=20);np.testing.assert_allclose([d,lo,hi],[-1,-1,-1])
    def test_common_subset(self):
        choices,winners=frozen_choices(self.r['temporal_alpha_validation'],self.r['temporal_test_metrics']);d=diagnostics(self.f,self.X,self.T,self.y,choices,winners,self.windows,'2025-11-27','2026-12-02',repeats=20).set_index('subset');self.assertEqual(d.loc['ALL','possessions'],48);self.assertEqual(d.loc['BOTH_FULLY_KNOWN','possessions'],0);self.assertTrue(np.isnan(d.loc['BOTH_FULLY_KNOWN','rapm_rmse']));self.assertEqual(d.loc['RAPM_1_2_UNKNOWN','possessions'],48)
    def test_learning_curve_no_test_leakage(self):
        c,_=frozen_choices(self.r['temporal_alpha_validation'],self.r['temporal_test_metrics']);a=learning_curve(self.f,self.X,self.T,self.y,c,'2025-01-01','2025-11-27');z=self.y.copy();z[self.f.game_date.ge('2025-11-27')]+=100;b=learning_curve(self.f,self.X,self.T,z,c,'2025-01-01','2025-11-27');pd.testing.assert_frame_equal(a,b);self.assertEqual(len(a),20);self.assertTrue(a.validation_possessions.eq(72).all());self.assertTrue(a[a.fraction==1].train_games.eq(8).all())
    def test_refit_current_and_components(self):
        r,m=refit_one(self.f,self.X,self.ids,self.y,'2026-12-02','ALL',None,None,100.);self.assertEqual(m['train_games'],13);self.assertEqual(m['train_possessions'],312);self.assertIn(99,r.player_id.tolist());self.assertEqual(r.off_possessions.sum(),312*5);self.assertEqual(r.def_possessions.sum(),312*5);self.assertEqual(m['components'],1);self.assertEqual(r.games.max(),13)
    def test_refit_bootstrap_reproducibility(self):
        a,_=refit_one(self.f,self.X,self.ids,self.y,'2026-12-02','ALL',None,None,100.,repeats=10,seed=1);b,_=refit_one(self.f,self.X,self.ids,self.y,'2026-12-02','ALL',None,None,100.,repeats=10,seed=1);pd.testing.assert_frame_equal(a,b);self.assertTrue(a.bootstrap_net_coverage.between(0,1).all());self.assertTrue((a.bootstrap_net_p025.dropna()<=a.bootstrap_net_p975.dropna()).all())
    def test_future_excluded(self):
        a,_=refit_one(self.f,self.X,self.ids,self.y,'2025-11-27','ALL',None,None,100.);z=self.y.copy();z[~train_mask(self.f,'2025-11-27',None)]+=100;b,_=refit_one(self.f,self.X,self.ids,z,'2025-11-27','ALL',None,None,100.);pd.testing.assert_frame_equal(a,b);self.assertNotIn(99,a.player_id.tolist())

if __name__=='__main__':unittest.main()
