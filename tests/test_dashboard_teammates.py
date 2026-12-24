import importlib.util
import unittest
from types import SimpleNamespace
from dashboard.services.lineup_explorer import lineup_query, validate_page, METHODS
from dashboard.services.lineup_labels import label_rows
from dashboard.services.teammates import load_teammates, matrix
from dashboard.services.queries import QueryInputError, PageResult


def config(**kw):
    return dict(scope='matchup_teams',org=6,game=0,size=5,method='supported_full',minutes=5,possessions=10,players=None,period=None)|kw


def req(**kw):return dict(startRow=0,endRow=50)|kw


def pair(a,b,value=0):
    return dict(competition_id=1,organisation_id=6,size=2,players=f'[{a},{b}]',minutes=12,plus_minus=3,games=2,supported_full_net_rating=value,supported_full_off_possessions=22,supported_full_def_possessions=24)


def page(rows,token='receipt',more=False):
    return PageResult(rows,[dict(availability='AVAILABLE',receipt_sha256=token)],{'AVAILABLE':1},'lineups','lineup_competition_stats','NOT_CHECKED',0,200,more,2,1)


class MatchupTests(unittest.TestCase):
    def test_scopes_and_methods(self):
        for method in METHODS:
            for scope,org,game in [('matchup_teams',6,0),('matchup_competitions',0,0),('matchup_games',0,10)]:
                q=lineup_query(1,config(scope=scope,org=org,game=game,method=method),req(startRow=100,endRow=150,sortModel=[dict(colId=method+'_net_rating',sort='asc')]))
                self.assertEqual(q.table,'lineup_matchup_game_stats' if game else 'lineup_matchup_competition_stats')
                self.assertEqual(q.offset,100);self.assertEqual(q.order_by[0],(method+'_net_rating','asc'))
                self.assertIn(('opponent_players','asc'),q.order_by);self.assertIn(('opponent_organisation_id','asc'),q.order_by)
                self.assertIn((method+'_def_possessions','>=',10),q.filters)
    def test_invalid_matchup_size_period(self):
        for kw in [dict(size=2),dict(scope='matchup_games',game=9,org=0,period=4)]:
            with self.assertRaises(QueryInputError):lineup_query(1,config(**kw),req())
    def test_matchup_distinct_opponents(self):
        q=lineup_query(1,config(),req());r=dict(competition_id=1,organisation_id=6,size=5,players='[1,2,3,4,5]',opponent_organisation_id=7,opponent_players='[6,7,8,9,10]')
        self.assertEqual(validate_page(page([r,dict(r,opponent_players='[6,7,8,9,11]')]),q),'receipt')
        for rows in ([r,r],[dict(r,opponent_players='[6,6,8,9,10]')],[dict(r,opponent_players='[1,6,7,8,9]')],[dict(r,opponent_organisation_id=6)],[dict(r,opponent_players='[10,9,8,7,6]')]):
            with self.assertRaises(QueryInputError):validate_page(page(rows),q)
    def test_opponent_labels_use_opponent_ids(self):
        r=dict(size=5,organisation_id=6,players='[1,2,3,4,5]',opponent_organisation_id=7,opponent_players='[6,7,8,9,10]')
        names={(1,7,6):SimpleNamespace(fields=(('first_name','Correct'),)),(1,6,6):SimpleNamespace(fields=(('first_name','Wrong'),))}
        result=label_rows(1,[r],names,{(1,7):SimpleNamespace(title='Opponent')})[0]
        self.assertTrue(result['opponent_lineup_names'].startswith('Correct · ID 7'));self.assertEqual(result['opponent_team_name'],'Opponent')


class TeammateTests(unittest.TestCase):
    def test_exact_membership_after_complete_scope(self):
        seen=[]
        def complete(q):
            seen.append(q);return page([pair(1,12),pair(2,11),pair(11,12)])
        rows,_,receipt=load_teammates(SimpleNamespace(complete=complete),1,6,1,2,'supported_full',5,10)
        self.assertEqual([r['players'] for r in rows],['[1,12]']);self.assertEqual(receipt,'receipt');self.assertIn(('organisation_id','=',6),seen[0].filters)
    def test_all_sizes_exact_membership(self):
        for n in (2,3,4,5):
            import json
            r=dict(pair(1,2),size=n,players=json.dumps(list(range(1,n+1)),separators=(',',':')))
            rows,_,_=load_teammates(SimpleNamespace(complete=lambda q:page([r])),1,6,1,n,'supported_full',5,10)
            self.assertEqual(rows,[r])
    def test_incomplete_or_unverified(self):
        for p in (page([pair(1,2)],more=True),page([pair(1,2)],token=None),page([pair(1,2),pair(1,2)])):
            with self.assertRaises(QueryInputError):load_teammates(SimpleNamespace(complete=lambda q:p),1,6,1,2,'supported_full',5,10)
    def test_symmetric_missing_zero_and_sample(self):
        x,y,z,s=matrix([pair(1,2,0),pair(2,3,12)],None,'supported_full','net_rating')
        self.assertEqual(x,[1,2,3]);self.assertEqual(x,y);self.assertEqual(z,[[None,0,None],[0,None,12],[None,12,None]]);self.assertEqual(s[0][1],[12,22,24,2])
    def test_player_row_and_duplicate_rejection(self):
        x,y,z,_=matrix([pair(1,2,-2),pair(1,3,None)],1,'supported_full','net_rating')
        self.assertEqual((x,y,z),([2,3],[1],[[-2,None]]))
        with self.assertRaises(QueryInputError):matrix([pair(1,2),pair(1,2)],None,'supported_full','minutes')
    @unittest.skipUnless(importlib.util.find_spec('plotly'),'Plotly required')
    def test_heatmap_preserves_cells_and_unique_labels(self):
        from dashboard.charts.teammates import pair_heatmap
        f=pair_heatmap([pair(1,2,0)],{'1':'Same','2':'Same'},None,'supported_full','net_rating','dark')
        self.assertEqual(list(f.data[0].x),['Same (1)','Same (2)']);self.assertEqual([list(r) for r in f.data[0].z],[[None,0],[0,None]])
        self.assertEqual(f.data[0].zmid,0)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class TeammateUITests(unittest.TestCase):
    def test_grid_matchup_and_callbacks(self):
        from dashboard.components.lineup_explorer import make_grid, ident
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        import tempfile
        g=make_grid(ident('load','matchup_teams',1,6,0,1),config()).children[-1]
        self.assertEqual(g.rowModelType,'infinite');self.assertTrue(any(c['field']=='opponent_lineup_names' for c in g.columnDefs))
        with tempfile.TemporaryDirectory() as root:
            app=create_app(DashboardConfig(root));self.assertTrue(any('teammates-chart' in k for k in app.callback_map))
