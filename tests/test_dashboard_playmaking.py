import unittest
from dataclasses import replace
from dashboard.services.playmaking import requests, validate, assemble, RATES, COUNTS, unassisted
from dashboard.services.queries import QueryInputError, PageResult
from dashboard.charts.playmaking import matrix


def edge(a=3,b=4,**changes):
    return dict(dict(competition_id=1,organisation_id=2,team_code='A',passer_id=a,receiver_id=b,context='FG',assists=2,points_created=6,fg2_made=1,fg3_made=1,ft_made=1,games=2,reference_eligible_team_games=5,passer_first_name='P',receiver_first_name='P'),**changes)


def stats():
    r=dict(competition_id=1,organisation_id=2,kind='player',player_id=3,sample='all',games=3,**{k:None for k in COUNTS})
    for k in RATES:r.update({k:None,k+'_numerator':None,k+'_denominator':None})
    r.update(fg_assisted_pct=75,fg_assisted_pct_numerator=3,fg_assisted_pct_denominator=4,assists=5,assists_covered_games=2)
    return r


def page(q,rows,token='abc',availability='AVAILABLE'):
    return PageResult(rows,[dict(competition_id=1,receipt_sha256=token,availability=availability,missing_columns=[])],{},q.job,q.table,'NOT_CHECKED',0,200,False,0,0)


class PlaymakingTests(unittest.TestCase):
    def test_scopes(self):
        self.assertIn(('kind','=','team'),requests(1)[0][1].filters)
        self.assertIn(('player_id','=',3),requests(1,2,3)[0][1].filters)
        self.assertIn(('game_id','=',9),requests(1,game=9,view='events')[0][1].filters)
        for args in [(0,), (1,0,3),(1,2,0,9),(1,0,0,0,'network'),(1,2,0,0,'events')]:
            with self.assertRaises(QueryInputError):requests(*args)
    def test_player_network_disjoint_queries(self):
        qs=requests(1,2,3,view='network',context='FG')
        self.assertEqual(len(qs),2)
        self.assertIn(('passer_id','=',3),qs[0][1].filters)
        self.assertIn(('passer_id','!=',3),qs[1][1].filters)
        self.assertEqual(len(assemble(qs,[page(qs[0][1],[edge()]),page(qs[1][1],[edge(4,3)])],'network')['rows']),2)
        with self.assertRaises(QueryInputError):assemble(qs,[page(qs[0][1],[edge()]),page(qs[1][1],[edge(3,3)])],'network')
    def test_context_and_game(self):
        q=requests(1,game=9,view='network',context='FT')[0][1]
        self.assertIn(('context','=','FT'),q.filters);self.assertNotIn('games',q.columns)
        self.assertNotIn('sample',q.columns)
    def test_edge_points(self):
        validate('network',[edge()]);validate('network',[edge(context='FT',points_created=3,fg2_made=0,fg3_made=0,ft_made=3)])
        for r in [edge(points_created=7),edge(assists=0),edge(games=6),edge(receiver_id=-1)]:
            with self.assertRaises(QueryInputError):validate('network',[r])
    def test_assisted_rate_missing(self):
        r=stats();validate('stats',[r]);r['fg2_assisted_pct']=0
        with self.assertRaises(QueryInputError):validate('stats',[r])
    def test_unassisted_matched_sample(self):
        r=stats();self.assertEqual(unassisted(r,'fg_assisted_pct'),1)
        self.assertIsNone(unassisted(r,'fg2_assisted_pct'))
        r.update(fg_assisted_pct_numerator=5,fg_assisted_pct_denominator=4,fg_assisted_pct=125)
        with self.assertRaises(QueryInputError):validate('stats',[r])
    def test_rate_matches_denominator(self):
        r=stats();r['fg_assisted_pct']=80
        with self.assertRaises(QueryInputError):validate('stats',[r])
        r=stats();r.update(assist_turnover_ratio=2,assist_turnover_ratio_numerator=4,assist_turnover_ratio_denominator=2);validate('stats',[r])
    def test_coverage_counts(self):
        r=stats();r['assists_covered_games']=4
        with self.assertRaises(QueryInputError):validate('stats',[r])
    def test_team_identity_and_types(self):
        validate('types',[dict(organisation_id=2,kind='team',player_id=0,turnovers=2,to_unknown=1)])
        with self.assertRaises(QueryInputError):validate('types',[dict(organisation_id=2,kind='team',player_id=1)])
    def test_receipt_identity_duplicates_overflow(self):
        qs=requests(1,2,3,view='network');a,b=[q for _,q in qs];p=page(a,[edge()]);z=page(b,[edge(4,3)])
        for bad in [page(b,[edge(4,3)],'def'),page(b,[edge(4,3,organisation_id=5)]),page(b,[edge(4,3),edge(4,3)]),replace(z,has_more=True)]:
            with self.assertRaises(QueryInputError):assemble(qs,[p,bad],'network')
    def test_unavailable(self):
        qs=requests(1,2,view='network');self.assertEqual(assemble(qs,[page(qs[0][1],[],None,'NOT_MATERIALIZED')],'network')['rows'],[])
    def test_event_unknown_status(self):
        r=dict(organisation_id=2,event_index=0,period_number=5,elapsed_seconds=2450,clock_seconds=250,fg_assist_status='UNKNOWN');validate('events',[r]);r['fg_assist_status']='MADE'
        with self.assertRaises(QueryInputError):validate('events',[r])
    def test_directed_matrix(self):
        f=matrix([edge(),edge(4,3,assists=1)],'assists','light');z=f.data[0].z
        self.assertEqual([list(r) for r in z],[[None,2],[1,None]])
        self.assertEqual(f.layout.xaxis.title.text,'Receiver')
        with self.assertRaises(ValueError):matrix([edge(),edge(4,3,organisation_id=5)],'assists','light')
    def test_ui(self):
        try:import dash, dash_ag_grid
        except ImportError:self.skipTest('Dash/AG Grid not installed')
        from dashboard.components.playmaking import panel,network_table,stats_table,event_table
        from types import SimpleNamespace
        for kind,ids in [('competitions',(1,)),('teams',(1,2)),('games',(1,9)),('players',(1,2,3))]:
            self.assertEqual(panel(SimpleNamespace(kind=kind,ids=ids)).children[0].children,'Playmaking & assist networks')
        self.assertIsNotNone(network_table([edge()],1,'network',0))
        self.assertIsNotNone(stats_table([stats()],1,'stats','stats',0))
        self.assertIsNotNone(event_table([dict(organisation_id=2,event_index=1)],1,'event'))
