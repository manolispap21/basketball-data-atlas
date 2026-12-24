import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import pandas as pd
from analytics.scouting_profile import (radar_rows, radar_svg, player_rows, multi_rapm, optional_sections, read_table, run, records)
from test_player_similarity import bundle, p, publish

class TestScoutingProfile(unittest.TestCase):
    def test_complete_radar(self):
        _,_,r=bundle(1,[p(1,rank=0)])
        a=radar_rows(r,1,'COMPETITION');self.assertEqual(len(a),13)
        svg=radar_svg(a[a.chart.eq('role')],'Role');self.assertIn('complete-profile',svg);self.assertEqual(svg.count('observed-point'),6)
    def test_missing_radar_is_not_zero(self):
        _,_,r=bundle(1,[p(1,missing=('estimated_usg_pct',))]);a=radar_rows(r,1,'COMPETITION')
        self.assertIsNone(records(a)[0]['percentile']);svg=radar_svg(a[a.chart.eq('role')],'Role');self.assertNotIn('complete-profile',svg);self.assertIn('N/A',svg);self.assertEqual(svg.count('observed-point'),5)
    def test_bad_radar_duplicate(self):
        _,_,r=bundle(1,[p(1)]);r=pd.concat([r,r]);
        with self.assertRaisesRegex(ValueError,'MISSING_RADAR_METRIC'):radar_rows(r,1,'COMPETITION')
    def test_selectors(self):
        df=pd.DataFrame({'kind':['SHOOTER','ONOFF','SHOOTER'],'direction':['OFF','OFF','DEF'],'group':['1','1','1']})
        self.assertEqual(len(player_rows(df,'shot',1)),1)
        self.assertEqual(len(player_rows(pd.DataFrame({'passer_id':[1,3,4],'receiver_id':[2,1,5]}),'edge',1)),2)
        self.assertEqual(len(player_rows(pd.DataFrame({'kind':['player','lineup'],'group':['1','1']}),'clutch',1)),1)
        self.assertEqual(len(player_rows(pd.DataFrame({'players':['[1,2]','[11,2]']}),'lineup',1)),1)
    def test_optional_missing_and_diagnostic(self):
        with TemporaryDirectory() as d:
            data=Path(d);m,_,_=bundle(1,[p(1)]);s=optional_sections(data,1,1,m);self.assertTrue(all(v['status']=='NOT_PUBLISHED' for v in s.values()))
            root=data/'analytics/onoff/full/csv/competitions/1';root.mkdir(parents=True)
            n='onoff_competition_stats';df=pd.DataFrame({'competition_id':[1,1,1],'player_id':[1,1,2],'organisation_id':[4,5,4]});df.to_csv(root/(n+'.csv'),index=False)
            (root/'manifest.json').write_text(json.dumps(dict(schema_version='1.0',competition_id=1,analytics_type='onoff',box_only=False,reconstruction_source='csv_diagnostic',tables={n:{'files':[n+'.csv'],'rows':3}})))
            self.assertEqual(optional_sections(data,1,1,m)[n]['status'],'DIAGNOSTIC_SOURCE_NOT_ENABLED')
            a=optional_sections(data,1,1,m,True)[n];self.assertEqual(len(a['rows']),2);self.assertTrue(a['diagnostic'])
    def test_invalid_table_row_count(self):
        with TemporaryDirectory() as d:
            root=Path(d);(root/'x.csv').write_text('player_id\n1\n');
            with self.assertRaisesRegex(ValueError,'ROW_COUNT_MISMATCH'):read_table(root,{'tables':{'x':{'file':'x.csv','rows':2}}},'x')
    def test_multi_cohort_gate(self):
        with TemporaryDirectory() as d:
            root=Path(d);m,_,_=bundle(1,[p(1)]);meta=m['competition_metadata'];cohort={k:meta[k] for k in ('gender','age','type','discipline','official')}
            (root/'manifest.json').write_text(json.dumps(dict(schema_version='1.0',selection='FROZEN_VALIDATION_ONLY',cohort=cohort,as_of_exclusive='2026-12-02',primary_window='2Y',rows={'final_player_ratings':2})))
            pd.DataFrame({'player_id':[1,2],'window':['2Y','2Y'],'as_of_exclusive':['2026-12-02']*2,'rapm_net':[2,3]}).to_csv(root/'final_player_ratings.csv',index=False)
            self.assertEqual(multi_rapm(root,1,{**meta,'gender':'Women'})['status'],'INCOMPATIBLE_COHORT')
            self.assertEqual(multi_rapm(root,1,meta)['rows'][0]['rapm_net'],2)
    def test_full_report_and_position_scope(self):
        with TemporaryDirectory() as d:
            data=Path(d);root=data/'analytics/scouting/csv/competitions';m,a,r=bundle(1,[p(1),p(2,70)])
            a.loc[a.player_id.eq(1),'first_name']='<script>'
            r=pd.concat([r,r.assign(scope='POSITION_FAMILY',percentile=10)],ignore_index=True);publish(root,1,(m,a,r))
            report=run(data,1,1,'POSITION_FAMILY');self.assertEqual(report['radar'][0]['percentile'],10);self.assertEqual(report['sections']['similarity_role']['rows'][0]['similarity_score'],80)
            out=data/'analytics/scouting_profiles/players/1/1/position_family';self.assertTrue((out/'manifest.json').exists());self.assertNotIn('<script>',(out/'scouting_profile.html').read_text());self.assertEqual(len(json.loads((out/'scouting_profile.json').read_text())['radar']),13)
    def test_ineligible_player_still_reported(self):
        with TemporaryDirectory() as d:
            data=Path(d);publish(data/'analytics/scouting/csv/competitions',1,bundle(1,[p(1,base='LOW_GAMES'),p(2)]));report=run(data,1,1)
            self.assertEqual(report['sections']['similarity_role']['status'],'TARGET_INELIGIBLE');self.assertTrue(all(x['percentile'] is None for x in report['radar']))

if __name__=='__main__':unittest.main()
