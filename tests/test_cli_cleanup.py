import contextlib
import io
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import main
from scripts.recovery import recovery, recover_failed_games, recover_recent_games


class MainCliTests(unittest.TestCase):
    def test_strict_default(self):
        with patch.object(sys, 'argv', ['main.py', 'reconstruct', '42']), \
                patch('reconstruction.pipeline.run_batch', return_value=0) as run:
            self.assertEqual(main.main(), 0)
        run.assert_called_once_with(42, None, csv_only=False, allow_partial=False)

    def test_partial_and_csv_forwarded(self):
        with patch.object(sys, 'argv', ['main.py', 'reconstruct', '42', '--game', '7', '--allow-partial', '--csv-only']), \
                patch('reconstruction.pipeline.run_batch', return_value=1) as run:
            self.assertEqual(main.main(), 1)
        run.assert_called_once_with(42, 7, csv_only=True, allow_partial=True)


class RecoveryCliTests(unittest.TestCase):
    def check_profile(self, entry, plan, limit, max_urls):
        argv = ['--output', 'unused']
        with patch.object(recovery, 'main') as common:
            entry.main(argv)
        common.assert_called_once_with(plan_name=plan, default_limit=limit,
                                       default_max_urls=max_urls, argv=argv)

    def test_failed_profile(self):
        self.check_profile(recover_failed_games, 'recovery_plan.csv', 30, 3)

    def test_recent_profile(self):
        self.check_profile(recover_recent_games, 'recovery_recent_plan.csv', 64, 1)

    def test_invalid_limit_rejected_before_runtime(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            recover_failed_games.main(['--output', 'unused', '--limit', '0'])
        self.assertEqual(exc.exception.code, 2)

    def test_invalid_max_urls_rejected_before_runtime(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            recover_recent_games.main(['--output', 'unused', '--max-urls', '9'])
        self.assertEqual(exc.exception.code, 2)

    def test_source_only_recovery_reports_missing_local_plan(self):
        error=FileNotFoundError(2, 'No such file', 'recovery_plan.csv')
        with TemporaryDirectory() as tmp, \
                patch.object(recovery, 'read', side_effect=error), \
                contextlib.redirect_stderr(io.StringIO()) as stderr, \
                self.assertRaises(SystemExit) as exc:
            recover_failed_games.main(['--output', tmp])
        self.assertEqual(exc.exception.code, 2)
        self.assertIn('Missing local recovery input', stderr.getvalue())

    def test_profiles_read_correct_plans_and_publish_empty_report(self):
        rt = SimpleNamespace(**{name: None for name in (
            '_fetch_page', '_ANCHORS', '_PAGE_KEYS', '_resolve', '_scrub',
            '_page_url', '_rt')})
        modules = {'sportsdataverse.basketball.fiba_hub': SimpleNamespace(fiba_runtime=rt)}
        for entry, plan in ((recover_failed_games, 'recovery_plan.csv'),
                            (recover_recent_games, 'recovery_recent_plan.csv')):
            with self.subTest(plan=plan), TemporaryDirectory() as tmp, \
                    patch.dict(sys.modules, modules), \
                    patch('importlib.metadata.version', return_value='test'), \
                    patch.object(recovery, 'read', return_value=[]) as read, \
                    contextlib.redirect_stdout(io.StringIO()):
                entry.main(['--output', tmp])
                self.assertEqual([call.args[0].name for call in read.call_args_list],
                                 [plan, 'recovery_routes.csv'])
                self.assertTrue((Path(tmp) / 'recovery_report.csv').is_file())
                self.assertFalse((Path(tmp) / 'raw').exists())
