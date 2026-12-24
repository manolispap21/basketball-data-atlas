import inspect
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from analytics.materialization.registry import JOBS, REGISTRY, plan, validate


class RegistryTests(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(len(REGISTRY), 23)
        self.assertEqual(len(plan()), 16)
        self.assertEqual({j.key for j in JOBS if j.strategy == 'on_demand'},
                         {'player_similarity', 'scouting_profile'})

    def test_entrypoints(self):
        for job in JOBS:
            with self.subTest(job=job.key):
                func = job.resolve()
                self.assertTrue(callable(func))
                sig = inspect.signature(func)
                self.assertTrue(set(dict(job.kwargs)) <= set(sig.parameters))
                if job.scope == 'competition':
                    sig.bind(Path('unused'), 1, **dict(job.kwargs))

    def test_loader_contracts(self):
        from analytics.loaders import TABLES as pos
        from analytics.lineup_stats import TABLES as line
        from analytics.opponent_stats import EVENT_TABLES
        for key in ('teams', 'players', 'possession_profiles'):
            self.assertEqual(REGISTRY[key].snapshot, pos)
        for key in ('lineups','onoff'):
            self.assertEqual(REGISTRY[key].snapshot, line)
        for key in ('opponents','rotation','shots','oncourt','playmaking','game_flow','rapm'):
            self.assertEqual(set(REGISTRY[key].snapshot), set(line+EVENT_TABLES))
        for key in ('teams_box','players_box','opponents_box','scouting','schedule_strength'):
            self.assertFalse(REGISTRY[key].snapshot)

    def test_profile_sections(self):
        from analytics.scouting_profile import SOURCES
        for engine, tables in SOURCES.items():
            self.assertIn(engine, REGISTRY['scouting_profile'].optional_dependencies)
            self.assertTrue({name for name, _ in tables} <= set(REGISTRY[engine].outputs))
        self.assertIn('strength_player_adjustments', REGISTRY['schedule_strength'].outputs)

    def test_plan(self):
        self.assertEqual([j.key for j in plan(['players','teams','players'])], ['teams','players'])
        self.assertEqual([j.key for j in plan(['scouting_profile'])], ['teams_box','players_box','scouting','scouting_profile'])
        self.assertEqual([j.key for j in plan(['rapm_final'])], ['rapm_inventory','rapm_multi_extract','rapm_multi_fit','rapm_final'])
        self.assertEqual(plan([]), ())
        with self.assertRaisesRegex(ValueError, 'Unknown job'): plan(['unknown'])

    def test_invalid_registry(self):
        base = REGISTRY['teams_box']
        for jobs in ((base,base), (replace(base, dependencies=('missing',)),),
                     (replace(base, dependencies=(base.key,)),),
                     (replace(base, primary_any=('missing',)),)):
            with self.subTest(jobs=jobs), self.assertRaises(ValueError):
                validate(jobs)
        with self.assertRaises(TypeError): REGISTRY['new'] = base

    def test_cli_json_without_dataset(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            before = list(Path(tmp).iterdir())
            import os
            env = dict(os.environ, PYTHONPATH=str(root))
            proc = subprocess.run([sys.executable,'-m','analytics.materialization.registry','--plan','scouting','--json'],
                                  cwd=tmp, env=env, capture_output=True, text=True, check=True)
            self.assertEqual([j['key'] for j in json.loads(proc.stdout)['jobs']], ['teams_box','players_box','scouting'])
            self.assertEqual(list(Path(tmp).iterdir()),before)

    def test_box_output_contract(self):
        import pandas as pd
        from analytics.player_metrics import COUNTS
        from test_analytics_quality import fixture
        s,b,p,_ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp); meta=data/'metadata'/'1'; meta.mkdir(parents=True)
            game=data/'processed'/'1'/'1'; game.mkdir(parents=True)
            pd.DataFrame([dict(s,game_id=1,status_code='CLOS',team_a_code='AAA',team_b_code='BBB')]).to_csv(meta/'schedule.csv',index=False)
            b.assign(game_id=1,competition_id=1).to_csv(game/'box_teams.csv',index=False)
            p.assign(game_id=1,competition_id=1).to_csv(game/'period_scores.csv',index=False)
            rows=[]
            for i,rec in enumerate(b.to_dict('records')):
                row=dict.fromkeys(COUNTS,0)
                row.update({k:rec[k] for k in COUNTS if k in rec})
                row.update(player_id=i+1,organisation_id=rec['organisation_id'],team_side=rec['team_side'],first_name='Test',last_name=str(i),seconds_played=2400,has_played=True,is_starter=True,efficiency=0,plus_minus=0)
                rows.append(row)
            pd.DataFrame(rows).assign(game_id=1,competition_id=1).to_csv(game/'box_players.csv',index=False)
            for key in ('teams_box','players_box','opponents_box'):
                job=REGISTRY[key]
                frames=job.resolve()(data,1,**dict(job.kwargs))
                self.assertEqual(set(frames),set(job.outputs),key)
                self.assertTrue(any(not frames[name].empty for name in job.primary_any),key)
            self.assertFalse((data/'analytics').exists())


if __name__ == '__main__': unittest.main()
