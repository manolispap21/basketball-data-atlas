import tempfile
import unittest
from pathlib import Path

import pandas as pd
from analytics.team_stats import build_team_tables
from test_analytics_quality import fixture


class LegacyAnalyticsTests(unittest.TestCase):

    def test_closed_game_with_partial_coverage(self):
        s, box, _, _ = fixture()

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)

            meta = data / 'metadata' / '1'
            meta.mkdir(parents=True)

            pd.DataFrame([
                dict(s, game_id=1, status_code='CLOS'),
                dict(s, game_id=2, status_code='CLOS'),
                dict(s, game_id=3, status_code='INIT'),
            ]).to_csv(meta / 'schedule.csv', index=False)

            game = data / 'processed' / '1' / '1'
            game.mkdir(parents=True)

            box.assign(
                game_id=1,
                competition_id=1
            ).to_csv(
                game / 'box_teams.csv',
                index=False
            )

            frames = build_team_tables(
                data, 1, box_only=True
            )

            self.assertEqual(
                len(frames['team_game_stats']), 2
            )

            quality = frames['team_analytics_quality']

            self.assertEqual(len(quality), 2)
            self.assertEqual(quality.box_eligible.sum(), 1)

            totals = frames['team_competition_stats']

            self.assertTrue(
                totals.box_coverage_pct.eq(50).all()
            )

            self.assertTrue(
                totals.estimated_games.eq(1).all()
            )

            self.assertTrue(
                totals.reconstructed_candidate_games.eq(0).all()
            )


if __name__ == '__main__':
    unittest.main()