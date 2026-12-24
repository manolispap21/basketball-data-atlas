import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import pandas as pd
from analytics.rapm_inventory import candidate_ids, dates, inspect, inventory, load_schedule, metadata


class RAPMInventoryTests(unittest.TestCase):
    def frames(self):
        s = pd.DataFrame({'game_id':[1,2,3,4], 'status_code':['VALID','CLOS','VALID','INIT'],
                          'game_play_by_play_status_code':['VALID']*4})
        gm = pd.DataFrame({'game_id':[1,2,3,4], 'status':['REVIEW']*4,
                           'stints':[10]*4, 'possessions':[100]*4, 'lineup_status':['VERIFIED_EXACT']*4,
                           'possession_status':['REVIEW']*4})
        lg = pd.DataFrame({'game_id':[1,2,3,4], 'status':['VERIFIED_EXACT']*4, 'game_seconds':[2400]*4})
        lt = pd.DataFrame([{'game_id':g,'team_side':side,'status':'VERIFIED_EXACT',
                           'minutes_reference_valid':True,'pm_reference_valid':True,
                           'residual_seconds_violations':0,'residual_pm_violations':0,'game_seconds':2400}
                           for g in range(1,5) for side in ('A','B')])
        pg = pd.DataFrame({'game_id':[1,2,3,4], 'status':['REVIEW']*4, 'reference_review':[False,False,True,False]})
        return s, gm, lg, lt, pg

    def test_completed_and_reference_review(self):
        self.assertEqual(candidate_ids(*self.frames()),{1,2})

    def test_both_lineup_references_required(self):
        s,gm,lg,lt,pg=self.frames()
        lt.loc[(lt.game_id==1)&(lt.team_side=='B'),'pm_reference_valid']=False
        self.assertEqual(candidate_ids(s,gm,lg,lt,pg),{2})
        lt=lt[~((lt.game_id==2)&(lt.team_side=='B'))]
        self.assertEqual(candidate_ids(s,gm,lg,lt,pg),set())

    def test_snapshot_statuses_and_pbp(self):
        s,gm,lg,lt,pg=self.frames()
        gm.loc[gm.game_id==1,'status']='POSSESSION_ONLY'
        s.loc[s.game_id==2,'game_play_by_play_status_code']='EMPTY'
        self.assertEqual(candidate_ids(s,gm,lg,lt,pg),set())

    def test_cohort_metadata_not_guessed(self):
        s=pd.DataFrame({'competition_gender':['Men','Women'], 'competition_age_category':['Senior']*2,
                        'competition_competition_type':['National Teams']*2,'competition_discipline':['Basketball']*2})
        m=metadata(s)
        self.assertFalse(m['cohort_metadata_complete'])
        self.assertEqual(json.loads(m['gender_conflicting_values']),['Men','Women'])
        s['competition_gender']='Men'
        self.assertTrue(metadata(s)['cohort_metadata_complete'])

    def test_dates(self):
        s=pd.DataFrame({'game_date_time_utc':['2025-01-03T00:00:00',None,'not a date'],
                        'game_date_time':['2025-01-02T22:00:00','2025-02-01',None]})
        d,f=dates(s)
        self.assertEqual(d.iloc[:2].tolist(),['2025-01-03','2025-02-01'])
        self.assertTrue(pd.isna(d.iloc[2]))
        self.assertEqual(f.tolist(),[False,True,False])

    def test_missing_and_invalid_snapshots_visible(self):
        with TemporaryDirectory() as tmp:
            data=Path(tmp); s=data/'metadata'/'1'/'schedule.csv';s.parent.mkdir(parents=True)
            pd.DataFrame({'game_id':[1],'competition_competition_id':[1],'status_code':['VALID'],
                          'game_play_by_play_status_code':['VALID']}).to_csv(s,index=False)
            self.assertEqual(inspect(data,1)['inventory_status'],'NO_SNAPSHOT')
            root=data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/'2'
            root.mkdir(parents=True)
            df=inventory(data)
            self.assertEqual(set(df.inventory_status),{'NO_SNAPSHOT','UNAVAILABLE'})
            self.assertEqual(len(df),2)


if __name__=='__main__':
    unittest.main()
