"""Explicit 4.7D compatibility transition and selective RAPM tests."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import pandas as pd
from pandas.testing import assert_frame_equal
from analytics.schedule_strength import schedule_pairs, schedule_team_id
from analytics import rapm
from analytics.materialization import compatibility, fingerprints, planner, batch
from analytics.materialization.adapters import compute
from analytics.materialization.registry import plan, REGISTRY
from analytics.materialization.executor import run


class TransitionTests(TestCase):
    def test_exact_team_ids(self):
        for value in ('811.0','8541.000','72868', 2710, 875.0,'9007199254740993.0'):
            self.assertEqual(schedule_team_id(value),int(float(value)) if value!='9007199254740993.0' else 9007199254740993)
        for value in ('1.25','NaN','inf','0','-1','',None,True,'9223372036854775808'):
            with self.assertRaises(ValueError): schedule_team_id(value)

    def test_schedule_pairs_parity(self):
        data=pd.DataFrame({'game_id':[1,2], 'status_code':['VALID','INIT'],
              'team_a_organisation_id':['811',''], 'team_b_organisation_id':['8541','']})
        old=schedule_pairs(data)
        data.loc[0,['team_a_organisation_id','team_b_organisation_id']]=['811.0','8541.0']
        assert_frame_equal(old,schedule_pairs(data))
        data.loc[0,'team_b_organisation_id']='8541.1'
        with self.assertRaisesRegex(ValueError,'INVALID_SCHEDULE_TEAM_ID'):schedule_pairs(data)

    def test_release_identity_and_exact_scope(self):
        m=json.loads(Path(compatibility.__file__).with_name('compatibility_47d.json').read_text())
        versions={'pandas':'3.1.2','numpy':'2.4.6','pyarrow':'26.0.1','scipy':'1.17.1','scikit-learn':'1.9.1'}
        # Files shipped as LF. Git checkout line-ending changes must fail closed.
        with patch.object(fingerprints,'version',side_effect=versions.__getitem__),patch.object(fingerprints,'sys',SimpleNamespace(version_info=(3,11,9))):
            current=fingerprints.engine_identity(fingerprints.FileDigests())
        self.assertEqual(current,m['current_engine'])
        self.assertEqual(set(compatibility.UNCHANGED),{j.key for j in plan(None)}-{'schedule_strength'})
        for j in plan(None)+plan(('rapm',)):
            self.assertEqual(compatibility.compatible_engine(current,j.key),compatibility.BASELINE if j.key in compatibility.UNCHANGED else current)
            self.assertEqual(compatibility.compatible_engine('new-unknown',j.key),'new-unknown')

    def test_planner_reuses_unchanged_fingerprints(self):
        current=json.loads(Path(compatibility.__file__).with_name('compatibility_47d.json').read_text())['current_engine']
        with TemporaryDirectory() as tmp:
            d=Path(tmp)
            for name,text in {'metadata/1/schedule.csv':'game_id,status_code\n1,VALID\n','processed/1/1/box_teams.csv':'x\n1\n','processed/1/1/box_players.csv':'x\n1\n','processed/1/1/period_scores.csv':'x\n1\n'}.items():
                f=d/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(text)
            with patch.object(planner,'engine_identity',return_value=compatibility.BASELINE):
                before=planner.build_plan(d,[1],['schedule_strength'])
            with patch.object(planner,'engine_identity',return_value=current):
                after=planner.build_plan(d,[1],['schedule_strength'])
            for a,b in zip(before,after):
                self.assertEqual(a.fingerprint==b.fingerprint,a.job!='schedule_strength')

    def test_rapm_insufficient_preserves_quality_and_legacy_behavior(self):
        facts=pd.DataFrame(columns=rapm.FACT)
        q=pd.DataFrame({'competition_id':[1],'game_id':[1],'eligible':[False],'reason':['NO_MODEL_SAMPLE']})
        with patch.object(rapm,'collect',return_value=(facts,q,{},{})),patch.object(rapm,'fit_models',side_effect=ValueError('legacy fit gate')) as fit:
            r=compute(Path('.'),1,'rapm',{},allow_selective=True)
            self.assertEqual(r.status,'UNAVAILABLE');self.assertEqual(r.reason,'RAPM_REQUIRES_AT_LEAST_FIVE_ELIGIBLE_GAMES')
            self.assertEqual(set(r.frames),set(REGISTRY['rapm'].outputs));assert_frame_equal(r.frames['rapm_quality'],q);fit.assert_not_called()
            with self.assertRaisesRegex(ValueError,'legacy fit gate'):rapm.build_rapm_tables(Path('.'),1)

    def test_selective_explicit_only(self):
        with self.assertRaises(ValueError):compute(Path('.'),1,'rapm',{})
        with self.assertRaises(ValueError):run(Path('.'),[1],['rapm'])
        with self.assertRaises(ValueError):run(Path('.'),[1],None,allow_selective=True)
        self.assertNotIn('rapm',{j.key for j in plan(None)})

    def test_selective_executor_publishes_and_resumes(self):
        from analytics.materialization import checkpoints
        from analytics.materialization.state import State
        from contextlib import ExitStack, redirect_stdout
        from io import StringIO
        import importlib.util
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            d=Path(tmp)
            for name,text in {'metadata/1/schedule.csv':'game_id,status_code\n1,VALID\n','processed/1/1/box_teams.csv':'x\n1\n'}.items():
                f=d/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(text)
            root=d/'analytics/reconstruction/partial/parquet/competitions/1';root.mkdir(parents=True)
            tables={}
            for name in REGISTRY['rapm'].snapshot:
                f=root/(name+'.parquet');f.write_bytes(b'fixture');tables[name]={'file':f.name,'rows':1,'sha256':fingerprints.FileDigests().file(f)}
            (root/'manifest.json').write_text(json.dumps({'competition_id':1,'schema_version':'1.0','game_ids':[1],'tables':tables}))
            if importlib.util.find_spec('pyarrow') is None:
                stack.enter_context(patch.object(checkpoints,'_write_table',lambda df,p:df.to_pickle(p)))
                stack.enter_context(patch.object(checkpoints,'_read_table',pd.read_pickle))
            facts=pd.DataFrame(columns=rapm.FACT);q=pd.DataFrame({'competition_id':[1],'game_id':[1],'eligible':[False]})
            collect=stack.enter_context(patch.object(rapm,'collect',return_value=(facts,q,{},{})))
            stack.enter_context(redirect_stdout(StringIO()))
            self.assertEqual(run(d,[1],['rapm'],allow_selective=True),{(1,'rapm'):'UNAVAILABLE'})
            self.assertEqual(run(d,[1],['rapm'],allow_selective=True),{(1,'rapm'):'UNAVAILABLE'})
            self.assertEqual(collect.call_count,1)
            with State(planner.state_path(d),readonly=True) as db:r=db.get(1,'rapm')
            self.assertTrue(r.receipt_path);self.assertEqual(r.status,'UNAVAILABLE')

    def test_selective_complete_matches_legacy(self):
        # Real fit on small deterministic synthetic data; only sample collection mocked.
        import numpy as np
        rng=np.random.default_rng(42);rows=[]
        for game in range(1,7):
            for i in range(30):
                a=tuple(int(x) for x in rng.choice(range(1,8),5,replace=False));b=tuple(int(x) for x in rng.choice(range(11,18),5,replace=False));o,d=(a,b) if i%2==0 else (b,a)
                rows.append(dict(competition_id=1,game_id=game,possession_id=i+1,offense_players=json.dumps(o),defense_players=json.dumps(d),offense_organisation_id=10 if i%2==0 else 20,defense_organisation_id=20 if i%2==0 else 10,points=2*int(rng.random()<.5)))
        facts=pd.DataFrame(rows);q=pd.DataFrame({'competition_id':[1]*6,'game_id':list(range(1,7)),'eligible':[True]*6})
        ids=list(range(1,8))+list(range(11,18));names={i:('Test',str(i)) for i in ids};members={i:{'A' if i<10 else 'B'} for i in ids}
        with patch.object(rapm,'collect',return_value=(facts,q,names,members)):
            a=rapm.build_rapm_tables(Path('.'),1)
            b=compute(Path('.'),1,'rapm',{},allow_selective=True)
        self.assertEqual(b.status,'COMPLETE')
        for name in a:assert_frame_equal(a[name],b.frames[name])

    def test_parallel_scope_guard(self):
        import sys
        if sys.platform!='linux':self.skipTest('Linux fork runner')
        with TemporaryDirectory() as tmp:
            d=Path(tmp)
            for i,(keys,flag,all_scope) in enumerate([(['rapm'],False,False),(['rapm'],True,True),(['rapm_final'],True,False)]):
                with self.assertRaises(ValueError):
                    batch.run(d,d/'missing.json',d/str(i),competitions=None if all_scope else [1],all_eligible=all_scope,keys=keys,allow_selective=flag)
