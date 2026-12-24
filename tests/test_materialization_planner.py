import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from analytics.materialization.fingerprints import FileDigests
from analytics.materialization.planner import build_plan, state_path
from analytics.materialization.state import State
from analytics.materialization.registry import REGISTRY


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.schedule(1)

    def write(self, name, text):
        p = self.data/name; p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8'); return p

    def schedule(self, comp):
        self.write(f'metadata/{comp}/schedule.csv', 'game_id,status_code\n10,VALID\n11,INIT\n')
        self.write(f'processed/{comp}/10/box_teams.csv', 'team\nA\n')
        self.write(f'processed/{comp}/10/period_scores.csv', 'points\n1\n')
        self.write(f'processed/{comp}/10/box_players.csv', 'player\n1\n')

    def get(self, keys=('teams_box',), **kw):
        return build_plan(self.data, [1], keys, **kw)

    def complete(self, task):
        receipt = self.write('receipt.json', '{}')
        with State(state_path(self.data)) as s:
            token = s.start(task.competition_id, task.job, task.fingerprint)
            s.finish(task.competition_id, task.job, token, 'COMPLETE', receipt_path=receipt,
                     receipt_sha256=FileDigests().file(receipt))
        return receipt

    def test_default_and_readonly(self):
        rows = build_plan(self.data)
        self.assertEqual(len(rows), 16)
        self.assertFalse(state_path(self.data).exists())
        self.assertEqual({r.status for r in rows}, {'PENDING', 'UNAVAILABLE', 'BLOCKED'})
        self.assertTrue(all(r.completed_games==1 for r in rows))

    def test_dependency_order_and_scope(self):
        self.assertEqual([x.job for x in self.get(('scouting',))], ['teams_box','players_box','scouting'])
        for key in ('rapm_final','scouting_profile'):
            with self.assertRaises(ValueError): self.get((key,))

    def test_incremental_and_receipt(self):
        task = self.get()[0]; receipt = self.complete(task)
        self.assertEqual(self.get()[0].status, 'UP_TO_DATE')
        self.assertEqual(self.get(force=True)[0].status, 'PENDING')
        receipt.unlink()
        self.assertEqual(self.get()[0].status, 'STALE')

    def test_dependency_fingerprint_and_isolation(self):
        self.schedule(2)
        before = build_plan(self.data, keys=('scouting',))
        self.write('processed/1/10/box_teams.csv', 'team\nB\n')
        after = build_plan(self.data, keys=('scouting',))
        for a,b in zip(before,after):
            self.assertEqual(a.fingerprint == b.fingerprint, a.competition_id == 2)

    def test_unrelated_and_future_inputs(self):
        before = self.get()[0].fingerprint
        self.write('processed/1/10/pbp.csv','event\n1\n')
        self.write('processed/1/11/box_teams.csv','team\nX\n')
        self.assertEqual(before, self.get()[0].fingerprint)
        self.write('metadata/1/schedule.csv','game_id,status_code\n10,VALID\n11,VALID\n')
        self.assertNotEqual(before, self.get()[0].fingerprint)

    def test_snapshot_identity_and_hash(self):
        base='analytics/reconstruction/partial/parquet/competitions/1/'
        tables={}
        for name in REGISTRY['teams'].snapshot:
            f=self.write(base+name+'.parquet','test')
            tables[name]={'file':f.name,'rows':1,'sha256':FileDigests().file(f)}
        self.write(base+'manifest.json',json.dumps({'competition_id':1,'schema_version':'1.0','game_ids':[10],'tables':tables}))
        self.assertEqual(self.get(('teams',))[0].status,'PENDING')
        self.write(base+'possessions.parquet','corrupt')
        self.assertEqual(self.get(('teams',))[0].status,'BLOCKED')
        self.assertEqual(self.get()[0].status,'PENDING')

    def test_invalid_schedule_and_missing_box(self):
        self.write('metadata/1/schedule.csv','game_id,status_code\n10,VALID\n10,CLOS\n')
        self.assertEqual(self.get()[0].status,'BLOCKED')
        self.schedule(1); (self.data/'processed/1/10/box_teams.csv').unlink()
        self.assertEqual(self.get()[0].status,'UNAVAILABLE')
        self.assertEqual(self.get(('players_box',))[-1].status,'BLOCKED')

    def test_attempt_recovery_preserves_good(self):
        task=self.get()[0]; self.complete(task)
        path=state_path(self.data)
        with State(path) as s:
            token=s.start(1,'teams_box',task.fingerprint)
            with self.assertRaises(ValueError): s.start(1,'teams_box','new')
        self.assertEqual(self.get()[0].status,'RUNNING')
        with State(path) as s:
            s.recover(1,'teams_box',token)
            self.assertEqual(s.get(1,'teams_box').good_fingerprint,task.fingerprint)
            with self.assertRaises(ValueError): s.finish(1,'teams_box',token,'FAILED')
        self.assertEqual(self.get()[0].status,'FAILED')

    def test_unavailable_cached_and_source_change(self):
        task=self.get()[0]
        with State(state_path(self.data)) as s:
            token=s.start(1,'teams_box',task.fingerprint)
            s.finish(1,'teams_box',token,'UNAVAILABLE',detail='NO_ELIGIBLE_ROWS')
        self.assertEqual(self.get()[0].status,'UNAVAILABLE')
        self.write('processed/1/10/box_teams.csv','team\nB\n')
        self.assertEqual(self.get()[0].status,'STALE')

    def test_engine_version_invalidation(self):
        task=self.get()[0]; self.complete(task)
        with patch('analytics.materialization.planner.engine_identity',return_value='new'):
            self.assertEqual(self.get()[0].status,'STALE')


if __name__=='__main__': unittest.main()
