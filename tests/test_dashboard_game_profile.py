import importlib.util
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.game_profile import game_queries,load_game
from dashboard.services.queries import QueryInputError


def team(side,points,opp):
    return dict(competition_id=1,game_id=90,team_side=side,organisation_id=5 if side=='A' else 6,
                opp_organisation_id=6 if side=='A' else 5,team_name='Greece' if side=='A' else 'Spain',points=points,opp_points=opp)


def teams():return [team('A',85,80),team('B',80,85)]


def periods():
    rows=[]
    for i,(a,b) in enumerate([(20,20),(20,20),(20,20),(15,15),(10,5)],1):
        rows.extend([dict(team('A',a,b),period_number=i),dict(team('B',b,a),period_number=i)])
    return rows


def player(**kw):
    return dict(dict(competition_id=1,game_id=90,team_side='A',organisation_id=5,player_id=7,first_name='Test',last_name='Player',participation='PLAYED',seconds_played=1800,points=0,plus_minus=0),**kw)


def page(rows,availability='AVAILABLE',receipt='team',more=False,comp=1,missing=()):
    return SimpleNamespace(rows=rows,has_more=more,coverage=[dict(competition_id=comp,availability=availability,receipt_sha256=receipt,missing_columns=list(missing))],summary={availability:1},source_freshness='NOT_CHECKED')


def service(*pages):
    return SimpleNamespace(batch=lambda qs: SimpleNamespace(pages=pages,total_ms=2))


class GameProfileTests(unittest.TestCase):
    def test_exact_game_queries(self):
        qs=game_queries(1,90)
        self.assertEqual([(q.job,q.table) for q in qs],[('teams_box','team_game_stats'),('teams_box','team_period_stats'),('players_box','player_game_stats')])
        for q in qs:
            self.assertEqual(q.competitions,(1,)); self.assertEqual(q.filters,(('game_id','=',90),));self.assertEqual(q.page_size,200)
        for ids in ((0,90),(1,True),('1',90),(1,-1)):
            with self.assertRaises(QueryInputError):game_queries(*ids)

    def test_ot_and_independent_player_publication(self):
        d=load_game(service(page(teams()),page(periods()),page([player()],receipt='player')),1,90)
        self.assertEqual(len(d['sections']['periods']['rows']),10)
        self.assertEqual(d['sections']['players']['rows'][0]['points'],0)
        self.assertEqual(d['sections']['players']['receipt'],'player')

    def test_no_game_rows_not_zero(self):
        d=load_game(service(page([]),page([]),page([],receipt='player')),1,90)
        self.assertTrue(all(not s['rows'] for s in d['sections'].values()))
        self.assertIn('NOT_CHECKED',d['sections']['teams']['message'])

    def test_missing_and_unverified(self):
        for p in (page([player()],'PREVIOUS_ONLY'),page([player()],missing=['points']),page([player()],more=True)):
            d=load_game(service(page(teams()),page(periods()),p),1,90)
            self.assertFalse(d['sections']['players']['rows']);self.assertEqual(len(d['sections']['teams']['rows']),2)

    def test_mismatched_game_or_competition(self):
        for p in (page([player(game_id=91)]),page([player(competition_id=2)]),page([],comp=2)):
            with self.assertRaises(QueryInputError):load_game(service(page(teams()),page(periods()),p),1,90)

    def test_receipt_mismatch(self):
        with self.assertRaises(QueryInputError):load_game(service(page(teams()),page(periods(),receipt='different'),page([])),1,90)

    def test_team_pair_and_duplicate(self):
        for t in (teams()[:1],[teams()[0]]*2,[team('A',85,81),team('B',80,85)]):
            with self.assertRaises(QueryInputError):load_game(service(page(t),page([]),page([])),1,90)

    def test_period_sequence_and_score(self):
        for p in (periods()[:-1],periods()[:8],periods()+periods()[:1]):
            with self.assertRaises(QueryInputError):load_game(service(page(teams()),page(p),page([])),1,90)
        d=load_game(service(page([]),page(periods()),page([])),1,90)
        self.assertFalse(d['sections']['periods']['rows'])

    def test_players_bad_identity(self):
        for r in ([player(organisation_id=6)],[player(player_id=None)],[player(),player()],[player(),player(team_side='B',organisation_id=6)]):
            with self.assertRaises(QueryInputError):load_game(service(page(teams()),page(periods()),page(r)),1,90)

    def test_integral_float_ids_normalized_and_dnp_preserved(self):
        r=player(organisation_id=5.0,player_id=7.0,participation='DNP',points=None)
        d=load_game(service(page(teams()),page([]),page([r])),1,90)['sections']['players']['rows'][0]
        self.assertIs(type(d['player_id']),int); self.assertIs(type(d['organisation_id']),int);self.assertIsNone(d['points'])


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class GameProfileUI(unittest.TestCase):
    def test_registration_and_render(self):
        from dashboard.app import create_app
        from dashboard.components.catalog_browser import detail_view
        from dashboard.components.game_profile import render_game
        from dashboard.services.entity_catalog import EntityCatalog
        from tests.test_dashboard_entity_catalog import fixture
        with TemporaryDirectory() as root:
            c=EntityCatalog(root);c.path.parent.mkdir(parents=True);c.path.write_text(json.dumps(fixture()),encoding='utf-8')
            self.assertIn('Game center — box scores',str(detail_view(c,('games',(1,90)))))
            app=create_app(); self.assertTrue(any('game-profile-content' in k for k in app.callback_map))
            data=load_game(service(page(teams()),page(periods()),page([player(),player(team_side='B',organisation_id=6,player_id=8,participation='DNP',points=0)])),1,90)
            s=str(render_game(data));self.assertIn('OT1',s);self.assertIn('profile-grid-table',s);self.assertIn('/players/1/5/7',s);self.assertIn('DNP',s)
