import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
import json
import pandas as pd
import numpy as np
from analytics.player_similarity import FEATURES, COHORT, METRICS, compatible, compare, read_bundle, run


def bundle(c, players, **changes):
    meta=dict(zip(COHORT, ['Men','Senior','National Teams','Basketball','Official','Europe','CC']))
    meta.update(cohort_metadata_complete=True,name=f'Competition {c}',season='2025');meta.update(changes)
    policy=dict(min_games=3,min_minutes=60,min_coverage=.8,min_peers=10)
    defs={k:{'direction':v[0]} for k,v in METRICS.items()}
    manifest=dict(schema_version='1.0',analytics_type='scouting_comparison',competition_id=c,created_utc='2025-01-01',competition_metadata=meta,policy=policy,metric_definitions=defs)
    profiles=[];ranks=[]
    for pid,base,pos,rank,missing in players:
        profiles.append(dict(competition_id=c,player_id=pid,first_name='Test',last_name=str(pid),position_family=pos,position_exact='PG' if pos=='G' else 'SF' if pos=='F' else None,position_games=4 if pos else 0,games_played=4,minutes=80 if base=='ELIGIBLE' else np.nan,base_status=base))
        for k in sorted(set().union(*FEATURES.values())):
            ok=k not in missing and base=='ELIGIBLE';ranks.append(dict(competition_id=c,player_id=pid,scope='COMPETITION',metric=k,status='ELIGIBLE' if ok else 'MISSING_METRIC',percentile=rank if ok else np.nan,value=1 if ok else np.nan,peer_count=10))
    return manifest,pd.DataFrame(profiles),pd.DataFrame(ranks)


def p(pid,rank=50,pos='G',base='ELIGIBLE',missing=()):return pid,base,pos,rank,missing


def publish(root,c,b):
    m,a,r=b;m=m.copy();path=Path(root)/str(c);path.mkdir(parents=True,exist_ok=True);m['tables']={}
    for n,df in [('scouting_player_profiles',a),('scouting_player_percentiles',r)]:
        f=n+'.csv';df.to_csv(path/f,index=False);m['tables'][n]=dict(file=f,rows=len(df))
    (path/'manifest.json').write_text(json.dumps(m),encoding='utf-8')


class TestSimilarity(unittest.TestCase):
    def test_distance_order_and_details(self):
        a,b,q=compare({1:bundle(1,[p(1),p(2,55),p(3,80)])},1,1)
        self.assertEqual(list(a.player_id),[2,3]);self.assertEqual(list(a.distance_pp),[5,30]);self.assertEqual(len(b),12)
        self.assertEqual(a.iloc[0].similarity_score,95)
    def test_equal_score_ties_deterministic(self):
        a,_,_=compare({1:bundle(1,[p(1),p(3,60),p(2,40)])},1,1,top=1)
        self.assertEqual(list(a.player_id),[2])
    def test_missing_penalized_not_imputed(self):
        m=FEATURES['role'][0];a,b,_=compare({1:bundle(1,[p(1),p(2,missing=(m,)),p(3,55)])},1,1)
        self.assertEqual(list(a.player_id),[3,2]);self.assertAlmostEqual(a.iloc[1].distance_pp,50/np.sqrt(6))
        row=b[(b.player_id==2)&(b.metric==m)].iloc[0];self.assertFalse(row.shared);self.assertTrue(pd.isna(row.candidate_percentile))
    def test_coverage_gate(self):
        a,_,q=compare({1:bundle(1,[p(1),p(2,missing=FEATURES['role'][:2]),p(3,missing=FEATURES['role'][:1])])},1,1)
        self.assertEqual(list(a.player_id),[3]);self.assertEqual(q['counts']['LOW_SHARED_FEATURE_COVERAGE'],1)
        a,_,_=compare({1:bundle(1,[p(1),p(3,missing=FEATURES['role'][:1])])},1,1,min_coverage=1)
        self.assertTrue(a.empty)
    def test_position_and_base_gates(self):
        bs={1:bundle(1,[p(1),p(2,pos='F'),p(3,pos=None),p(4,base='LOW_GAMES'),p(5)])}
        a,_,_=compare(bs,1,1);self.assertEqual(list(a.player_id),[5])
        a,_,_=compare(bs,1,1,position='any');self.assertEqual(list(a.player_id),[2,3,5])
    def test_target_ineligible_and_missing(self):
        b={1:bundle(1,[p(1,base='LOW_MINUTES'),p(2)])}
        with self.assertRaisesRegex(ValueError,'TARGET_NOT_ELIGIBLE'):compare(b,1,1)
        with self.assertRaisesRegex(ValueError,'TARGET_PLAYER_NOT_FOUND'):compare(b,1,3)
    def test_cross_competition_and_identity(self):
        b={1:bundle(1,[p(1),p(2,70)]),2:bundle(2,[p(1),p(2,65),p(3,52)])}
        a,_,q=compare(b,1,1);self.assertEqual(list(zip(a.competition_id,a.player_id)),[(2,3),(2,2),(1,2)]);self.assertEqual(q['counts']['SAME_PLAYER'],2)
    def test_incompatible_cohorts(self):
        b= bundle(1,[p(1),p(2)])
        for k in COHORT:
            other=bundle(2,[p(3)],**{k:'Different'})
            self.assertFalse(compatible(b[0]['competition_metadata'],other[0]['competition_metadata']))
            with self.assertRaisesRegex(ValueError,'INCOMPATIBLE_COHORT'):compare({1:b,2:other},1,1)
        self.assertFalse(compatible(b[0]['competition_metadata'],{**b[0]['competition_metadata'],'cohort_metadata_complete':False}))
    def test_policy_mismatch(self):
        b=bundle(1,[p(1)]);other=bundle(2,[p(2)]);other[0]['policy']['min_games']=4
        with self.assertRaisesRegex(ValueError,'INCOMPATIBLE_SCOUTING_POLICY'):compare({1:b,2:other},1,1)
    def test_production_and_low_target_coverage(self):
        b={1:bundle(1,[p(1),p(2,60)])};a,r,_=compare(b,1,1,mode='production');self.assertEqual(len(r),7)
        b={1:bundle(1,[p(1,missing=FEATURES['production'][:2]),p(2)])}
        with self.assertRaisesRegex(ValueError,'TARGET_LOW_FEATURE_COVERAGE'):compare(b,1,1,mode='production')
    def test_read_and_duplicate_rejected(self):
        with TemporaryDirectory() as d:
            m,a,r=bundle(1,[p(1),p(2,base='LOW_GAMES')]);publish(d,1,(m,a,r));read_bundle(d,1)
            publish(d,1,(m,a,pd.concat([r,r.iloc[:1]],ignore_index=True)))
            with self.assertRaisesRegex(ValueError,'DUPLICATE_PLAYER_OR_PERCENTILE'):read_bundle(d,1)
    def test_cli_pipeline_compatible_filter(self):
        with TemporaryDirectory() as d:
            root=Path(d)/'analytics'/'scouting'/'csv'/'competitions'
            publish(root,1,bundle(1,[p(1),p(2,70)]));publish(root,2,bundle(2,[p(3,53)]));publish(root,3,bundle(3,[p(4)],gender='Women'))
            a,b,q=run(d,1,1,all_compatible=True);self.assertEqual(list(a.player_id),[3,2]);self.assertEqual(q['skipped_competitions'],{'3':'INCOMPATIBLE_COHORT'})
            self.assertEqual(len(list(Path(d).glob('analytics/player_similarity/csv/queries/*/manifest.json'))),1)

if __name__=='__main__':unittest.main()
