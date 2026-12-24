"""Original demo fixture: deterministic, isolated and internally consistent."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from config import DATA_DIR
from processing.parsers import parse_game
from reconstruction.pipeline import reconstruct_game
from scripts.demo.simulator import games, COMPETITION_ID
from scripts.demo.generate import verify_tables, target_dir, DEFAULT_SEED


class SyntheticDemoTests(unittest.TestCase):
    def test_round_robin_and_event_box_conservation(self):
        items=list(games(DEFAULT_SEED))
        self.assertEqual(items,list(games(DEFAULT_SEED)))
        self.assertEqual(len(items),6)
        self.assertEqual(len({t['game_id'] for _,_,t in items}),6)
        self.assertEqual(len({frozenset((r['team_a_organisation_id'],r['team_b_organisation_id'])) for _,r,_ in items}),6)
        people=set()
        for raw,row,truth in items:
            self.assertTrue(raw['synthetic'] and row['synthetic'])
            self.assertEqual(row['competition_competition_id'],COMPETITION_ID)
            self.assertNotEqual(row['team_a_score'],row['team_b_score'])
            tables=parse_game(raw)
            people.update(tables['box_players'].player_id)
            verify_tables(tables,truth)
        self.assertEqual(len(people),48)
        self.assertEqual(sum(t['periods']>4 for _,_,t in items),1)

    def test_exact_independent_lineups_and_possessions_including_overtime(self):
        for raw,row,truth in games(DEFAULT_SEED):
            with self.subTest(game=truth['game_id']):
                t=parse_game(raw)
                f,lineup,possession=reconstruct_game(t['pbp'],t['box_players'],t['box_teams'],t['period_scores'],
                    raw['game'],COMPETITION_ID,truth['game_id'])
                self.assertEqual((lineup,possession),('VERIFIED_EXACT','STRUCTURAL_PASS'))
                p=f['possessions']
                self.assertEqual(p.offense_team_side.value_counts().to_dict(),{s:truth['possessions_'+s.lower()] for s in 'AB'})
                for side in 'AB':
                    self.assertEqual(p.loc[p.offense_team_side.eq(side),'points'].sum(),truth['score_'+side.lower()])
                    self.assertEqual(f['stints']['points_'+side.lower()].sum(),truth['score_'+side.lower()])
                self.assertEqual(f['stints'].duration_seconds.sum(),2400+300*(truth['periods']-4))
                for row in f['player_reconstruction'].itertuples(index=False):
                    self.assertEqual(row.reconstructed_seconds,truth['player_seconds'].get(int(row.player_id),0))
                    self.assertEqual(row.reconstructed_plus_minus,truth['player_plus_minus'].get(int(row.player_id),0))

    def test_reject_inconsistent_box_row(self):
        raw,_,truth=next(games(DEFAULT_SEED))
        t=parse_game(raw)
        t['box_players'].loc[0,'points']+=1
        with self.assertRaisesRegex(ValueError,'Player event mismatch'):
            verify_tables(t,truth)

    def test_output_must_be_new_and_outside_real_data(self):
        with self.assertRaisesRegex(ValueError,'real data directory'):
            target_dir(DATA_DIR/'demo')
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'existing';p.mkdir()
            marker=p/'keep.txt';marker.write_text('keep')
            with self.assertRaisesRegex(ValueError,'Output already exists'):
                target_dir(p)
            self.assertEqual(marker.read_text(),'keep')
            self.assertEqual(target_dir(Path(tmp)/'new'),Path(tmp).resolve()/'new')


if __name__=='__main__':unittest.main()
