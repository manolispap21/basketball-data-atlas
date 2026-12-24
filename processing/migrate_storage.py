"""Losslessly compress existing raw JSON; keep originals unless explicitly requested."""
import argparse
from config import RAW_DIR
from collectors.raw_storage import read_raw, read_raw_bytes, validate_identity, write_gzip


def migrate(root, competition=None, remove_original=False):
    pattern = f'{competition if competition is not None else "*"}/*/raw.json'
    paths = sorted(root.glob(pattern))
    failures = 0
    before = after = 0
    for path in paths:
        try:
            data = path.read_bytes()
            validate_identity(read_raw(path), path.parent.parent.name, path.parent.name)
            target = path.with_name('raw.json.gz')
            if target.exists():
                if read_raw_bytes(target) != data:
                    raise ValueError('Existing gzip differs from original; keeping both')
            else:
                write_gzip(target, data)
            if read_raw_bytes(target) != data:
                raise ValueError('Byte comparison failed')
            before += len(data)
            after += target.stat().st_size
            if remove_original:
                path.unlink()
            print(f'[OK] {path.parent.parent.name}/{path.parent.name}')
        except Exception as exc:
            failures += 1
            print(f'[ERROR] {path}: {exc}')
    print(f'Verified: {len(paths)-failures}/{len(paths)}; errors: {failures}')
    if before:
        print(f'Original: {before/1024:.1f} KiB; gzip: {after/1024:.1f} KiB; saving: {100*(1-after/before):.1f}%')
    print('Original JSON removed only after verification' if remove_original else 'Original JSON retained')
    return failures


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition', type=int)
    parser.add_argument('--remove-original', action='store_true')
    args = parser.parse_args()
    raise SystemExit(bool(migrate(RAW_DIR, args.competition, args.remove_original)))
