"""Regression tests for source team ordering, independent of network/data."""
import unittest
from copy import deepcopy
from processing.parsers import parse_game, resolve_team_details


def fixture():
    a = {'Id': 'T_10', 'Score': 2, 'Stats': {'PTS': 2},
         'Children': [{'Id': 'P_101', 'Stats': {'PTS': 2, 'TP': '10:0'}}]}
    b = {'Id': 'T_20', 'Score': 0, 'Stats': {'PTS': 0},
         'Children': [{'Id': 'P_201', 'Stats': {'PTS': 0, 'TP': '10:0'}}]}
    return {'game': {'gameId': 1, 'competition': {'competitionId': 2},
                     'teamA': {'organisationId': 10}, 'teamB': {'organisationId': 20}},
            'gameDetails': {'teamA': a, 'teamB': b,
                            'c': [{'Id': 'T_10', 'Periods': [{'Id': 'Q1', 'Score': 2}]},
                                  {'Id': 'T_20', 'Periods': [{'Id': 'Q1', 'Score': 0}]}]},
            'playersTeamA': [{'personId': 101, 'firstName': 'A'}],
            'playersTeamB': [{'personId': 201, 'firstName': 'B'}],
            'playByPlay': {'items': {'Q1': {'items': [{'Id': '1', 'ac': 'P2', 'oId': 10,
                                                      'pId': 101, 'made': True, 'Time': '9:0'}]}}}}


class TeamDetailMappingTests(unittest.TestCase):
    def test_swapped_details_same_tables_as_canonical(self):
        raw = fixture()
        original = parse_game(raw)
        swapped = deepcopy(raw)
        d = swapped['gameDetails']
        d['teamA'], d['teamB'] = d['teamB'], d['teamA']
        from pandas.testing import assert_frame_equal
        for name, table in parse_game(swapped).items():
            assert_frame_equal(table, original[name])
        self.assertEqual(original['box_players']['first_name'].tolist(), ['A', 'B'])
        self.assertEqual(original['box_teams']['score'].tolist(), [2, 0])
        self.assertEqual(original['pbp']['running_score_a'].tolist(), [2])
        self.assertEqual(d['teamA']['Id'], 'T_20')

    def test_partial_known_swapped_detail(self):
        raw = fixture()
        d = raw['gameDetails']
        d['teamA'] = d.pop('teamB')
        result = resolve_team_details(raw['game'], d)
        self.assertEqual(set(result), {'B'})
        self.assertEqual(result['B'][0], 'A')

    def test_duplicate_identity_rejected(self):
        raw = fixture()
        raw['gameDetails']['teamB']['Id'] = 'T_10'
        with self.assertRaisesRegex(ValueError, 'Duplicate box-score'):
            parse_game(raw)

    def test_unknown_identity_rejected(self):
        raw = fixture()
        raw['gameDetails']['teamB']['Id'] = 'T_99'
        with self.assertRaisesRegex(ValueError, 'Unmatched box-score'):
            parse_game(raw)

    def test_legacy_missing_identity_same_slot(self):
        raw = fixture()
        del raw['gameDetails']['teamB']['Id']
        result = resolve_team_details(raw['game'], raw['gameDetails'])
        self.assertEqual(result['B'][0], 'B')

    def test_ambiguous_partial_swap_rejected(self):
        raw = fixture()
        d = raw['gameDetails']
        d['teamA'], d['teamB'] = d['teamB'], d['teamA']
        del d['teamB']['Id']
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            parse_game(raw)

    def test_no_details(self):
        self.assertEqual(resolve_team_details(fixture()['game'], {}), {})


if __name__ == '__main__':
    unittest.main()
