import importlib.util
import unittest
from types import SimpleNamespace
from dashboard.services.player_impact import (impact_query, load_impact, eligible_rating_rows,
    opponent_position_display, VIEWS, RATE_GROUPS)
from dashboard.services.lineup_explorer import METHODS
from dashboard.services.queries import QueryInputError, PageResult


def row(**kw):
    return dict(competition_id=1,organisation_id=6,player_id=7,first_name='Test',last_name='Player',team_code='T',on_minutes=20,off_minutes=10,
        on_supported_full_off_possessions=30,on_supported_full_def_possessions=32,off_supported_full_off_possessions=18,off_supported_full_def_possessions=20,
        on_supported_full_ortg=120,on_supported_full_drtg=100,on_supported_full_net_rating=20,
        off_supported_full_ortg=100,off_supported_full_drtg=110,off_supported_full_net_rating=-10,
        supported_full_net_rating_diff=30)|kw


def page(rows,token='receipt',more=False):
    return PageResult(rows,[dict(availability='AVAILABLE',receipt_sha256=token)],{'AVAILABLE':1},'onoff','onoff_competition_stats','NOT_CHECKED',0,200,more,2,1)


class ImpactTests(unittest.TestCase):
    def test_onoff_scopes_and_methods(self):
        for m in METHODS:
            for org,pid,game,level,period in [(6,0,0,'competition',None),(6,7,0,'competition',None),(6,7,0,'game',None),(0,0,123,'game',None),(0,0,123,'period',5)]:
                q=impact_query(1,org,pid,game,'onoff',level,m,period)
                self.assertEqual(q.table,f'onoff_{level}_stats')
                self.assertIn(m+'_net_rating_diff',q.columns)
                self.assertIn('unknown_'+m+'_off_possessions',q.columns)
                self.assertIn('mixed_'+m+'_def_possessions',q.columns)
                if game:self.assertIn(('game_id','=',game),q.filters)
                if period:self.assertIn(('period_number','=',5),q.filters)
                if pid:self.assertIn(('player_id','=',pid),q.filters)
    def test_all_observed_rates_and_exposure(self):
        from analytics.oncourt_rates import RATES
        self.assertEqual(set(RATES),set().union(*(set(d) for d in RATE_GROUPS.values())))
        for v,metrics in RATE_GROUPS.items():
            for level in ('competition','game'):
                q=impact_query(1,6,7,0,v,level,'terminal')
                self.assertLessEqual(len(q.columns),64)
                self.assertEqual(q.table,f'oncourt_player_{level}_stats')
                for k in metrics:
                    self.assertTrue({k,k+'_numerator',k+'_denominator'}<=set(q.columns))
                    self.assertEqual(k+'_games' in q.columns,level=='competition')
                    self.assertEqual(k+'_positive_exposure_games' in q.columns,level=='competition')
    def test_shooting_sources_and_positions(self):
        for view,sample in [('shot_event','event'),('shot_possession','supported_full_event_checked')]:
            q=impact_query(1,6,7,0,view,'competition','full')
            self.assertEqual(q.table,'onoff_shooting_competition_stats');self.assertIn(('sample','=',sample),q.filters);self.assertIn(('size','=',1),q.filters)
        q=impact_query(1,6,7,0,'position_group','competition','full')
        self.assertIn(('defender_player_id','=',7),q.filters);self.assertNotIn(('player_id','=',7),q.filters)
        self.assertIn(('position_level','=','group'),q.filters)
    def test_invalid_scopes(self):
        for org,pid,game,view,level,method,period in [(0,0,0,'onoff','competition','full',None),(6,7,10,'onoff','game','full',None),(6,7,0,'onoff','period','full',4),(0,0,10,'production','period','full',4),(6,0,0,'shot_event','competition','full',None),(6,7,0,'onoff','competition','estimated',None),(0,0,10,'onoff','period','full',0),(6,0,0,'onoff','game','full',None)]:
            with self.assertRaises(QueryInputError):impact_query(1,org,pid,game,view,level,method,period)
    def test_verified_scope_and_receipt(self):
        seen=[]
        def complete(q):seen.append(q);return page([row()])
        rows,msg,receipt=load_impact(SimpleNamespace(complete=complete),1,6,7,0,'onoff','competition','supported_full')
        self.assertEqual(rows,[row()]);self.assertEqual(receipt,'receipt');self.assertIn('NOT_CHECKED',msg)
        self.assertIn(('player_id','=',7),seen[0].filters)
    def test_wrong_identity_duplicate_and_incomplete(self):
        for p in (page([row(competition_id=9)]),page([row(organisation_id=9)]),page([row(player_id=8)]),page([row(),row()]),page([row()],token=None),page([row()],more=True)):
            with self.assertRaises(QueryInputError):load_impact(SimpleNamespace(complete=lambda q:p),1,6,7,0,'onoff','competition','supported_full')
    def test_empty_is_not_zero(self):
        rows,_,receipt=load_impact(SimpleNamespace(complete=lambda q:page([],token=None)),1,6,7,0,'onoff','competition','supported_full')
        self.assertEqual(rows,[]);self.assertIsNone(receipt)
    def test_threshold_all_four_possession_denominators(self):
        r=row();self.assertEqual(eligible_rating_rows([r],'supported_full',10,18),[r]);self.assertEqual(eligible_rating_rows([r],'supported_full',11,18),[])
        for state in ('on','off'):
            for side in ('off','def'):
                self.assertEqual(eligible_rating_rows([dict(r,**{state+'_supported_full_'+side+'_possessions':9})],'supported_full',0,10),[])
        self.assertEqual(eligible_rating_rows([row(off_supported_full_def_possessions=None)],'supported_full',0,0),[])
        with self.assertRaises(QueryInputError):eligible_rating_rows([r],'supported_full',-1,0)
    def test_no_fallback_to_estimated(self):
        r=row(on_supported_full_net_rating=None,supported_full_net_rating_diff=None)
        self.assertIsNone(eligible_rating_rows([r],'supported_full',0,0)[0]['supported_full_net_rating_diff'])
        self.assertEqual(eligible_rating_rows([r],'full',0,1),[])
    def test_position_denominator_and_missing(self):
        r=opponent_position_display(dict(points=10,opponent_player_seconds=1200,fg2_made=2,fg2_attempted=4,fg3_made=0,fg3_attempted=3,ft_made=0,ft_attempted=0))
        self.assertEqual((r['opponent_player_minutes'],r['points_per40'],r['fg2_pct'],r['fg3_pct'],r['ft_pct']),(20,20,50,0,None))
    @unittest.skipUnless(importlib.util.find_spec('plotly'),'Plotly required')
    def test_chart_preserves_sign_zero_and_missing(self):
        from dashboard.charts.player_impact import rating_chart
        f=rating_chart([row()], 'supported_full',0,0,'dark',True)
        self.assertEqual(list(f.data[0].y),[120,100,20]);self.assertEqual(list(f.data[1].y),[100,110,-10])
        f=rating_chart([row(),row(player_id=8,supported_full_net_rating_diff=0),row(player_id=9,supported_full_net_rating_diff=None)],'supported_full',0,0,'light')
        self.assertEqual(list(f.data[0].x),[30,0]);self.assertEqual(len(f.data[0].y),2)
    @unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash dependencies required')
    def test_ui_panel_callback_and_hidden_fields(self):
        from dashboard.app import create_app
        from dashboard.components.player_impact import panel,render
        from dashboard.components.interactive_table import interactive_table
        app=create_app();self.assertTrue(any('player-impact-content' in k for k in app.callback_map))
        for kind,ids in [('players',(1,6,7)),('teams',(1,6)),('games',(1,10))]:
            self.assertIn('Load / refresh player impact',str(panel(SimpleNamespace(kind=kind,ids=ids))))
        rendered=render(1,6,7,0,'onoff','competition','supported_full',[row()])
        self.assertIn('ON−OFF NetRtg',str(rendered));self.assertIn('Unknown seconds',str(rendered))
        grid=interactive_table(['A','B'],[['x','y']],'test',visible_headers=['A']).children[-1]
        self.assertEqual([c['hide'] for c in grid.columnDefs],[False,True])
