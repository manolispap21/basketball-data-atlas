import pandas as pd
import time

from sportsdataverse.basketball.fiba_hub import (
    fiba_gdap_teams
)

from config import METADATA_DIR, REQUEST_DELAY


def get_teams(
    competition_id: int,
    overwrite: bool = False
) -> pd.DataFrame:

    folder = METADATA_DIR / str(competition_id)
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / "teams.csv"

    if path.exists() and not overwrite:
        print("[SKIP] Existing teams")
        return pd.read_csv(path)

    try:
        teams = fiba_gdap_teams(
            comp=competition_id,
            return_as_pandas=True
        )
    finally:
        time.sleep(REQUEST_DELAY)

    if teams.empty:
        raise ValueError("Empty teams dataset")

    temp_path = path.with_suffix(".tmp")

    teams.to_csv(
        temp_path,
        index=False,
        encoding="utf-8-sig"
    )

    temp_path.replace(path)

    print(f"[OK] Teams: {len(teams)}")

    return teams
