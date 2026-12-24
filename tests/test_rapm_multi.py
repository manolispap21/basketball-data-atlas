import json
import unittest
import numpy as np
import pandas as pd
from analytics.rapm_multi import (design_sparse,fit_sparse,checked_facts,train_mask,time_weights,temporal_experiments,selected_inventory,COHORT)
from analytics.rapm import FACT


def facts():
    rng=np.random.default_rng(42);rows=[]
    dates=['2022-01-01','2023-02-01','2024-02-01','2024-03-01','2024-05-01','2024-06-01','2024-08-01','2024-10-01','2025-02-01','2025-05-01','2025-09-01','2025-11-27','2026-03-01']
    for i,day in enumerate(dates,1):
        for j in range(24):
            a=list(map(int,rng.choice(np.arange(1,8),5,replace=False)));b=list(map(int,rng.choice(np.arange(11,18),5,replace=False)))
            if i>=12:b[0]=99
            o,d=(a,b) if j%2==0 else (b,a)
            rows.append(dict(competition_id=208853 if i==11 else (1 if i<11 else 2),game_id=i,period_number=1,possession_id=j+1,offense_team_side='A' if j%2==0 else 'B',offense_organisation_id=10 if j%2==0 else 20,defense_organisation_id=20 if j%2==0 else 10,offense_players=json.dumps(o),defense_players=json.dumps(d),points=2*int(rng.random()<.45+.2*(1 in o)-.2*(11 in d)),duration_seconds=12,game_date=day))
    return pd.DataFrame(rows)


class MultiTests(unittest.TestCase):
    def test_inventory_selection(self):
        a=dict(COHORT,competition_id=1,inventory_status='OK',cohort_metadata_complete=True,candidate_games=2)
        b=dict(a,competition_id=2,gender='Women');c=dict(a,competition_id=3,candidate_games=0)
        self.assertEqual(selected_inventory(pd.DataFrame([a,b,c])).competition_id.tolist(),[1])
    def test_sparse_design(self):
        f=facts();X,ids=design_sparse(f);self.assertEqual(X.nnz,len(f)*11);self.assertEqual(X.shape,(len(f),1+2*len(ids)));np.testing.assert_equal(np.asarray(X.sum(axis=1)).ravel(),1.)
    def test_weighted_ridge_matches_dense(self):
        f=facts();X,_=design_sparse(f);y=f.points.to_numpy(float);w=np.linspace(.2,1,len(y));a=30.;A=X.toarray();pen=np.diag(np.r_[0.,np.full(A.shape[1]-1,a)])
        expected=np.linalg.solve(A.T@(w[:,None]*A)+pen,A.T@(w*y));np.testing.assert_allclose(fit_sparse(X,y,a,w),expected,atol=1e-7)
    def test_unseen_prior_zero(self):
        f=checked_facts(facts());X,ids=design_sparse(f);tr=train_mask(f,'2025-11-27',None);b=fit_sparse(X[tr],f.points.to_numpy(float)[tr],30.);i=np.where(ids==99)[0][0];self.assertEqual(b[i+1],0);self.assertEqual(b[i+1+len(ids)],0)
    def test_date_window_and_decay(self):
        f=checked_facts(facts());tr=train_mask(f,'2025-11-27',1);self.assertTrue(f.loc[tr,'game_date'].lt(pd.Timestamp('2025-11-27')).all());self.assertTrue(f.loc[tr,'game_date'].ge(pd.Timestamp('2024-11-27')).all());w=time_weights(f,tr,'2025-11-27',365.25);self.assertTrue((w<1).all());self.assertTrue(np.all(np.diff(w)>=0))
    def test_temporal_and_no_leakage(self):
        f=facts();kw=dict(grid=(10.,100.),windows=[('ALL',None,None),('4Y_DECAY',4,365.25)])
        r=temporal_experiments(f,**kw);g=f.copy();g.loc[g.game_date.ge('2025-11-27'),'points']+=10;s=temporal_experiments(g,**kw)
        pd.testing.assert_frame_equal(r['temporal_alpha_validation'],s['temporal_alpha_validation']);pd.testing.assert_frame_equal(r['temporal_player_ratings'],s['temporal_player_ratings']);m=r['temporal_test_metrics'];self.assertTrue(m.test_possessions.eq(48).all());self.assertTrue(m.test_games.eq(2).all());self.assertEqual(m.selected_by_validation.sum(),2);self.assertTrue(m[m.model.eq('RAPM')].test_known_possessions.eq(0).all());self.assertNotIn(99,r['temporal_player_ratings'].player_id.tolist());self.assertTrue(m.test_rmse_ppp.ne(s['temporal_test_metrics'].test_rmse_ppp).all())
    def test_duplicate_and_conflicting_date(self):
        f=facts();g=f.copy();g.loc[0,'game_date']='2024-01-01'
        with self.assertRaisesRegex(ValueError,'CONFLICT'):checked_facts(g)
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):checked_facts(pd.concat([f,f.iloc[:1]]))
    def test_invalid_lineup(self):
        f=facts();f.loc[0,'offense_players']='[1,1,2,3,4]'
        with self.assertRaisesRegex(ValueError,'INVALID_SPARSE_DESIGN'):design_sparse(f)
    def test_missing_periods(self):
        with self.assertRaisesRegex(ValueError,'EMPTY_VALIDATION_OR_TEST'):temporal_experiments(facts(),test_start='2030-01-01',end='2031-01-01')

if __name__=='__main__':unittest.main()
