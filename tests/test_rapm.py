import argparse
import json
import unittest
import numpy as np
import pandas as pd
from analytics.pipeline import add_arguments
from analytics.rapm import (stable_rows, design, sufficient, weights, spectral, ridge,
                            sse, folds, fit_models, effects, tune)

A=(1,2,3,4,5);B=(11,12,13,14,15)

def sample():
    p=pd.DataFrame([dict(possession_id=1,period_number=1,offense_team_side='A',points=2,field_goal_attempts=1,free_throw_attempts=0,turnovers=0,duration_seconds=8,confidence='SUPPORTED')])
    q=pd.DataFrame([dict(possession_id=1,empty_tail=False)])
    seg=pd.DataFrame([dict(possession_id=1,stint_id=i) for i in [1,2]])
    lookup={'A':{1:A,2:A},'B':{1:B,2:B}}
    ev=pd.DataFrame([dict(possession_id=1,period_number=1,point_allocation='POSSESSION',points_a=2,points_b=0,action_code='P2',stint_id=2)])
    return (1,1,{'A':{'organisation_id':10},'B':{'organisation_id':20}},p,q,seg,lookup,ev)

def model_facts():
    rng=np.random.default_rng(42);rows=[]
    for game in range(1,7):
        for i in range(60):
            a=tuple(int(x) for x in rng.choice(range(1,8),5,replace=False));b=tuple(int(x) for x in rng.choice(range(11,18),5,replace=False));o,d=(a,b) if i%2==0 else (b,a)
            # Player 1 improves offensive scoring; player 11 suppresses it.
            prob=.45+.3*(1 in o)-.3*(11 in d)
            rows.append(dict(game_id=game,possession_id=i+1,offense_players=json.dumps(o),defense_players=json.dumps(d),offense_organisation_id=10 if i%2==0 else 20,defense_organisation_id=20 if i%2==0 else 10,points=2*int(rng.random()<prob)))
    return pd.DataFrame(rows)

class RapmTests(unittest.TestCase):
    def test_stable_full_ten(self):
        r,q=stable_rows(*sample());self.assertEqual(len(r),1);self.assertEqual(r[0]['points'],2);self.assertEqual(json.loads(r[0]['offense_players']),list(A));self.assertEqual(q['supported'],1)
    def test_mixed_including_zero_time_segment(self):
        a=sample();a[6]['A'][2]=(1,2,3,4,6);r,q=stable_rows(*a);self.assertEqual(r,[]);self.assertEqual(q['excluded_mixed'],1)
    def test_unknown(self):
        a=sample();a[6]['B'][2]=();r,q=stable_rows(*a);self.assertEqual(q['excluded_unknown'],1)
    def test_review_and_tail(self):
        for field in ('confidence','tail'):
            a=sample()
            if field=='confidence':a[3].loc[0,'confidence']='REVIEW'
            else:a[4].loc[0,'empty_tail']=True
            r,q=stable_rows(*a);self.assertEqual(q['supported'],0);self.assertEqual(r,[])
    def test_event_stint_not_in_segment(self):
        a=sample();a[7].loc[0,'stint_id']=3;r,q=stable_rows(*a);self.assertEqual(q['excluded_event_stint'],1)
    def test_no_link(self):
        a=sample();a[3].loc[0,['points','field_goal_attempts']]=0;a[7]['possession_id']=np.nan;a[7].loc[0,['points_a','point_allocation','action_code']]=[0,'NONE','ADMIN'];r,q=stable_rows(*a);self.assertEqual(q['excluded_no_link'],1)
    def test_invalid_ledger(self):
        a=sample();a[7].loc[0,'points_a']=1
        with self.assertRaisesRegex(ValueError,'SCORE_MISMATCH'):stable_rows(*a)
    def test_design_and_exposures(self):
        f=model_facts();ids,b,c=design(f);s=sufficient(b,weights(b),len(ids));self.assertEqual(s[5],len(f));self.assertEqual(s[6].sum(),5*len(f));self.assertEqual(s[7].sum(),5*len(f));self.assertEqual(len(set(c)),1)
    def test_ridge_matches_direct_matrix(self):
        f=model_facts();ids,b,_=design(f);p=len(ids);s=sufficient(b,weights(b),p);X=np.zeros((len(f),2*p));idx={x:i for i,x in enumerate(ids)}
        for j,r in enumerate(f.itertuples()):
            X[j,[idx[x] for x in json.loads(r.offense_players)]]=1;X[j,[p+idx[x] for x in json.loads(r.defense_players)]]=-1
        z=X-X.mean(axis=0);y=f.points.to_numpy();a=30.;coef=np.linalg.solve(z.T@z+a*np.eye(2*p),z.T@(y-y.mean()));fit=ridge(s,a);np.testing.assert_allclose(fit[0],coef,atol=1e-10);self.assertAlmostEqual(sse(s,fit),float(((y-(X@fit[0]+fit[1]))**2).sum()));fits,rank=spectral(s,(0.,a));np.testing.assert_allclose(fit[0],fits[a][0],atol=1e-10);np.testing.assert_allclose(fits[0.][0],np.linalg.lstsq(z,y-y.mean(),rcond=1e-10)[0],atol=1e-8);self.assertLess(rank,2*p)
    def test_grouped_cv(self):
        groups=list(range(11));parts=folds(groups,5,12);self.assertEqual(sorted(x for _,te in parts for x in te),groups);self.assertTrue(all(not set(tr)&set(te) for tr,te in parts));self.assertEqual(parts,folds(groups,5,12))
    def test_synthetic_model_and_reproducibility(self):
        f=model_facts();r,c,v,m=fit_models(f,grid=(1.,30.,100.),reps=20);s,_,_,_=fit_models(f,grid=(1.,30.,100.),reps=20);pd.testing.assert_frame_equal(r,s);self.assertEqual(len(c),15);self.assertEqual(len(v),20);self.assertEqual(set(v.model),{'BASELINE','APM','RAPM','TEAM_RIDGE'});self.assertTrue(v.groupby('model').test_possessions.sum().eq(len(f)).all());self.assertEqual(int(m.possessions.iloc[0]),len(f));r=r.set_index('player_id');self.assertGreater(r.loc[1,'rapm_off'],0);self.assertGreater(r.loc[11,'rapm_def'],0);np.testing.assert_allclose(r.rapm_net,r.rapm_off+r.rapm_def);self.assertTrue(r.bootstrap_valid_draws.eq(20).all());self.assertTrue(r.loo_valid_fits.eq(6).all())
    def test_small_sample_and_duplicate(self):
        f=model_facts()
        with self.assertRaisesRegex(ValueError,'FIVE'):fit_models(f[f.game_id<=4],reps=20)
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):fit_models(pd.concat([f,f.iloc[:1]]),reps=20)
    def test_disconnected_components(self):
        f=model_facts();g=f.copy();g.game_id+=6
        for k in ('offense_players','defense_players'):g[k]=g[k].map(lambda x:json.dumps([y+100 for y in json.loads(x)]))
        ids,b,c=design(pd.concat([f,g],ignore_index=True));self.assertEqual(len(set(c)),2)
    def test_cli(self):
        p=argparse.ArgumentParser();add_arguments(p);self.assertTrue(p.parse_args(['1','--rapm']).rapm)

if __name__=='__main__':unittest.main()
