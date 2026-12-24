"""Legacy events may use a game team ID rather than an organisation ID."""
import unittest
from copy import deepcopy
import pandas as pd
from processing.parsers import parse_game, resolve_game_teams
from tests.test_team_detail_mapping import fixture


def legacy_fixture():
    raw = fixture()
    raw['game']['teamA']['teamId'] = 1000
    raw['game']['teamB']['teamId'] = 2000
    events = raw['playByPlay']['items']['Q1']['items']
    events.extend([
        {'Id': '2', 'ac': 'TREB', 'oId': 2000, 'Time': '8:0'},
        {'Id': '3', 'ac': 'TO', 'oId': 1000, 'Time': '7:0'},
        {'Id': '4', 'ac': 'REB', 'oId': 2000, 'pId': 201, 'Time': '6:0'},
        {'Id': '5', 'ac': 'TTO', 'oId': None, 'Time': '5:0'},
        {'Id': '6', 'ac': 'TREB', 'oId': 9999, 'Time': '4:0'},
    ])
    return raw


class EventTeamIdMappingTests(unittest.TestCase):
    def test_exact_team_ids_preserve_raw_id_and_missing_ids(self):
        raw = legacy_fixture()
        original = deepcopy(raw)
        pbp = parse_game(raw)['pbp']
        self.assertEqual(pbp.team_side.iloc[:4].tolist(), ['A', 'B', 'A', 'B'])
        self.assertTrue(pbp.team_side.iloc[4:].isna().all())
        self.assertEqual(pbp.organisation_id.iloc[:4].tolist(), [10, 2000, 1000, 2000])
        self.assertEqual(pbp.running_score_a.tolist(), [2] * 6)
        self.assertEqual(raw, original)

    def test_swapped_details_and_rosters(self):
        raw = legacy_fixture()
        expected = parse_game(raw)
        d = raw['gameDetails']
        d['teamA'], d['teamB'] = d['teamB'], d['teamA']
        raw['playersTeamA'], raw['playersTeamB'] = raw['playersTeamB'], raw['playersTeamA']
        for name, table in parse_game(raw).items():
            pd.testing.assert_frame_equal(table, expected[name])

    def test_conflicting_actor_prevents_alias(self):
        raw = legacy_fixture()
        raw['playByPlay']['items']['Q1']['items'][3]['pId'] = 101
        _, _, sides, _ = resolve_game_teams(raw)
        self.assertNotIn(2000, sides)
        self.assertEqual(sides[1000], 'A')

    def test_unknown_actor_prevents_alias(self):
        raw = legacy_fixture()
        raw['playByPlay']['items']['Q1']['items'][3]['pId'] = 9999
        self.assertNotIn(2000, resolve_game_teams(raw)[2])

    def test_duplicate_team_ids_not_admitted(self):
        raw = legacy_fixture()
        raw['game']['teamA']['teamId'] = 2000
        self.assertNotIn(2000, resolve_game_teams(raw)[2])

    def test_organisation_id_never_overwritten(self):
        raw = legacy_fixture()
        raw['game']['teamA']['teamId'] = 20
        self.assertEqual(resolve_game_teams(raw)[2][20], 'B')

    def test_missing_header_team_id_not_admitted(self):
        raw = legacy_fixture()
        del raw['game']['teamA']['teamId']
        self.assertNotIn(2000, resolve_game_teams(raw)[2])


if __name__ == '__main__':
    unittest.main()
