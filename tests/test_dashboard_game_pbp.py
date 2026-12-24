import csv
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from dashboard.services.game_pbp import parse_pbp,load_pbp
from dashboard.services.queries import QueryInputError,QueryBusy,_GATE

FIELDS=('competition_id','game_id','event_index','period_number','period','clock','clock_seconds','action_code','action_id','description','player_id','organisation_id','team_side','score_a','running_score_a','made','made_effective','event_order_method')

def row(**overrides):
    return dict(dict(competition_id=1,game_id=90,event_index=1,period_number=1,period='Q1',clock='9:00',clock_seconds=540,action_code='P2',action_id='001',description='Shot, test',player_id=7,organisation_id=5,team_side='A',score_a=2,running_score_a=0,made='True',made_effective='False',event_order_method='SOURCE'),**overrides)

def payload(rows,fields=FIELDS):
    f=io.StringIO(newline='');w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)
    return f.getvalue().encode('utf-8-sig')

class PbpTests(unittest.TestCase):
    def test_explicit_sequence_same_clock(self):
        rows,warnings,sequence=parse_pbp(payload([row(event_index=2,action_id='000'),row()]),1,90)
        self.assertEqual([r['action_id'] for r in rows],['001','000']);self.assertEqual(sequence,'EVENT_INDEX');self.assertFalse(warnings)
        self.assertEqual(rows[0]['description'],'Shot, test')
    def test_source_and_derived_values_separate(self):
        r=parse_pbp(payload([row(score_a=2,running_score_a=0)]),1,90)[0][0]
        self.assertEqual((r['score_a'],r['running_score_a'],r['made'],r['made_effective']),(2,0,'True','False'))
        self.assertIsNone(r['score_b']);self.assertIsNone(r['player2_id'])
    def test_legacy_and_clock_review(self):
        rows,warnings,sequence=parse_pbp(payload([row(clock_seconds=5),row(clock_seconds=7,event_order_method='SOURCE_REVIEW')],tuple(k for k in FIELDS if k!='event_index')),1,90)
        self.assertEqual(sequence,'CSV_ROW_ORDER');self.assertEqual([r['event_index'] for r in rows],[1,2]);self.assertEqual(len(warnings),3)
    def test_ot_and_invalid_clock(self):
        self.assertFalse(parse_pbp(payload([row(period_number=5,clock_seconds=300)]),1,90)[1])
        self.assertTrue(parse_pbp(payload([row(period_number=5,clock_seconds=301)]),1,90)[1])
    def test_identity_validation(self):
        for r in (row(competition_id=2),row(game_id=91),row(player_id='7.2')):
            with self.assertRaises(QueryInputError):parse_pbp(payload([r]),1,90)
    def test_duplicate_or_missing_event_index(self):
        for rs in ([row(),row()],[row(event_index=2)],[row(event_index=None)]):
            with self.assertRaises(QueryInputError):parse_pbp(payload(rs),1,90)
    def test_empty_missing_and_success(self):
        with TemporaryDirectory() as root:
            self.assertEqual(load_pbp(root,1,90)['status'],'NOT_AVAILABLE');self.assertFalse(list(Path(root).iterdir()))
            f=Path(root)/'processed/1/90/pbp.csv';f.parent.mkdir(parents=True);f.write_bytes(payload([]))
            self.assertEqual(load_pbp(root,1,90)['status'],'EMPTY')
            f.write_bytes(payload([row()]));r=load_pbp(root,1,90)
            self.assertEqual(r['status'],'PROCESSED_SOURCE');self.assertEqual(len(r['sha256']),64);self.assertEqual(len(r['rows']),1)
    def test_limits_and_malformed(self):
        with patch('dashboard.services.game_pbp.MAX_TABLE_ROWS',1):
            with self.assertRaises(QueryInputError):parse_pbp(payload([row(),row(event_index=2)]),1,90)
        for data in (b'',b'game_id,game_id\n1,2',b'\xff',payload([row()])+b'1,90\n'):
            with self.assertRaises(QueryInputError):parse_pbp(data,1,90)
        with TemporaryDirectory() as root:
            f=Path(root)/'processed/1/90/pbp.csv';f.parent.mkdir(parents=True);f.write_bytes(payload([row()]))
            with patch('dashboard.services.game_pbp.MAX_BYTES',5):
                with self.assertRaises(QueryInputError):load_pbp(root,1,90)
    def test_gate_and_invalid_ids(self):
        for ids in ((True,90),(1,0),('../1',90)):
            with self.assertRaises(QueryInputError):load_pbp('.',*ids)
        with _GATE:
            with self.assertRaises(QueryBusy):load_pbp('.',1,90,wait_seconds=0)
    def test_changed_file(self):
        with TemporaryDirectory() as root:
            f=Path(root)/'processed/1/90/pbp.csv';f.parent.mkdir(parents=True);f.write_bytes(payload([row()]))
            with patch('dashboard.services.game_pbp._sig',side_effect=[(1,1,1,1,1),(1,1,1,2,1)]):
                with self.assertRaisesRegex(QueryInputError,'changed'):load_pbp(root,1,90)

@unittest.skipUnless(importlib.util.find_spec('dash') and importlib.util.find_spec('dash_ag_grid'),'Dash and AG Grid required')
class PbpUI(unittest.TestCase):
    def test_render_and_registration(self):
        from dashboard.app import create_app
        from dashboard.components.catalog_browser import detail_view
        from dashboard.components.game_pbp import render_pbp
        from dashboard.services.entity_catalog import EntityCatalog
        from tests.test_dashboard_entity_catalog import fixture
        with TemporaryDirectory() as root:
            c=EntityCatalog(root);c.path.parent.mkdir(parents=True);c.path.write_text(json.dumps(fixture()),encoding='utf-8')
            self.assertIn('Play-by-play explorer',str(detail_view(c,('games',(1,90)))))
            self.assertTrue(any('game-pbp-content' in k for k in create_app().callback_map))
            f=Path(root)/'processed/1/90/pbp.csv';f.parent.mkdir(parents=True);f.write_bytes(payload([row()]))
            rendered=str(render_pbp(load_pbp(root,1,90),1,90,c));self.assertIn('profile-grid-table',rendered);self.assertIn('Shot, test',rendered)
