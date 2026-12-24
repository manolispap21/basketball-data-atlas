"""Read-only benchmark of JSON/gzip and CSV/Parquet storage.
Run from project root: python -m scripts.maintenance.storage_benchmark
Optional: --competition 208853 or --gzip-only.
"""
import argparse
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import defaultdict

import pandas as pd
from config import RAW_DIR, PROCESSED_DIR, METADATA_DIR

from processing.table_schema import canonical
from collectors.raw_storage import list_raw_paths, read_raw_bytes


def parquet_size(df, path):
    df.to_parquet(path, engine='pyarrow', compression='zstd', index=False)
    restored = pd.read_parquet(path, engine='pyarrow')
    pd.testing.assert_frame_equal(df, restored, check_exact=True)
    return path.stat().st_size


def benchmark(competition=None, gzip_only=False):
    if not gzip_only:
        import pyarrow  # fail early if missing
        from processing.parsers import parse_game
    files = list_raw_paths(RAW_DIR, competition)
    if not files:
        raise SystemExit('No matching raw.json files found')
    grouped = defaultdict(list)
    for p in files:
        grouped[p.parent.parent.name].append(p)
    rows = []
    errors = []
    with TemporaryDirectory(prefix='fiba_storage_') as tmp:
        temp = Path(tmp) / 'benchmark.parquet'
        for comp, paths in grouped.items():
            buffers = defaultdict(list)
            csv_totals = defaultdict(int)
            parquet_totals = defaultdict(int)
            raw_total = gz_total = 0
            n_raw = n_tables = 0
            for path in paths:
                game = path.parent.name
                try:
                    raw_bytes = read_raw_bytes(path)
                    packed = gzip.compress(raw_bytes, compresslevel=6, mtime=0)
                    assert gzip.decompress(packed) == raw_bytes
                    raw_total += len(raw_bytes)
                    gz_total += len(packed)
                    n_raw += 1
                    if gzip_only:
                        continue
                    raw = json.loads(raw_bytes.decode('utf-8-sig'))
                    tables = parse_game(raw)
                    sizes = {}
                    frames = {}
                    for name, df in tables.items():
                        csv_path = PROCESSED_DIR / comp / game / f'{name}.csv'
                        if not csv_path.is_file():
                            raise FileNotFoundError(csv_path)
                        frame = canonical(df)
                        # Compare values from the CURRENT parser, not inferred CSV dtypes.
                        sizes[name] = (csv_path.stat().st_size, parquet_size(frame, temp))
                        frames[name] = frame
                    for name, frame in frames.items():
                        buffers[name].append(frame)
                        csv_totals[name] += sizes[name][0]
                        parquet_totals[name] += sizes[name][1]
                    n_tables += 1
                except Exception as exc:
                    errors.append({'competition_id': comp, 'game_id': game, 'error': repr(exc)})
                    print(f'[ERROR] {comp}/{game}: {exc}')
            if n_raw:
                rows.append(dict(competition_id=comp, table='raw', games=n_raw,
                                 original_bytes=raw_total, compressed_per_game_bytes=gz_total,
                                 compressed_per_competition_bytes=None))
            for name, frames in buffers.items():
                combined = pd.concat(frames, ignore_index=True)
                combined_size = parquet_size(combined, temp)
                rows.append(dict(competition_id=comp, table=name, games=n_tables,
                                 original_bytes=csv_totals[name], compressed_per_game_bytes=parquet_totals[name],
                                 compressed_per_competition_bytes=combined_size))
            print(f'[OK] {comp}: gzip {n_raw}/{len(paths)}, parquet {n_tables}/{len(paths)}' if not gzip_only
                  else f'[OK] {comp}: gzip {n_raw}/{len(paths)}')
    report = pd.DataFrame(rows)
    if report.empty:
        raise SystemExit('No successful benchmark results')
    METADATA_DIR.mkdir(parents=True, exist_ok=True)
    report['per_game_saving_pct'] = 100 * (1 - report['compressed_per_game_bytes'] / report['original_bytes'])
    report['per_competition_saving_pct'] = 100 * (1 - pd.to_numeric(report['compressed_per_competition_bytes']) / report['original_bytes'])
    path = METADATA_DIR / 'storage_benchmark.csv'
    report.to_csv(path, index=False, encoding='utf-8-sig')
    pd.DataFrame(errors, columns=['competition_id','game_id','error']).to_csv(METADATA_DIR / 'storage_benchmark_errors.csv', index=False, encoding='utf-8-sig')
    print('\n--- STORAGE BENCHMARK ---')
    for name, group in report.groupby('table'):
        before = group.original_bytes.sum()
        after = group.compressed_per_game_bytes.sum()
        combined = group.compressed_per_competition_bytes.sum(min_count=1)
        print(f'{name:14s}: {before/1024:10.1f} KiB -> {after/1024:10.1f} KiB per game ({100*(1-after/before):+.1f}% saved)'
              + (f' | per competition: {combined/1024:.1f} KiB ({100*(1-combined/before):+.1f}% saved)' if pd.notna(combined) else ''))
    print(f'Errors: {len(errors)}')
    print(f'Report: {path}')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition', type=int)
    parser.add_argument('--gzip-only', action='store_true')
    args = parser.parse_args()
    benchmark(args.competition, args.gzip_only)
