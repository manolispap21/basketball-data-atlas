"""Build analytical Parquet snapshots from all locally saved games in a competition."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import defaultdict
import pandas as pd
from config import RAW_DIR, DATA_DIR
from collectors.raw_storage import list_raw_paths, read_raw, validate_identity
from processing.parsers import parse_game
from processing.table_schema import canonical


def export(competition=None):
    import pyarrow  # fail before writing anything if dependency is absent
    groups = defaultdict(list)
    for path in list_raw_paths(RAW_DIR, competition):
        groups[path.parent.parent.name].append(path)
    if not groups:
        raise ValueError('No matching local raw files')
    failed = 0
    for comp, paths in groups.items():
        try:
            frames = defaultdict(list)
            games = []
            for path in paths:
                raw = read_raw(path)
                game = path.parent.name
                validate_identity(raw, comp, game)
                tables = parse_game(raw)
                for name, df in tables.items():
                    frames[name].append(canonical(df))
                games.append(int(game))
            target = DATA_DIR / 'analytics' / comp
            target.mkdir(parents=True, exist_ok=True)
            manifest = {'competition_id': int(comp), 'game_ids': sorted(games), 'scope': 'local raw files only', 'tables': {}}
            with TemporaryDirectory(dir=target) as tmp:
                stage = Path(tmp)
                for name, parts in frames.items():
                    df = pd.concat(parts, ignore_index=True)
                    path = stage / f'{name}.parquet'
                    df.to_parquet(path, engine='pyarrow', compression='zstd', index=False)
                    pd.testing.assert_frame_equal(df, pd.read_parquet(path, engine='pyarrow'), check_exact=True)
                    manifest['tables'][name] = {'rows': len(df), 'bytes': path.stat().st_size}
                (stage/'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
                # Invalidate old manifest before publishing a new snapshot.
                (target/'manifest.json').unlink(missing_ok=True)
                for name in frames:
                    (stage/f'{name}.parquet').replace(target/f'{name}.parquet')
                (stage/'manifest.json').replace(target/'manifest.json')
            print(f'[OK] {comp}: {len(games)} local games; {sum(t["bytes"] for t in manifest["tables"].values())/1024:.1f} KiB')
        except Exception as exc:
            failed += 1
            print(f'[ERROR] {comp}: {exc}')
    return failed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition', type=int)
    args = parser.parse_args()
    raise SystemExit(bool(export(args.competition)))
