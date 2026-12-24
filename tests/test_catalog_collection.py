import tempfile
import unittest
from pathlib import Path
import pandas as pd
from scripts.collection.collect_catalog_games import build_plan, open_state, read_state, save_result, process_one

class CollectionTests(unittest.TestCase):
    def fixtures(self):
        games=pd.DataFrame({'competition_id':[1,1,2,3], 'game_id':[11,12,21,31], 'game_date_time_utc':['2012-01-01','2012-01-02','2016-01-01','2018-01-01'], 'game_play_by_play_status_code':['EMPTY','EMPTY','EMPTY','VALID']})
        comps=pd.DataFrame({'competition_id':[1,2,3],'family':['x']*3,'scope':['core']*3,'season':[2012,2016,2018],'gender':['Men']*3})
        probes=pd.DataFrame({'competition_id':[1,1,2],'game_id':[11,12,21],'probe_status':['PBP_PRESENT','PBP_EMPTY','FETCH_ERROR'],'raw_events':[500,0,None],'error':['','','test']})
        return games,comps,probes
    def test_selection(self):
        p=build_plan(*self.fixtures()).set_index('game_id')
        self.assertEqual(p[p.selected].index.tolist(),[11,12,31]); self.assertEqual(p.loc[12,'initial_status'],'PBP_EMPTY')
    def test_duplicate_rejected(self):
        g,c,p=self.fixtures()
        with self.assertRaises(ValueError):build_plan(pd.concat([g,g]),c,p)
    def test_resume_and_changed_plan(self):
        p=build_plan(*self.fixtures());p=p[p.selected]
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'db.sqlite3'; db=open_state(path,p);save_result(db,1,11,'COLLECTED',{'test':1});db.close()
            db=open_state(path,p);self.assertEqual(read_state(db)[11],('COLLECTED',1,{'test':1}));db.close()
            with self.assertRaises(ValueError):open_state(path,p.iloc[:-1])
    def test_empty_never_processed(self):
        def fail(*a):raise AssertionError('not called')
        result=process_one(1,11,lambda *a:'path',lambda p:{},lambda *a:None,lambda r:{'probe_status':'PBP_EMPTY'},fail,fail,Path('.'))
        self.assertEqual(result[0],'PBP_EMPTY')
    def test_fetch_error_distinct(self):
        def fail(*a):raise ValueError('fetch')
        result=process_one(1,11,fail,None,None,None,None,None,Path('.'))
        self.assertEqual(result[0],'FETCH_ERROR')
    def test_partial_score_review(self):
        tables={x:[1] for x in ['box_players','box_teams','pbp','period_scores']}
        checks=[{'check':'pbp_final_score','status':'FAIL'},{'check':'pbp_final_score','status':'PASS'}]
        status,detail=process_one(1,11,lambda *a:'path',lambda p:{},lambda *a:None,lambda r:{'probe_status':'PBP_PRESENT'},lambda *a:tables,lambda *a:checks,Path('.'))
        self.assertEqual(status,'COLLECTED_REVIEW');self.assertFalse(detail['score_checks_pass'])
if __name__=='__main__':unittest.main()
