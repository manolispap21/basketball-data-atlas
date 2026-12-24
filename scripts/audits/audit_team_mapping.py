"""Read-only census of gameDetails identities in the collected dataset."""
import argparse
import csv
from collections import Counter
from pathlib import Path
from collectors.raw_storage import read_raw, validate_identity
from processing.parsers import resolve_game_teams, _roster_assignment


def inspect(raw):
    game = raw['game']
    details = raw.get('gameDetails') or {}
    result, roster_order, event_sides, alias = resolve_game_teams(raw)
    expected = {s: f"T_{(game.get('team'+s) or {}).get('organisationId')}" for s in 'AB'}
    verified = {s for s, (_, d) in result.items()
                if d.get('Id') == expected[s] and (game.get('team'+s) or {}).get('organisationId') is not None}
    swapped = any(s != src for s, (src, _) in result.items())
    if alias:
        status = 'ALIAS_SWAPPED' if swapped else 'ALIAS_ALIGNED'
    elif len(verified) != 2:
        status = 'PARTIAL_OR_UNVERIFIED'
    else:
        status = 'SWAPPED' if swapped else 'ALIGNED'
    roster = _roster_assignment(raw, result)
    return status, ('UNVERIFIED' if roster is None else 'SWAPPED' if roster_order['A']=='B' else 'ALIGNED')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True, help='Extracted data directory')
    p.add_argument('--output', type=Path, required=True, help='New CSV; existing files are not overwritten')
    args = p.parse_args()
    root = args.root
    report = root / 'metadata/catalog_audit/cloud_full/collection_report.csv'
    with report.open(encoding='utf-8-sig', newline='') as f:
        rows = [r for r in csv.DictReader(f) if r['collection_status'] in {'COLLECTED','COLLECTED_REVIEW'}]
    counts = Counter()
    fields = ['competition_id','game_id','year','collection_status','mapping_status','game_org_a','game_org_b','detail_id_a','detail_id_b','roster_status','error']
    with args.output.open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for i, row in enumerate(rows, 1):
            record = {k: row[k] for k in fields[:4]}
            cid, gid = record['competition_id'], record['game_id']
            try:
                raw = read_raw(root / 'raw' / cid / gid / 'raw.json.gz')
                validate_identity(raw, cid, gid)
                game = raw['game']
                details = raw.get('gameDetails') or {}
                for side in 'AB':
                    record['game_org_'+side.lower()] = (game.get('team'+side) or {}).get('organisationId')
                    record['detail_id_'+side.lower()] = (details.get('team'+side) or {}).get('Id')
                status, record['roster_status'] = inspect(raw)
            except Exception as exc:
                status = 'ERROR'
                record['error'] = f'{type(exc).__name__}: {exc}'
            record['mapping_status'] = status
            counts[status] += 1
            writer.writerow(record)
            if i % 1000 == 0:
                f.flush()
                print(f'[{i}/{len(rows)}]', dict(counts), flush=True)
    print('--- TEAM MAPPING AUDIT ---')
    print('Games:', len(rows))
    for status, n in sorted(counts.items()):
        print(f'{status}: {n}')
    print('Report:', args.output)


if __name__ == '__main__':
    main()
