"""Rebuild processed tables from existing raw JSON; never access the network."""
import argparse
from config import RAW_DIR
from collectors.raw_storage import list_raw_paths
from processing.parsers import process_game


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition', type=int)
    args = parser.parse_args()
    paths = list_raw_paths(RAW_DIR, args.competition)
    failures = []
    for index, path in enumerate(paths, 1):
        print(f'[{index}/{len(paths)}] {path.parent.parent.name}/{path.parent.name}')
        try:
            process_game(int(path.parent.parent.name), int(path.parent.name))
        except Exception as exc:
            failures.append((str(path), str(exc)))
            print(f'[ERROR] {exc}')
    print(f'Reprocessed: {len(paths)-len(failures)}/{len(paths)}')
    for path, error in failures:
        print(f'{path}: {error}')
    if failures or not paths:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
