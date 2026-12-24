import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import pandas as pd
from tests.test_substitutions import events
from tests.test_lineups import box, event
from tests.test_reconstruction_pipeline import fixture, write_fixture
from reconstruction.substitutions import normalize_substitutions, SubstitutionError
from reconstruction.lineups import reconstruct_lineups
from reconstruction.pipeline import build_snapshot, run_batch, publish_snapshot

class PartialReconstructionTests(unittest.TestCase):
    def test_interleaved(self):
        p=events([event('SUBST','A',1,d='OUT',c=300),event('SUBST','B',11,d='OUT',c=300),event('SUBST','A',6,d='IN',c=300),event('SUBST','B',16,d='IN',c=300),event('P2','A',6,c=300)])
        t=normalize_substitutions(p)
        self.assertEqual([x.source_event_indices for x in t],[(1,3),(2,4)])
        _,f=reconstruct_lineups(p,box())
        self.assertEqual(f.iloc[-1].lineup_a_before,(2,3,4,5,6))
        self.assertEqual(f.iloc[-1].lineup_b_before,(12,13,14,15,16))
    def test_cross_team_paired(self):
        p=events([event('SUBST','A',1,d='OUT',c=300),event('SUBST','B',16,11,'IN',c=300),event('SUBST','A',6,d='IN',c=300)])
        self.assertEqual([x.source_event_indices for x in normalize_substitutions(p)],[(1,3),(2,)])
    def test_missing_other_side_not_invented(self):
        p=events([event('SUBST','A',1,d='OUT',c=300),event('SUBST','B',11,d='OUT',c=300),event('SUBST','A',6,d='IN',c=300)])
        with self.assertRaises(SubstitutionError):normalize_substitutions(p)
    def test_no_cross_clock_or_live_event(self):
        for middle in [event('SUBST','B',16,11,'IN',c=299),event('FT','B',11,c=300)]:
            p=events([event('SUBST','A',1,d='OUT',c=300),middle,event('SUBST','A',6,d='IN',c=300)])
            with self.assertRaises(SubstitutionError):normalize_substitutions(p)
    def test_mixed_snapshot(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);write_fixture(root)
            # Missing input is quarantined, not confused with an empty game.
            (root/'raw'/'2'/'99').mkdir();(root/'raw'/'2'/'99'/'raw.json').write_text('{}')
            opts=dict(csv_only=True,processed_root=root/'processed',raw_root=root/'raw',output_root=root/'output')
            self.assertEqual(run_batch(2,allow_partial=True,**opts),0)
            target=root/'output'/'partial'/'csv'/'competitions'/'2'
            m=json.loads((target/'manifest.json').read_text())
            self.assertEqual(m['excluded_game_ids'],[99]);self.assertEqual(m['game_ids'],[1,99])
            self.assertEqual(set(pd.read_csv(target/'stints.csv').game_id),{1})
            self.assertFalse((root/'output'/'csv'/'competitions'/'2'/'manifest.json').exists())
    def test_lineup_validation_failure_possession_only(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);d=write_fixture(root)
            p,b,t,q,m=fixture();b.loc[b.player_id.eq(1),'plus_minus']=1;b.loc[b.player_id.eq(2),'plus_minus']=-1
            b.to_csv(d/'box_players.csv',index=False)
            tables=build_snapshot(2,[1],root/'processed',root/'raw',allow_partial=True)
            self.assertEqual(tables['game_manifest'].status.tolist(),['POSSESSION_ONLY'])
            self.assertEqual(tables['game_manifest'].lineup_status.tolist(),['FAIL'])
            self.assertFalse(tables['possessions'].empty)
            self.assertTrue(tables['stints'].empty)
            self.assertTrue(tables['possession_stints'].empty)
            self.assertEqual(publish_snapshot(tables,root/'out','csv',2,'test',allow_partial=True)['possession_only_game_ids'],[1])
    def test_unbalanced_substitution_possession_only(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);d=write_fixture(root)
            p=pd.read_csv(d/'pbp.csv'); i=p.index[p.action_code.eq('SUBST')][0] if p.action_code.eq('SUBST').any() else p.index[p.action_code.eq('STARTP')][0]
            p.loc[i,['action_code','team_side','player_id','player2_id','sub_direction']]=['SUBST','A',1,None,'OUT']
            p.to_csv(d/'pbp.csv',index=False)
            tables=build_snapshot(2,[1],root/'processed',root/'raw',allow_partial=True)
            self.assertEqual(tables['game_manifest'].status.tolist(),['POSSESSION_ONLY'])
            self.assertEqual(tables['game_manifest'].lineup_status.tolist(),['ERROR'])
            self.assertFalse(tables['possessions'].empty);self.assertTrue(tables['event_lineups'].empty)
    def test_rejected_rows_cannot_leak(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);write_fixture(root)
            tables=build_snapshot(2,[1],root/'processed',root/'raw')
            tables['game_manifest'].loc[0,'status']='ERROR'
            with self.assertRaisesRegex(ValueError,'Rejected game in'):
                publish_snapshot(tables,root/'out','csv',2,'test',allow_partial=True)
    def test_possession_failure_not_published(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);d=write_fixture(root)
            p=pd.read_csv(d/'pbp.csv');p.loc[0,'running_score_a']=100
            p.to_csv(d/'pbp.csv',index=False)
            tables=build_snapshot(2,[1],root/'processed',root/'raw',allow_partial=True)
            self.assertIn(tables['game_manifest'].status.iloc[0],['ERROR','FAIL'])
            self.assertTrue(tables['possessions'].empty)

if __name__=='__main__':unittest.main()
