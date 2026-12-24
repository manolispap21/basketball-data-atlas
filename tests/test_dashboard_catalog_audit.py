import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

from scripts.audits.audit_dashboard_catalog import inventory, main, CATALOG_REL


def row(cid, status, columns, rows, **kwargs):
    return dict(competition_id=cid, job='teams_box', table='team_game_stats',
                diagnostic=False, availability=status, columns=columns, rows=rows, **kwargs)


def catalog(rows=()):
    return dict(schema_version=1, scope='ALL', created_utc='2026-01-01T00:00:00+00:00',
                competitions=[{'competition_id':i} for i in (1,2,3)], tables=list(rows))


class DashboardCatalogAuditTests(unittest.TestCase):
    def test_inventory_and_schema_coverage(self):
        report = inventory(catalog([row(1,'AVAILABLE',['a','b'],5),
                                    row(2,'EMPTY',['a','c'],0),
                                    row(3,'PREVIOUS_ONLY',['legacy'],20)]))
        self.assertEqual(report['competition_table_contracts'],113)
        self.assertEqual(report['diagnostic_contracts'],16)
        entry = next(t for t in report['tables'] if t['job']=='teams_box' and t['table']=='team_game_stats')
        self.assertEqual(entry['common_live_columns'],['a'])
        self.assertEqual(entry['union_live_columns'],['a','b','c'])
        self.assertEqual(entry['common_nonempty_columns'],['a','b'])
        self.assertEqual(entry['catalog_live_rows'],5)
        self.assertEqual(entry['availability']['PREVIOUS_ONLY'],1)
        self.assertEqual(report['missing_catalog_entries'], 3*113-3)

    def test_empty_snapshot(self):
        c=catalog(); c['competitions']=[]
        r=inventory(c)
        self.assertEqual(r['missing_catalog_entries'],0)
        self.assertTrue(all(not t['live_schema_variants'] for t in r['tables']))

    def test_invalid_entries(self):
        good=row(1,'AVAILABLE',['a'],1)
        for rows in ([good,good], [row(4,'AVAILABLE',['a'],1)],
                     [row(1,'AVAILABLE',None,1)], [row(1,'AVAILABLE',['a','a'],1)],
                     [row(1,'AVAILABLE',['a'],-1)], [dict(good, diagnostic=True)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                inventory(catalog(rows))

    def test_cli_writes_only_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); data=root/'data'; path=data/CATALOG_REL
            path.parent.mkdir(parents=True); before=json.dumps(catalog())
            path.write_text(before,encoding='utf-8'); out=root/'reports'/'audit.json'
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['--data-dir',str(data),'--output',str(out)]),0)
            self.assertEqual(path.read_text(encoding='utf-8'),before)
            self.assertEqual(json.loads(out.read_text())['publication_verification'],'NOT_PERFORMED')
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                main(['--data-dir',str(data),'--output',str(path)])
            self.assertEqual(exc.exception.code,1)
            self.assertEqual(path.read_text(encoding='utf-8'),before)

    def test_missing_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'audit.json'
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                main(['--data-dir',tmp,'--output',str(out)])
            self.assertEqual(exc.exception.code,1)
            self.assertFalse(out.exists())
