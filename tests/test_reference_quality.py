"""Regression tests for conservative reference-quality warnings."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import pandas as pd
from processing.validation import validate_game


class ReferenceQualityTests(unittest.TestCase):
    def checks(self, deficits=(6,7), system='FLS', pm_mode='valid', duplicate=False, missing_time=False):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/'1'/'2'
            folder.mkdir(parents=True)
            players = []
            for i, side in enumerate('AB'):
                for j in range(10):
                    seconds = 1200 - (deficits[i] if j == 0 else 0)
                    pm = (5 if i == 0 else -5)
                    if pm_mode == 'zero' or (pm_mode == 'one_zero' and i == 0): pm = 0
                    if pm_mode == 'missing' and j == 0: pm = None
                    players.append(dict(team_side=side, player_id=(0 if duplicate and j==1 else i*10+j),
                                        seconds_played=None if missing_time and i==0 and j==0 else seconds,
                                        plus_minus=pm, points=10 if i==0 else 9, is_starter=j<5))
            pd.DataFrame(players).to_csv(folder/'box_players.csv',index=False)
            pd.DataFrame([dict(team_side='A',score=100),dict(team_side='B',score=90)]).to_csv(folder/'box_teams.csv',index=False)
            pd.DataFrame([dict(team_side=s,period_number=n,points=(25 if s=='A' else (22 if n<3 else 23))) for s in 'AB' for n in range(1,5)]).to_csv(folder/'period_scores.csv',index=False)
            pd.DataFrame(columns=['team_side','period_number','action_code','made']).to_csv(folder/'pbp.csv',index=False)
            (folder/'game_metadata.json').write_text(json.dumps(dict(teamAScore=100,teamBScore=90,statisticSystem=system)))
            return {(r['check'],r['team_side']):r for r in validate_game(folder)}

    def statuses(self, result, check):
        return [result[(check,s)]['status'] for s in 'AB']

    def test_small_negative_fls_warning(self):
        r=self.checks(); self.assertEqual(self.statuses(r,'player_seconds'),['WARN','WARN'])
        self.assertEqual(r[('player_seconds','A')]['actual'],11994)
        self.assertIn('TRUNCATION',r[('player_seconds','A')]['reason'])

    def test_original_tolerance(self):
        self.assertEqual(self.statuses(self.checks((5,-5)),'player_seconds'),['PASS','PASS'])

    def test_positive_excess(self):
        self.assertEqual(self.statuses(self.checks((-6,7)),'player_seconds'),['FAIL','FAIL'])

    def test_other_side_large_deficit(self):
        self.assertEqual(self.statuses(self.checks((6,10)),'player_seconds'),['FAIL','FAIL'])

    def test_non_fls(self):
        self.assertEqual(self.statuses(self.checks(system='OVR'),'player_seconds'),['FAIL','FAIL'])

    def test_missing_time(self):
        self.assertEqual(self.statuses(self.checks(missing_time=True),'player_seconds'),['SKIP','FAIL'])

    def test_duplicate_identity(self):
        self.assertEqual(self.statuses(self.checks(duplicate=True),'player_seconds'),['FAIL','FAIL'])

    def test_all_zero_pm(self):
        r=self.checks(pm_mode='zero'); self.assertEqual(self.statuses(r,'player_plus_minus'),['WARN','WARN'])
        self.assertEqual(r[('player_plus_minus','A')]['actual'],0)
        self.assertIn('UNUSABLE',r[('player_plus_minus','A')]['reason'])

    def test_one_side_zero(self):
        self.assertEqual(self.statuses(self.checks(pm_mode='one_zero'),'player_plus_minus'),['FAIL','PASS'])

    def test_valid_pm(self):
        self.assertEqual(self.statuses(self.checks(),'player_plus_minus'),['PASS','PASS'])

    def test_missing_pm(self):
        self.assertEqual(self.statuses(self.checks(pm_mode='missing'),'player_plus_minus'),['SKIP','SKIP'])

if __name__ == '__main__':
    unittest.main()
