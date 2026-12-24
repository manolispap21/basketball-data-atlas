import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import redirect_stdout, ExitStack
from io import StringIO
from dataclasses import replace
import pandas as pd
from pandas.testing import assert_frame_equal
from analytics.materialization.adapters import compute, validate_frames
from analytics.materialization.registry import REGISTRY, plan
from analytics.materialization.probe import probe
from analytics.player_metrics import COUNTS
from test_analytics_quality import fixture


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.data = Path(tmp.name)
        s,b,p,_ = fixture(); meta=self.data/'metadata'/'1'; meta.mkdir(parents=True)
        game=self.data/'processed'/'1'/'1'; game.mkdir(parents=True)
        pd.DataFrame([dict(s,game_id=1,status_code='CLOS',team_a_code='AAA',team_b_code='BBB',competition_competition_id=1,competition_discipline='Basketball')]).to_csv(meta/'schedule.csv',index=False)
        b.assign(game_id=1,competition_id=1).to_csv(game/'box_teams.csv',index=False)
        p.assign(game_id=1,competition_id=1).to_csv(game/'period_scores.csv',index=False)
        rows=[]
        for i,rec in enumerate(b.to_dict('records')):
            row=dict.fromkeys(COUNTS,0);row.update({k:rec[k] for k in COUNTS if k in rec})
            row.update(player_id=i+1,organisation_id=rec['organisation_id'],team_side=rec['team_side'],first_name='Test',last_name=str(i),seconds_played=2400,has_played=True,is_starter=True,efficiency=0,plus_minus=0)
            rows.append(row)
        pd.DataFrame(rows).assign(game_id=1,competition_id=1).to_csv(game/'box_players.csv',index=False)

    def run_jobs(self, keys):
        out={}
        for j in plan(keys):
            out[j.key]=compute(self.data,1,j.key,{d:out[d] for d in j.dependencies})
        return out

    def equal(self, a, b):
        self.assertEqual(set(a),set(b))
        for k in a: assert_frame_equal(a[k],b[k])

    def test_real_box_chain_and_reuse(self):
        from analytics.team_stats import build_team_tables
        from analytics.player_stats import build_player_tables
        from analytics.opponent_stats import build_opponent_tables
        expected=[build_team_tables(self.data,1,box_only=True),build_player_tables(self.data,1,box_only=True),build_opponent_tables(self.data,1,box_only=True)]
        with patch('analytics.player_stats.build_team_tables',side_effect=AssertionError('recomputed')),patch('analytics.opponent_stats.build_player_tables',side_effect=AssertionError('recomputed')):
            out=self.run_jobs(['opponents_box'])
        for key,frames in zip(out,expected):
            self.assertEqual(out[key].status,'COMPLETE');self.equal(out[key].frames,frames)
        self.assertFalse((self.data/'analytics').exists())

    def test_scouting_strength_parity_and_reuse(self):
        from analytics.scouting import build_scouting_tables
        from analytics.schedule_strength import build_strength_tables
        expected_s,_=build_scouting_tables(self.data,1);expected_t,_,_=build_strength_tables(self.data,1)
        with patch('analytics.scouting.build_player_tables',side_effect=AssertionError('recomputed')),patch('analytics.schedule_strength.build_team_tables',side_effect=AssertionError('recomputed')),patch('analytics.schedule_strength.build_player_tables',side_effect=AssertionError('recomputed')),patch('analytics.schedule_strength.build_comparison_tables',side_effect=AssertionError('recomputed')):
            out=self.run_jobs(['schedule_strength'])
        self.equal(out['scouting'].frames,expected_s);self.equal(out['schedule_strength'].frames,expected_t)
        self.assertFalse((self.data/'analytics').exists())

    def test_legacy_csv_exports_unchanged(self):
        import json
        from analytics.scouting import run as scouting_run
        from analytics.schedule_strength import run as strength_run
        out=self.run_jobs(['schedule_strength'])
        with redirect_stdout(StringIO()):
            a=scouting_run(self.data,1);b=strength_run(self.data,1)
        self.equal(a,out['scouting'].frames);self.equal(b,out['schedule_strength'].frames)
        for k in ('scouting','schedule_strength'):
            path=self.data/'analytics'/k/'csv/competitions/1'
            meta=json.loads((path/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(meta['policy'],out[k].metadata['policy'])
            self.assertEqual(set(meta['tables']),set(out[k].frames))
            for name in meta['tables']:
                self.assertEqual(meta['tables'][name]['rows'],len(out[k].frames[name]))

    def test_empty_primary_preserves_quality(self):
        (self.data/'processed/1/1/box_players.csv').unlink()
        out=self.run_jobs(['players_box']);r=out['players_box']
        self.assertEqual(r.status,'UNAVAILABLE');self.assertEqual(len(r.frames['player_analytics_quality']),2)
        self.assertRaisesRegex(ValueError,'DEPENDENCY_NOT_READY',compute,self.data,1,'scouting',{'players_box':r})

    def test_quality_only_players_do_not_block_full_opponent_events(self):
        from analytics.materialization.adapters import accepts_dependency
        (self.data/'processed/1/1/box_players.csv').unlink()
        r=self.run_jobs(['players_box'])['players_box']
        self.assertEqual(r.status,'UNAVAILABLE')
        self.assertTrue(accepts_dependency('opponents','players_box',r.status))
        self.assertFalse(accepts_dependency('scouting','players_box',r.status))
        out=compute(self.data,1,'opponents',{'players_box':r})
        self.assertEqual(out.status,'UNAVAILABLE')
        self.assertEqual(len(out.frames['opponent_analytics_quality']),2)

    def test_wrong_dependency(self):
        t=self.run_jobs(['teams_box'])['teams_box']
        with self.assertRaisesRegex(ValueError,'DEPENDENCY_NOT_READY'):
            compute(self.data,2,'players_box',{'teams_box':t})
        with self.assertRaisesRegex(ValueError,'DEPENDENCY_SET_MISMATCH'):
            compute(self.data,1,'players_box',{})

    def test_output_contract(self):
        t=self.run_jobs(['teams_box'])['teams_box'];j=REGISTRY['teams_box']
        with self.assertRaisesRegex(ValueError,'OUTPUT_CONTRACT_MISMATCH'):validate_frames(j,1,{})
        bad=dict(t.frames);bad['team_game_stats']=bad['team_game_stats'].assign(competition_id=2)
        with self.assertRaisesRegex(ValueError,'OUTPUT_COMPETITION_MISMATCH'):validate_frames(j,1,bad)

    def test_probe_no_writes(self):
        with redirect_stdout(StringIO()):s=probe(self.data,1,['opponents_box','lineups'])
        self.assertEqual(s,{'teams_box':'COMPLETE','players_box':'COMPLETE','opponents_box':'COMPLETE','lineups':'UNAVAILABLE'})
        self.assertFalse((self.data/'analytics').exists());self.assertFalse((self.data/'materialized').exists())

    def test_probe_failure_blocks_dependents(self):
        with patch('analytics.materialization.probe.compute',side_effect=RuntimeError('unexpected')),redirect_stdout(StringIO()):s=probe(self.data,1,['scouting'])
        self.assertEqual(s,{'teams_box':'FAILED','players_box':'BLOCKED','scouting':'BLOCKED'})

    def test_all_batch_contracts_without_eligible_events(self):
        # Stub snapshot IO, not the engines: historical data may have only box scores.
        from analytics.loaders import TABLES as pos
        from analytics.lineup_stats import TABLES as line
        from analytics.opponent_stats import EVENT_TABLES
        root=self.data/'analytics/reconstruction/partial/parquet/competitions/1'
        root.mkdir(parents=True);(root/'manifest.json').write_text('{}')
        with ExitStack() as stack:
            for module in ('team_stats','possession_profiles'):
                stack.enter_context(patch(f'analytics.{module}.load_snapshot',return_value={k:{} for k in pos}))
            for module in ('lineup_stats','onoff_stats','opponent_stats','rotation_stats','shot_stats','oncourt_rates','playmaking_stats','game_flow'):
                stack.enter_context(patch(f'analytics.{module}.load_lineup_snapshot',return_value={k:{} for k in line}))
                if module not in ('lineup_stats','onoff_stats'):
                    stack.enter_context(patch(f'analytics.{module}.load_events',return_value={k:{} for k in EVENT_TABLES}))
            out=self.run_jobs(None)
        self.assertEqual(len(out),16)
        for k in ('lineups','onoff','rotation','shots','possession_profiles','oncourt','playmaking','game_flow'):
            self.assertEqual(out[k].status,'UNAVAILABLE',k)
            self.assertTrue(all(not out[k].frames[n].empty for n in REGISTRY[k].quality_tables if n!='shot_spatial_calibration'),k)
        self.assertEqual(out['opponents'].status,'COMPLETE')
        self.assertEqual(out['opponents'].reason,'BOX_OR_OTHER_ROWS_WITHOUT_LINEUP_SHOOTING')

    def test_selective_not_implicitly_computed(self):
        with self.assertRaisesRegex(ValueError,'BATCH_COMPETITION_JOBS_ONLY'):compute(self.data,1,'rapm',{})


if __name__=='__main__':unittest.main()
