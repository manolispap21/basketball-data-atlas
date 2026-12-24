import importlib.util
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from dashboard.services.team_visuals import visual_queries, load_visuals
from dashboard.services.queries import QueryInputError
from dashboard.charts.team_visuals import position_chart, tactical_chart, shot_chart


def row(**extra):
    return dict(competition_id=1,organisation_id=5,**extra)


def page(rows=(), availability='AVAILABLE', token='abc', more=False, missing=()):
    return SimpleNamespace(rows=list(rows),has_more=more,coverage=[dict(availability=availability,receipt_sha256=token,missing_columns=list(missing))],summary={availability:1},source_freshness='NOT_CHECKED')


def run(pages):
    return load_visuals(SimpleNamespace(batch=lambda qs:SimpleNamespace(pages=pages,total_ms=100)),1,5,'VALUE')


class TeamVisualServiceTests(unittest.TestCase):
    def test_exact_queries(self):
        specs=visual_queries(1,5,'ZONE')
        self.assertEqual(len(specs),6)
        self.assertEqual([q.job for _,q in specs],['opponents_box']*2+['opponents']*2+['shots']*2)
        self.assertTrue(all(q.competitions==(1,) and q.page_size==200 and ('organisation_id','=',5) in q.filters for _,q in specs))
        self.assertIn(('dimension','=','ZONE'),specs[-1][1].filters)
        self.assertIn(('direction','=','OFF'),specs[-2][1].filters)
        self.assertIn(('direction','=','DEF'),specs[-1][1].filters)
        for args in ((1,5,'bad'),(1,True,'ZONE'),(0,5,'ZONE')):
            with self.assertRaises(QueryInputError):visual_queries(*args)

    def test_batch_and_coverage(self):
        calls=[]
        def batch(qs):
            calls.append(qs)
            return SimpleNamespace(pages=(page([row(position_level='group',position_bucket='G')]),page(availability='NOT_MATERIALIZED'),page(more=True),page(missing=['seconds']),page(availability='EMPTY'),page(availability='PREVIOUS_ONLY')),total_ms=120)
        data=load_visuals(SimpleNamespace(batch=batch),1,5,'VALUE')
        self.assertEqual(len(calls),1);self.assertEqual(len(calls[0]),6)
        ds=data['datasets'];self.assertEqual(len(ds['position_group']['rows']),1)
        self.assertTrue(all(not v['rows'] for k,v in ds.items() if k!='position_group'))
        self.assertIn('rather than truncated',ds['tactical_event']['message']);self.assertIn('NOT_CHECKED',ds['position_group']['message'])
        self.assertIsNone(ds['shots_DEF_VALUE']['receipt']);self.assertEqual(ds['shots_OFF_VALUE']['receipt'],'abc')

    def test_reject_incomplete_and_inconsistent_receipts(self):
        with self.assertRaises(QueryInputError):run([page()]*5)
        with self.assertRaises(QueryInputError):run([page(),page(token='other'),*[page()]*4])

    def test_reject_identity_and_duplicate(self):
        r=row(position_level='group',position_bucket='G')
        for rows in ([r,r],[dict(r,organisation_id=6)],[dict(r,competition_id=2)],[dict(r,position_level='declared')]):
            with self.assertRaises(QueryInputError):run([page(rows),*[page()]*5])


class TeamVisualFigureTests(unittest.TestCase):
    def test_position_zero_unknown_and_sample(self):
        f=position_chart([row(position_bucket='G',points_per_covered_game=0,games=3,opponent_box_games=5),row(position_bucket='UNKNOWN',points_per_covered_game=None)],'points_per_covered_game','light')
        self.assertEqual(list(f.data[0].x),[0,None]);self.assertEqual(list(f.data[0].y),['G','UNKNOWN']);self.assertEqual(tuple(f.data[0].customdata[0][:2]),(3,5));self.assertEqual(f.layout.paper_bgcolor,'#ffffff')

    def test_tactical_event_not_rating(self):
        r=row(tactic='declared_center',state='YES',sample='event',seconds=120,points_for=20,points_against=25)
        f=tactical_chart([r,dict(r,tactic='two_bigs'),dict(r,sample='supported_full_event_checked')],'declared_center','event','dark')
        self.assertEqual(len(f.data),1);self.assertEqual(list(f.data[0].x),[-5]);self.assertEqual(f.data[0].customdata[0][1],2)

    def test_tactical_possession_no_fallback(self):
        r=row(tactic='three_guards',state='YES',sample='supported_full_event_checked',off_points=20,def_points=15,off_possessions=10,def_possessions=12)
        f=tactical_chart([r,dict(r,state='UNKNOWN',off_possessions=0)],'three_guards','supported_full_event_checked','dark')
        self.assertEqual(list(f.data[0].x),[200,None]);self.assertEqual(list(f.data[1].x),[125,125]);self.assertEqual(list(f.data[2].x),[75,None]);self.assertEqual(tuple(f.data[2].customdata[0][2:]),(10,12))

    def test_shot_systems_and_missing(self):
        r=dict(statistic_system='FLS',bucket='2',group='',state='',attempt_share_pct=0,fga=10)
        f=shot_chart([r,dict(r,statistic_system='OTHER',attempt_share_pct=100)],[dict(r,bucket='3',attempt_share_pct=80)],'VALUE','attempt_share_pct','dark')
        self.assertEqual(list(f.data[0].y),['FLS · 2','FLS · 3','OTHER · 2']);self.assertEqual(list(f.data[0].x),[0,None,100]);self.assertEqual(list(f.data[1].x),[None,80,None]);self.assertEqual(f.data[0].customdata[0][1],10)

    def test_empty(self):
        self.assertEqual(len(position_chart([], 'ts_pct','dark').data),0)
        self.assertEqual(len(tactical_chart([], 'two_bigs','event','light').data),0)
        self.assertEqual(len(shot_chart([],[],'VALUE','fga','dark').data),0)


@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash dependencies required')
class TeamVisualUITests(unittest.TestCase):
    def test_registration_and_team_sections(self):
        from dashboard.app import create_app
        from dashboard.config import DashboardConfig
        from dashboard.components.catalog_browser import detail_view
        from dashboard.services.entity_catalog import EntityCatalog
        from tests.test_dashboard_entity_catalog import fixture
        with TemporaryDirectory() as root:
            e=EntityCatalog(root);e.path.parent.mkdir(parents=True);e.path.write_text(json.dumps(fixture()),encoding='utf-8')
            text=str(detail_view(e,('teams',(1,5))))
            for name in ('#team-summary','#team-trends','#team-opponents','#team-comparisons','Load / refresh team comparisons','Analytics coverage (catalog)'):
                self.assertIn(name,text)
            app=create_app(DashboardConfig(root));self.assertTrue(any('team-visuals-charts' in k for k in app.callback_map))

    def test_render_empty(self):
        from dashboard.components.team_visuals import render
        data=run([page()]*6)
        text=str(render(data,'position_group','points_per_covered_game','declared_center','attempt_share_pct','dark'))
        self.assertIn('No eligible numeric values',text);self.assertIn('Shooting profiles',text)
