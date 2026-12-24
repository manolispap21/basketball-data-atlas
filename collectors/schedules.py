import pandas as pd

from sportsdataverse.basketball.fiba_hub import (
    fiba_gdap_schedule
)

from config import METADATA_DIR


def get_schedule(
    competition_id: int,
    overwrite: bool = False
) -> pd.DataFrame:

    folder = METADATA_DIR / str(competition_id)
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / "schedule.csv"

    if path.exists() and not overwrite:
        print(f"[SKIP] Existing schedule: {path}")
        return pd.read_csv(path)

    schedule = fiba_gdap_schedule(
        comp=competition_id,
        return_as_pandas=True
    )

    if schedule.empty:
        raise ValueError(
            f"Empty schedule: {competition_id}"
        )

    temp_path = path.with_suffix(".tmp")

    schedule.to_csv(
        temp_path,
        index=False,
        encoding="utf-8-sig"
    )

    temp_path.replace(path)

    print(
        f"[OK] Schedule: "
        f"{len(schedule)} games, "
        f"{len(schedule.columns)} columns"
    )

    return schedule


def get_completed_games(
    schedule: pd.DataFrame
) -> pd.DataFrame:

    completed = schedule[
        schedule["status_code"].isin(["VALID", "CLOS"])
        & schedule["game_id"].notna()
        & schedule["team_a_score"].notna()
        & schedule["team_b_score"].notna()
    ].copy()

    completed = completed.drop_duplicates(
        subset="game_id"
    )

    return completed


def get_game_ids(
    schedule: pd.DataFrame,
    completed_only: bool = True
) -> list[int]:

    if completed_only:
        schedule = get_completed_games(schedule)

    return (
        schedule["game_id"]
        .dropna()
        .astype(int)
        .drop_duplicates()
        .tolist()
    )
