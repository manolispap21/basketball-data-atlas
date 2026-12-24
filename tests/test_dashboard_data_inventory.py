import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from importlib.util import find_spec
from unittest.mock import patch
from dashboard.services import data_inventory as inv
from dashboard.services.queries import QueryInputError


def fixture():
    report=dict(schema_version=1,scope='ALL',created_utc='2026-12-10T00:00:00+00:00',source_freshness='NOT_CHECKED',
        competitions=[dict(competition_id=1,name='Example',schedule_status='OK',snapshot_status='MANIFEST_ONLY',scheduled_games=2,completed_games=1,snapshot_games=1,snapshot_status_counts={'REVIEW':1}),dict(competition_id=2,schedule_status='NOT_FOUND',snapshot_status='NOT_FOUND')],
        games=[dict(competition_id=1,game_id=1,status_code='VALID',game_statistics_status_code='VALID',game_play_by_play_status_code='EMPTY'),dict(competition_id=1,game_id=2,status_code='INIT')],
        jobs=[dict(competition_id=1,job='teams_box',availability='COMPLETE',latest_attempt_matches=True),dict(competition_id=2,job='teams_box',availability='PREVIOUS_ONLY',latest_attempt_matches=False)],
        tables=[dict(competition_id=c,job='teams_box',table=t,availability=s,rows=n,diagnostic=d,columns=['competition_id'] if n is not None else None) for c,t,s,n,d in [(1,'team_competition_stats','AVAILABLE',2,False),(2,'team_competition_stats','PREVIOUS_ONLY',99,False),(1,'quality','DIAGNOSTIC',3,True),(2,'quality','UNAVAILABLE',0,True),(1,'empty','EMPTY',0,False),(2,'missing','NOT_MATERIALIZED',None,False)]],
        quality=[dict(competition_id=1,job='teams_box',table='quality',column='eligible',total_rows=3,counts=[dict(value=True,rows=1),dict(value=False,rows=1),dict(value=None,rows=1)])],
        teams=[dict(competition_id=1)],players=[dict(competition_id=1),dict(competition_id=1)],errors=[dict(competition_id=2,source='schedule',error='test')],
        multi_rapm=[dict(cohort=dict(gender='M',age='SENIOR',type='NT',discipline='5x5',official='Y'),availability='AVAILABLE',games=2,possessions=200)])
    report['summary']={k:len(report[k]) for k in ('competitions','games','jobs','tables','quality','teams','players','errors')}
    report['summary'].update(multi_rapm_cohorts=1,snapshot_manifests=1)
    return report


class InventoryTests(unittest.TestCase):
    def test_edition_missing_is_not_zero(self):
        r=inv.build(fixture(),'editions');a,b=r.rows
        self.assertEqual(a[6:10],(2,1,'MANIFEST_ONLY',1));self.assertEqual(a[11:13],(1,2));self.assertIsNone(b[6]);self.assertIsNone(b[9]);self.assertEqual(b[11:13],(0,0))
        self.assertEqual(inv.build(fixture(),'editions','1').rows,(a,))
    def test_table_status_separation(self):
        r=inv.build(fixture(),'tables');rows={x[1]:x for x in r.rows}
        self.assertEqual(rows['team_competition_stats'][-4:],(2,2,0,99));self.assertEqual(rows['quality'][-4:],(2,0,3,0));self.assertEqual(rows['missing'][-4:],(0,0,0,0));self.assertIn('PREVIOUS_ONLY: 1',rows['team_competition_stats'][3])
    def test_job_status_counts(self):
        r=inv.build(fixture(),'jobs',job='teams_box');self.assertEqual(r.rows,(('teams_box',2,'COMPLETE: 1 · PREVIOUS_ONLY: 1'),))
        self.assertEqual(inv.build(fixture(),'job_detail',2).rows[0][1],'PREVIOUS_ONLY')
    def test_table_detail_preserves_null(self):
        r=inv.build(fixture(),'table_detail',2);self.assertEqual(r.rows[-1][4:6],(None,None))
    def test_quality_partition_and_null(self):
        r=inv.build(fixture(),'quality',1,'teams_box');self.assertEqual(len(r.rows),3);self.assertEqual({x[3] for x in r.rows},{'True','False','(null)'})
        self.assertAlmostEqual(sum(x[-1] for x in r.rows),100)
        f=fixture();f['quality'][0]['total_rows']=4
        with self.assertRaises(QueryInputError):inv.build(f,'quality',1,'teams_box')
    def test_schedule_not_download_claim(self):
        r=inv.build(fixture(),'schedule');self.assertEqual(sum(x[-1] for x in r.rows),2);self.assertIn('does not prove',r.note);self.assertEqual([x[4:6] for x in r.rows if x[2]], [('VALID','EMPTY')])
    def test_errors_and_cohorts(self):
        self.assertFalse(inv.build(fixture(),'errors',1).rows);self.assertEqual(inv.build(fixture(),'errors',2).rows[0][-1],'test');self.assertEqual(inv.build(fixture(),'cohorts').rows[0][3:5],(2,200))
    def test_scope_validation(self):
        for args in [('unknown',None,None),('quality',None,None),('quality',1,None),('table_detail',None,None),('editions',99,None),('jobs',None,'not-a-job'),('cohorts',1,None),('schedule',1,'teams_box')]:
            with self.assertRaises(QueryInputError):inv.build(fixture(),*args)
    def test_no_truncation(self):
        with patch.object(inv,'MAX_TABLE_ROWS',1):
            with self.assertRaises(QueryInputError):inv.build(fixture(),'editions')
    def test_read_only_replacement_and_bounds(self):
        with TemporaryDirectory() as d:
            service=inv.InventoryService(d);p=service.path
            with self.assertRaises(FileNotFoundError):service.read('editions')
            self.assertFalse(p.parent.exists());p.parent.mkdir(parents=True);p.write_text(json.dumps(fixture()),encoding='utf-8');before=p.read_bytes()
            self.assertEqual(service.read('editions').created,'2026-12-10T00:00:00+00:00');self.assertEqual(p.read_bytes(),before)
            f=fixture();f['created_utc']='2026-12-11T00:00:00+00:00';p.write_text(json.dumps(f),encoding='utf-8');self.assertEqual(service.read('editions').created,f['created_utc'])
            with patch.object(inv,'MAX_CATALOG_BYTES',8):
                with self.assertRaises(QueryInputError):service.read('editions')
    def test_invalid_summary(self):
        f=fixture();f['summary']['jobs']=1
        with self.assertRaises(ValueError):inv.build(f,'jobs')
    @unittest.skipUnless(find_spec('dash') and find_spec('dash_ag_grid'),'Dash dependencies absent')
    def test_ui_integration(self):
        from dashboard.app import create_app
        from dashboard.layout import render_page
        from dashboard.components.data_inventory import render
        from dashboard.services.catalog_status import CatalogStatusService
        with TemporaryDirectory() as d:
            app=create_app();self.assertIn('inventory-result.children',app.callback_map)
            self.assertIn('inventory-load',str(render_page('/data',CatalogStatusService(d))))
            s=str(render(inv.build(fixture(),'editions'),'editions'));self.assertIn('NOT_PERFORMED',s);self.assertIn('inventory-editions',s)
