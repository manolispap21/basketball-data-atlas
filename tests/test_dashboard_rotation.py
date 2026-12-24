import unittest
from copy import deepcopy
from dashboard.services.rotation import requests, validate_rows, validate_game, lineup_ids, period_bounds, unknown_intervals
from dashboard.services.queries import QueryInputError
from dashboard.charts.rotation import timeline


def fixture():
    rows=[];spells=[];opening=[]
    for pid in range(1,6):
        rows.append(dict(competition_id=1,organisation_id=2,game_id=3,player_id=pid,team_code='A',first_name='Test',seconds=2700,minutes=45,points_for=10,points_against=5,plus_minus=5,period_spells=5,known_team_seconds=2700,game_seconds=2700,starter=1,closer=1,reported_starter=None,observed_entries=0,observed_exits=0,unknown_boundaries=0))
        for p in range(1,6):
            a,b=period_bounds(p)
            spells.append(dict(competition_id=1,organisation_id=2,game_id=3,player_id=pid,period_number=p,start_elapsed=a,end_elapsed=b,seconds=b-a,points_for=2,points_against=1,plus_minus=1,start_reason='PERIOD_START',end_reason='PERIOD_END'))
    for phase in ('opening','closing'):opening.append(dict(competition_id=1,organisation_id=2,game_id=3,phase=phase,players='[1,2,3,4,5]',lineup_known=True))
    return {k:dict(rows=v,receipt='abc') for k,v in [('games',rows),('spells',spells),('opening_game',opening)]}


class RotationTests(unittest.TestCase):
    def test_scopes(self):
        self.assertEqual(len(requests(1,game=3,view='game')),3)
        q=requests(1,2,4,view='games')[0][1]
        self.assertEqual(q.filters,(('organisation_id','=',2),('player_id','=',4)))
        with self.assertRaises(QueryInputError):requests(1,2,4,view='opening')
    def test_ot_and_totals(self):
        s=fixture()
        for name,q in requests(1,game=3,view='game'):validate_rows(name,s[name]['rows'],q)
        self.assertEqual(validate_game(s),2700)
        self.assertEqual(period_bounds(6),(2700,3000))
    def test_unknown_lineup(self):
        self.assertEqual(lineup_ids(dict(lineup_known=False,players=None)),[])
        with self.assertRaises(QueryInputError):lineup_ids(dict(lineup_known=True,players='[1,1,2,3,4]'))
    def test_identity(self):
        s=fixture();s['games']['rows'][0]['game_id']=4
        q=requests(1,game=3,view='game')[0][1]
        with self.assertRaises(QueryInputError):validate_rows('games',s['games']['rows'],q)
    def test_invalid_spell(self):
        s=fixture();s['spells']['rows'][0]['end_elapsed']=601
        q=requests(1,game=3,view='game')[1][1]
        with self.assertRaises(QueryInputError):validate_rows('spells',s['spells']['rows'],q)
    def test_overlap(self):
        s=fixture();s['spells']['rows'][1]['start_elapsed']=500
        with self.assertRaises(QueryInputError):validate_game(s)
    def test_disagree(self):
        s=fixture();s['spells']['rows'][0]['points_for']=3
        with self.assertRaises(QueryInputError):validate_game(s)
    def test_opening_mismatch(self):
        s=fixture();s['games']['rows'][0]['starter']=0
        with self.assertRaises(QueryInputError):validate_game(s)
    def test_partial(self):
        s=fixture();s['spells']['receipt']=None;s['spells']['rows']=[]
        self.assertIsNone(validate_game(s))
    def test_chart(self):
        s=fixture();f=timeline(s['games']['rows'],s['spells']['rows'],2700,'dark')
        self.assertEqual(len(f.data[0].x),25)
        self.assertEqual(list(f.layout.xaxis.range),[0,45])
        self.assertEqual(len(f.layout.shapes),4)
    def test_known_denominators(self):
        r=dict(fixture()['games']['rows'][0],games=1,starter_known_games=0,closer_known_games=1)
        q=requests(1,2)[0][1]
        with self.assertRaises(QueryInputError):validate_rows('totals',[r],q)
    def test_zero_duration_scoring_spell(self):
        s=fixture();r=s['games']['rows'][0];r['period_spells']+=1;r['points_for']+=2;r['plus_minus']+=2
        spell=dict(s['spells']['rows'][0],start_elapsed=600,end_elapsed=600,seconds=0,points_for=2,points_against=0,plus_minus=2)
        s['spells']['rows'].append(spell)
        self.assertEqual(validate_game(s),2700)
        self.assertEqual(len(timeline(s['games']['rows'],s['spells']['rows'],2700,'light').data[0].x),25)
    def test_unknown_gaps(self):
        s=fixture()
        for r in s['games']['rows']:
            r['seconds']-=600;r['known_team_seconds']-=600;r['period_spells']-=1;r['points_for']-=2;r['points_against']-=1;r['plus_minus']-=1
        s['spells']['rows']=[r for r in s['spells']['rows'] if r['period_number']!=2]
        self.assertEqual(validate_game(s),2700)
        self.assertEqual(unknown_intervals(s['spells']['rows'],2,2700),[(600,1200)])
        self.assertEqual(timeline(s['games']['rows'],s['spells']['rows'],2700,'dark').data[0].name,'Unknown lineup time')
    def test_ui(self):
        try:import dash, dash_ag_grid
        except ImportError:self.skipTest('Dash/AG Grid not installed')
        from dashboard.components.rotation import panel
        from types import SimpleNamespace
        self.assertEqual(panel(SimpleNamespace(kind='games',ids=(1,3))).children[0].children,'Rotations · starters & closers')
