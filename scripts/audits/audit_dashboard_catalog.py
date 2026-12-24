"""Part 5.1A: metadata-only dashboard schema inventory (no data rows or writes to data/)."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from analytics.materialization.registry import REGISTRY, VERSION

ROOT = Path(__file__).resolve().parents[2]
CATALOG_REL = Path('materialized/catalog/global_catalog.json')
LIVE = {'AVAILABLE', 'EMPTY', 'DIAGNOSTIC'}


def inventory(catalog):
    if catalog.get('schema_version') != 1 or catalog.get('scope') != 'ALL':
        raise ValueError('Expected version 1 ALL catalog snapshot')
    expected = {(j.key, t): t in j.quality_tables for j in REGISTRY.values()
                if j.scope == 'competition' for t in j.outputs}
    ids = set()
    for c in catalog['competitions']:
        cid = c['competition_id']
        if type(cid) is not int or cid <= 0 or cid in ids:
            raise ValueError('Invalid/duplicate catalog competition ID')
        ids.add(cid)
    groups = defaultdict(list)
    seen = set()
    for row in catalog['tables']:
        key = row['job'], row['table']
        cid = row['competition_id']
        identity = cid, *key
        if type(cid) is not int or cid not in ids or key not in expected or identity in seen:
            raise ValueError('Unknown/duplicate catalog table identity')
        if row['diagnostic'] is not expected[key]:
            raise ValueError('Diagnostic contract mismatch')
        seen.add(identity)
        status = row['availability']
        if not isinstance(status, str) or not status:
            raise ValueError('Invalid availability')
        n, columns = row['rows'], row['columns']
        if n is not None and (type(n) is not int or n < 0):
            raise ValueError('Invalid row count')
        if columns is not None and (not isinstance(columns, list) or
                any(not isinstance(c, str) or not c for c in columns) or len(set(columns)) != len(columns)):
            raise ValueError('Invalid column list')
        if status in LIVE and (n is None or columns is None):
            raise ValueError('Live catalog table lacks metadata')
        groups[key].append((status, n, columns))
    tables = []
    for (job, table), diagnostic in expected.items():
        entries = groups[job, table]
        variants = Counter(tuple(cols) for status, n, cols in entries if status in LIVE)
        sets = [set(cols) for cols in variants]
        live_nonempty = [(n, cols) for status, n, cols in entries if status in LIVE and n > 0]
        live_nonempty_sets = [set(cols) for _, cols in live_nonempty]
        statuses = Counter(status for status, _, _ in entries)
        tables.append(dict(job=job, table=table, diagnostic=diagnostic,
            indexed_competitions=len(entries), missing_catalog_entries=len(ids)-len(entries),
            availability=dict(sorted(statuses.items())),
            catalog_live_rows=sum(n for status,n,_ in entries if status in LIVE),
            live_schema_variants=[dict(columns=list(cols), publications=count) for cols,count in sorted(variants.items())],
            common_live_columns=sorted(set.intersection(*sets)) if sets else [],
            union_live_columns=sorted(set.union(*sets)) if sets else [],
            common_nonempty_columns=sorted(set.intersection(*live_nonempty_sets)) if live_nonempty_sets else [],
            union_nonempty_columns=sorted(set.union(*live_nonempty_sets)) if live_nonempty_sets else []))
    indexes = ('competitions','games','jobs','tables','quality','teams','players','errors','multi_rapm')
    return dict(report_version=1, registry_version=VERSION, catalog_created_utc=catalog['created_utc'],
        source_freshness='NOT_CHECKED', publication_verification='NOT_PERFORMED',
        index_counts={k:len(catalog.get(k, [])) for k in indexes},
        registry_jobs=len(REGISTRY), competition_table_contracts=len(expected),
        diagnostic_contracts=sum(expected.values()),
        missing_catalog_entries=sum(t['missing_catalog_entries'] for t in tables), tables=tables)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT/'data')
    parser.add_argument('--output', type=Path, default=ROOT/'reports'/'dashboard_catalog_audit.json')
    args = parser.parse_args(argv)
    try:
        data = args.data_dir.resolve()
        output = args.output.resolve()
        if output.is_relative_to(data):
            raise ValueError('Report must be outside the active data directory')
        catalog = json.loads((data/CATALOG_REL).read_text(encoding='utf-8'))
        report = inventory(catalog)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f'Audit failed: {exc}\n')
    print(f"Catalog snapshot: {report['catalog_created_utc']} | source freshness NOT_CHECKED")
    print('Indexes:', report['index_counts'])
    print(f"Registry jobs: {report['registry_jobs']} | competition table contracts: {report['competition_table_contracts']} | diagnostics: {report['diagnostic_contracts']}")
    print(f"Missing catalog entries: {report['missing_catalog_entries']}")
    print('Report:', output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
