"""Download and preserve the original game-page payload."""
import json
import time
from config import RAW_DIR, REQUEST_DELAY


from collectors.raw_storage import raw_path, read_raw, write_gzip, validate_identity


def download_game(competition_id: int, game_id: int, overwrite: bool = False):
    folder = RAW_DIR / str(competition_id) / str(game_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = raw_path(folder)
    if path.exists() and not overwrite:
        try:
            validate_identity(read_raw(path), competition_id, game_id)
        except (ValueError, OSError, TypeError, AttributeError, EOFError) as exc:
            print(f'[INVALID CACHE] {exc}; downloading again')
        else:
            print(f'[SKIP] Existing JSON: {path}')
            return path

    from sportsdataverse.basketball.fiba_hub import fiba_gamepage_pbp
    try:
        raw = fiba_gamepage_pbp(game_id=game_id, comp=competition_id, return_parsed=False)
        validate_identity(raw, competition_id, game_id)
        # Do not overwrite a stored game with a metadata-only response.
        if not (raw.get('gameDetails') or (raw.get('playByPlay') or {}).get('items')):
            raise ValueError('No game details or play-by-play returned')
        path = write_gzip(folder / 'raw.json.gz', json.dumps(raw, ensure_ascii=False).encode('utf-8'))
        print(f'[OK] {path.name}: {path.stat().st_size / 1024:.2f} KiB')
        return path
    finally:
        time.sleep(REQUEST_DELAY)
