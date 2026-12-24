"""Lossless, backward-compatible storage for game-page JSON payloads."""
import gzip
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def raw_path(folder):
    folder = Path(folder)
    compressed = folder / 'raw.json.gz'
    return compressed if compressed.exists() else folder / 'raw.json'


def read_raw_bytes(path):
    path = Path(path)
    return gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes()


def read_raw(path):
    return json.loads(read_raw_bytes(path).decode('utf-8-sig'))


def validate_identity(raw, competition_id, game_id):
    if not isinstance(raw, dict):
        raise ValueError('Expected JSON object')
    game = raw.get('game') or {}
    if (str(game.get('gameId')) != str(game_id) or
            str((game.get('competition') or {}).get('competitionId')) != str(competition_id)):
        raise ValueError('Payload IDs do not match requested game')


def write_gzip(path, original):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    packed = gzip.compress(original, compresslevel=6, mtime=0)
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            f.write(packed)
        if gzip.decompress(temp.read_bytes()) != original:
            raise ValueError('Gzip round-trip failed')
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return path


def list_raw_paths(root, competition=None):
    pattern = f'{competition if competition is not None else "*"}/*/raw.json'
    root = Path(root)
    folders = {p.parent for p in root.glob(pattern)}
    folders.update(p.parent for p in root.glob(pattern + '.gz'))
    return [raw_path(folder) for folder in sorted(folders)]
