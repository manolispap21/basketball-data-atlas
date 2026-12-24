"""Regression tests for local identity aliases and independently ordered rosters."""
import unittest
from copy import deepcopy
from processing.parsers import parse_game, resolve_game_teams
from tests.test_team_detail_mapping import fixture


def alias_fixture():
    raw = fixture()
    raw['game'].update(teamAScore=2, teamBScore=0)
    raw['game']['teamA']['teamId'] = 1000
    raw['game']['teamB']['teamId'] = 2000
    raw['gameDetails']['teamA']['Id'] = 'T_99'
    raw['gameDetails']['c'][0]['Id'] = 'T_99'
    raw['gameDetails']['teamA']['Children'].append({'Id':'P_102','Stats':{'PTS':0,'TP':'0:0'}})
    raw['playersTeamA'].append({'personId':102,'firstName':'A2'})
    events = raw['playByPlay']['items']['Q1']['items']
    events[0]['oId'] = 99
    events.extend([{'Id':'2','ac':'REB','oId':99,'pId':102,'Time':'8:0'},
                   {'Id':'3','ac':'TIMO','oId':1000,'Time':'7:0'}])
    return raw


class TeamAliasTests(unittest.TestCase):
    def test_alias_and_team_id(self):
        raw = alias_fixture()
        original = deepcopy(raw)
        t = parse_game(raw)
        self.assertEqual(t['pbp']['team_side'].tolist(), ['A']*3)
        self.assertEqual(t['pbp']['organisation_id'].tolist(), [99,99,1000])
        self.assertEqual(t['box_teams']['organisation_id'].tolist(), [10,20])
        self.assertEqual(t['period_scores']['points'].tolist(), [2,0])
        self.assertEqual(raw, original)

    def test_independent_roster_and_detail_order(self):
        from pandas.testing import assert_frame_equal
        raw = alias_fixture()
        expected = parse_game(raw)
        for swap_details in (False,True):
            for swap_rosters in (False,True):
                alt = deepcopy(raw)
                if swap_details:
                    d = alt['gameDetails']; d['teamA'],d['teamB']=d['teamB'],d['teamA']
                if swap_rosters:
                    alt['playersTeamA'],alt['playersTeamB']=alt['playersTeamB'],alt['playersTeamA']
                for name,table in parse_game(alt).items():
                    assert_frame_equal(table,expected[name])

    def test_exact_ids_swapped_rosters(self):
        raw = fixture(); expected = parse_game(raw)
        raw['playersTeamA'],raw['playersTeamB']=raw['playersTeamB'],raw['playersTeamA']
        from pandas.testing import assert_frame_equal
        assert_frame_equal(parse_game(raw)['box_players'],expected['box_players'])

    def test_reject_conflicting_actor(self):
        raw=alias_fixture();raw['playByPlay']['items']['Q1']['items'][1]['pId']=201
        with self.assertRaisesRegex(ValueError,'conflicting PBP actor'): resolve_game_teams(raw)

    def test_reject_missing_evidence(self):
        raw=alias_fixture();raw['playByPlay']['items']['Q1']['items'].pop(1)
        with self.assertRaisesRegex(ValueError,'insufficient PBP'):resolve_game_teams(raw)

    def test_reject_score_disagreement(self):
        raw=alias_fixture();raw['game']['teamAScore']=5
        with self.assertRaisesRegex(ValueError,'scores disagree'):resolve_game_teams(raw)

    def test_reject_roster_disagreement(self):
        raw=alias_fixture();raw['playersTeamA'].pop()
        with self.assertRaisesRegex(ValueError,'roster sets'):resolve_game_teams(raw)

    def test_reject_team_id_collision(self):
        raw=alias_fixture();raw['game']['teamA']['teamId']=20
        with self.assertRaisesRegex(ValueError,'conflicting team ID'):resolve_game_teams(raw)

    def test_reject_unknown_event_id(self):
        raw=alias_fixture();raw['playByPlay']['items']['Q1']['items'][2]['oId']=999
        with self.assertRaisesRegex(ValueError,'unknown PBP team ID'):resolve_game_teams(raw)

if __name__ == '__main__': unittest.main()
