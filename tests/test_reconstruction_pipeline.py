import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import pandas as pd

from tests.test_reconstruction_validation import fixture as lineup_fixture
from reconstruction.pipeline import (reconstruct_game, run_batch, discover_games,
    build_snapshot, publish_snapshot, sha256)
from reconstruction.snapshot_schema import canonical_table, TABLE_COLUMNS


def fixture():
    p,b,t,q,m=lineup_fixture()
    p['description']=None
    p['action_id']=[f'{i:05d}' for i in p.event_index]
    t['points']=t.score
    t['fg_attempted']=t.score//2
    t['fg_made']=t.fg_attempted
    for col in ('ft_attempted','ft_made','turnovers','reb_offensive'):
        t[col]=0
    for f in (t,q):
        f['competition_id']=2;f['game_id']=1
    m.update(gameId=1,competition={'competitionId':2})
    return p,b,t,q,m


def write_fixture(root, empty=False):
    p,b,t,q,m=fixture()
    d=root/'processed'/'2'/'1';d.mkdir(parents=True)
    r=root/'raw'/'2'/'1';r.mkdir(parents=True)
    for name,f in zip(('pbp','box_players','box_teams','period_scores'),(p.iloc[:0] if empty else p,b,t,q)):
        f.to_csv(d/f'{name}.csv',index=False)
    (r/'raw.json').write_text(json.dumps({'game':m}),encoding='utf-8')
    return d


class PipelineTests(unittest.TestCase):
    def test_in_memory(self):
        f,l,p=reconstruct_game(*fixture(),2,1)
        self.assertEqual(l,'VERIFIED_EXACT')
        self.assertEqual(p,'REVIEW')
        self.assertEqual(len(f['event_lineups']),len(f['event_stints']))
        self.assertEqual(f['stints'].duration_seconds.sum(),2400)
        self.assertEqual(f['possession_stints'].offense_points.sum(),80)
        self.assertEqual(len(f['lineup_periods']),8)
        for name,frame in f.items():
            canonical_table(name,frame)

    def test_empty_pbp(self):
        p,*rest=fixture();f,l,v=reconstruct_game(p.iloc[:0],*rest,2,1)
        self.assertEqual((l,v),('SKIP','SKIP'))
        self.assertEqual(set(f),{'lineup_game_quality','possession_game_quality'})

    def test_reference_failure(self):
        p,b,t,q,m=fixture();b.loc[b.player_id.eq(1),'plus_minus']=1;b.loc[b.player_id.eq(2),'plus_minus']=-1
        with self.assertRaisesRegex(ValueError,'Validation rejected'):
            reconstruct_game(p,b,t,q,m,2,1)

    def test_wrong_game(self):
        p,b,t,q,m=fixture();t['game_id']=99
        with self.assertRaisesRegex(ValueError,'game_id mismatch'):
            reconstruct_game(p,b,t,q,m,2,1)

    def test_schema_empty_and_sequences(self):
        f=canonical_table('event_lineups',pd.DataFrame({'lineup_a_before':[(1,2,3,4,5),None]}))
        self.assertEqual(json.loads(f.lineup_a_before.iloc[0]),[1,2,3,4,5]);self.assertTrue(pd.isna(f.lineup_a_before.iloc[1]))
        self.assertEqual(str(f.event_index.dtype),'Int64')
        self.assertEqual(list(f.columns),TABLE_COLUMNS['event_lineups'])
        self.assertEqual(canonical_table('event_lineups',pd.DataFrame()).dtypes.to_dict(),f.dtypes.to_dict())
        with self.assertRaises(ValueError):canonical_table('event_lineups',pd.DataFrame({'unknown':[1]}))

    def test_discovery_includes_unprocessed_raw(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);write_fixture(root)
            r=root/'raw'/'2'/'99';r.mkdir();(r/'raw.json').write_text('{}')
            self.assertEqual(discover_games(root/'processed',root/'raw'),[(2,1),(2,99)])
            self.assertEqual(discover_games(root/'processed',root/'raw',2,1),[(2,1)])

    def test_csv_manifest_and_single_scope(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);write_fixture(root)
            opts=dict(csv_only=True,processed_root=root/'processed',raw_root=root/'raw',output_root=root/'output')
            self.assertEqual(run_batch(2,**opts),0);target=root/'output'/'csv'/'competitions'/'2'
            manifest=json.loads((target/'manifest.json').read_text());before=sha256(target/'manifest.json')
            self.assertEqual(set(manifest['tables']),set(TABLE_COLUMNS));self.assertEqual(manifest['game_ids'],[1])
            self.assertEqual(manifest['tables']['stints']['sha256'],sha256(target/'stints.csv'))
            self.assertEqual(json.loads((target/'last_attempt.json').read_text())['manifest_sha256'],before)
            self.assertEqual(run_batch(2,1,**opts),0)
            self.assertEqual(before,sha256(target/'manifest.json'))
            self.assertTrue((root/'output'/'csv'/'games'/'2'/'1'/'manifest.json').exists())

    def test_failed_attempt_does_not_replace_snapshot(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);d=write_fixture(root)
            opts=dict(csv_only=True,processed_root=root/'processed',raw_root=root/'raw',output_root=root/'output')
            self.assertEqual(run_batch(2,**opts),0)
            target=root/'output'/'csv'/'competitions'/'2';before=sha256(target/'manifest.json')
            (d/'box_players.csv').unlink()
            self.assertEqual(run_batch(2,**opts),1)
            self.assertEqual(before,sha256(target/'manifest.json'))
            self.assertEqual(pd.read_csv(target/'last_attempt.csv').status.iloc[0],'ERROR')
            self.assertEqual(json.loads((target/'last_attempt.json').read_text())['status'],'FAILED')

    def test_all_skip_snapshot(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);write_fixture(root,empty=True)
            tables=build_snapshot(2,[1],root/'processed',root/'raw')
            self.assertEqual(tables['game_manifest'].status.tolist(),['SKIP'])
            self.assertTrue(tables['stints'].empty)
            self.assertEqual(list(tables['stints'].columns),TABLE_COLUMNS['stints'])

    @unittest.skipUnless(importlib.util.find_spec('pyarrow'),'PyArrow not installed')
    def test_parquet_roundtrip(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);write_fixture(root)
            tables=build_snapshot(2,[1],root/'processed',root/'raw')
            publish_snapshot(tables,root/'out','parquet',2,'test')
            for name,frame in tables.items():
                pd.testing.assert_frame_equal(frame,pd.read_parquet(root/'out'/f'{name}.parquet'),check_exact=True)

if __name__=='__main__':unittest.main()
