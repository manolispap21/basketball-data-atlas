"""Compare a local reference folder containing raw.json and the original CSVs.
Run from project root: python -m scripts.audits.check_reference data/raw/208943/127589
"""
import argparse
import json
from pathlib import Path
import pandas as pd
from processing.parsers import parse_game


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    raw = json.loads((args.folder / 'raw.json').read_text(encoding='utf-8'))
    count = 0
    for name, actual in parse_game(raw).items():
        expected = pd.read_csv(args.folder / f'{name}.csv', dtype={'jersey': 'string'} if name == 'box_players' else None)
        if name == 'box_players':
            actual['jersey'] = actual['jersey'].astype('string')
        pd.testing.assert_frame_equal(actual, expected, check_dtype=False, check_exact=True)
        count += actual.size
        print(f'[PASS] {name}: {actual.shape}, {actual.size} cells')
    print(f'Total cells matched: {count}')


if __name__ == '__main__':
    main()
