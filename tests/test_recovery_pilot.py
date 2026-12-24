import json
import re
import unittest
from types import SimpleNamespace
from scripts.recovery.recovery import clean_code,candidates,replace_nan,extract,inspect

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.row=dict(competition_id='1',game_id='2',team_a_code='DŞT',team_b_code='D.K.',team_a_score='80',team_b_score='70',error='_NotFoundShell: www.fiba.basketball/en/history/112-family/1/games/2-DŞT-D.K.: shell')
        self.raw={'game':{'gameId':2,'competition':{'competitionId':1},'statusCode':'VALID','teamAScore':80,'teamBScore':70,'isLive':False},'playByPlay':{'items':{'1':{'items':[{'ac':'P3'}]}}}}
    def test_normalization(self):
        self.assertEqual(clean_code('DŞT'),'DST');self.assertEqual(clean_code('D.K.'),'DK')
    def test_routes(self):
        urls=candidates(self.row,[]);self.assertTrue(urls[0].endswith('/2-DST-DK'));self.assertTrue(any(u.endswith('/2-DK-DST') for u in urls))
    def test_route_priority(self):
        urls=candidates(self.row,[{'competition_id':'1','base_url':'https://www.fiba.basketball/en/events/official'}]);self.assertIn('/events/official/',urls[0])
    def test_reject_host(self):
        with self.assertRaises(ValueError):candidates(self.row,[{'competition_id':'1','base_url':'https://example.com'}])
    def test_nan_only(self):
        paths=[];self.assertEqual(replace_nan({'x':['$NaN','$$NaN','$abc:props:game','x$NaN']},paths),{'x':[None,'$$NaN','$abc:props:game','x$NaN']});self.assertEqual(paths,['/x/0'])
    def test_pbp_without_box(self):
        r=inspect(self.raw,self.row);self.assertEqual(r['status'],'PBP_PRESENT');self.assertFalse(r['has_box'])
    def test_header_only(self):
        self.raw.pop('playByPlay');self.assertEqual(inspect(self.raw,self.row)['status'],'NO_PBP_FIELD')
    def test_wrong_game(self):
        self.raw['game']['gameId']=3
        with self.assertRaises(ValueError):inspect(self.raw,self.row)
    def test_wrong_score(self):
        self.raw['game']['teamAScore']=81
        with self.assertRaises(ValueError):inspect(self.raw,self.row)
    def test_live(self):
        self.raw['game']['isLive']=True
        with self.assertRaises(ValueError):inspect(self.raw,self.row)
    def test_wrong_box_id(self):
        self.raw['gameDetails']={'id':3}
        with self.assertRaises(ValueError):inspect(self.raw,self.row)
    def test_extract(self):
        self.raw['game']['value']='$NaN'
        rt=SimpleNamespace(_ANCHORS={'game':re.compile(r'"game":(?=\{"gameId":)'), 'playByPlay':re.compile(r'"playByPlay":(?=\{"items":)')},_PAGE_KEYS=['game','playByPlay'],_resolve=lambda obj,roots:obj,_scrub=lambda obj:obj)
        raw,paths=extract(rt,json.dumps(self.raw,separators=(',',':')),2,'test');self.assertIsNone(raw['game']['value']);self.assertEqual(paths,['/game/value'])
