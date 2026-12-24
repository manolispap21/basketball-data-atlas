import contextlib
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from analytics.materialization import benchmark as b
from analytics.materialization.fingerprints import engine_identity, FileDigests
from analytics.materialization.planner import state_path
from analytics.materialization.state import State


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.data=self.root/'data'

    def write(self,path,contents):
        p=self.data/path; p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(contents,encoding='utf-8'); return p

    def schedule(self,comp):
        self.write(f'metadata/{comp}/schedule.csv','game_id,status_code\n10,VALID\n11,CLOS\n12,INIT\n')

    def snapshot(self,comp,rows=10):
        m=dict(competition_id=comp,schema_version='1.0',format='parquet',game_ids=[10],status_counts={'REVIEW':1},tables={'possessions':{'rows':rows},'stints':{'rows':rows}})
        self.write(str(b.SNAPSHOT/str(comp)/'manifest.json'),json.dumps(m))

    def test_inventory_and_readonly(self):
        for c in range(1,6): self.schedule(c)
        self.write('processed/1/10/box_teams.csv','a\n'); self.write('processed/1/10/box_players.csv','a\n')
        self.write('processed/1/12/box_players.csv','a\n'); self.snapshot(2); self.snapshot(3,0)
        self.write('metadata/5/schedule.csv','invalid\n')
        rows={r['competition_id']:r for r in b.inventory(self.data)}
        self.assertEqual([rows[c]['stratum'] for c in range(1,6)],['BOX_WITHOUT_SNAPSHOT','EVENT_SNAPSHOT','EMPTY_EVENT_SNAPSHOT','NO_BOX_OR_SNAPSHOT','INVALID'])
        self.assertEqual(rows[1]['paired_box_files'],1); self.assertEqual(rows[1]['box_player_files'],1)
        self.assertFalse(state_path(self.data).exists())

    def test_selection_and_prior_attempt(self):
        for c in range(1,13): self.schedule(c); self.snapshot(c,c)
        with State(state_path(self.data)) as db: db.start(1,'teams_box','hash')
        rows=b.inventory(self.data); selected=b.select(rows)
        self.assertEqual(len(selected),4)
        self.assertEqual(selected,b.select(list(reversed(rows))))
        self.assertNotIn(1,[r['competition_id'] for r in selected])

    def test_explicit_and_saved_plan(self):
        self.schedule(1); self.schedule(2)
        obj=b.make_plan(self.data,[2,1]); path=self.root/'plan.json'; b.write_json(path,obj)
        self.assertEqual(b.load_plan(path)[1],[2,1])
        for ids in ([1,1],[9],[],[True]):
            with self.assertRaises(ValueError): b.make_plan(self.data,ids)
        obj['pilots']*=5; b.write_json(path,obj)
        with self.assertRaises(ValueError): b.load_plan(path)

    def test_parse(self):
        rows=b.parse_jobs(['1 teams_box: COMPLETE | OK | 2.50s | 5 rows','1 lineups: UNAVAILABLE | NO DATA | 0.02s','2 teams_box: COMPLETE | OK | 1.0s','COMPETITION 1 | {}'],1)
        self.assertEqual(len(rows),2); self.assertEqual(rows[0]['rows'],5); self.assertIsNone(rows[1]['rows'])
        with self.assertRaises(ValueError): b.parse_jobs(['1 teams_box: COMPLETE | OK | 2.50s']*2,1)

    def test_run_reports_and_stops_on_missing_jobs(self):
        self.schedule(1); self.schedule(2)
        obj=b.make_plan(self.data,[1,2]); path=self.root/'plan.json'; b.write_json(path,obj)
        def child(command,log):
            Path(log).write_text('1 teams_box: COMPLETE | OK | 0.01s | 5 rows\n',encoding='utf-8')
            self.assertNotIn('--force',command); self.assertNotIn('--all',command)
            return dict(exit_code=1,wall_seconds=1,peak_process_rss_bytes=10,min_system_available_ram_bytes=100)
        with patch.object(b,'environment',return_value={'engine_identity':obj['engine_identity']}),patch.object(b,'run_child',side_effect=child) as mock,contextlib.redirect_stdout(io.StringIO()):
            report=b.run(self.data,path,self.root/'report')
        self.assertFalse(report['complete']); self.assertEqual(mock.call_count,1)
        self.assertEqual(json.loads((self.root/'report/benchmark.json').read_text(encoding='utf-8'))['results'][0]['job_counts'],{'COMPLETE':1})

    def test_child_process(self):
        try: import psutil
        except ImportError: self.skipTest('Optional benchmark dependency psutil')
        with contextlib.redirect_stdout(io.StringIO()):
            result=b.run_child([sys.executable,'-c','import time; print("hello",flush=True); time.sleep(.15)'],self.root/'log',interval=.03)
        self.assertEqual(result['exit_code'],0); self.assertIn('hello',(self.root/'log').read_text()); self.assertGreater(result['peak_process_rss_bytes'],0)

    def test_subpackage_excluded_from_engine_fingerprint(self):
        p=self.root/'analytics'; (p/'materialization').mkdir(parents=True)
        (p/'materialization'/'executor.py').write_text('x=1')
        before=engine_identity(FileDigests(),p)
        (p/'materialization'/'benchmark').mkdir(); (p/'materialization'/'benchmark'/'__init__.py').write_text('x=2')
        self.assertEqual(before,engine_identity(FileDigests(),p))

    def test_child_process_tree_includes_allocating_grandchild(self):
        try: import psutil
        except ImportError: self.skipTest('Optional benchmark dependency psutil')
        leaf = 'import time; x=bytearray(64*1024*1024); print(len(x),flush=True); time.sleep(.8)'
        parent = 'import subprocess,sys; subprocess.check_call([sys.executable,"-c",'+repr(leaf)+'])'
        with contextlib.redirect_stdout(io.StringIO()):
            result=b.run_child([sys.executable,'-c',parent],self.root/'tree.log',interval=.03)
        self.assertEqual(result['exit_code'],0)
        self.assertEqual(result['memory_measurement'],'PROCESS_TREE_V2')
        self.assertGreaterEqual(result['max_sampled_processes'],2)
        self.assertGreaterEqual(result['peak_process_tree_rss_bytes'],64*1024*1024)
        self.assertGreaterEqual(result['peak_single_process_rss_bytes'],64*1024*1024)
        self.assertGreater(result['memory_samples'],0)
