import time
import pandas as pd

from sportsdataverse.basketball.fiba_hub import (
    fiba_gdap_roster
)

from collectors.teams import get_teams
from config import METADATA_DIR, REQUEST_DELAY


def get_roster(
    competition_id: int,
    team_id: int,
    overwrite: bool = False
) -> pd.DataFrame:

    folder = (
        METADATA_DIR
        / str(competition_id)
        / "rosters"
    )

    folder.mkdir(parents=True, exist_ok=True)

    path = folder / f"{team_id}.csv"

    if path.exists() and not overwrite:
        print(f"[SKIP] Roster {team_id}")
        return pd.read_csv(path)

    try:
        roster = fiba_gdap_roster(
            team_id=team_id,
            return_as_pandas=True
        )
    finally:
        time.sleep(REQUEST_DELAY)

    if roster.empty:
        raise ValueError("Empty roster")

    temp_path = path.with_suffix(".tmp")

    roster.to_csv(
        temp_path,
        index=False,
        encoding="utf-8-sig"
    )

    temp_path.replace(path)

    print(f"[OK] Roster {team_id}: {len(roster)} players")

    return roster


def get_competition_players(
    competition_id: int,
    overwrite: bool = False
) -> pd.DataFrame:

    teams = get_teams(
        competition_id,
        overwrite=overwrite
    )

    team_ids = (
        teams["team_id"]
        .dropna()
        .astype(int)
        .unique()
        .tolist()
    )

    tables = []
    failed = []

    for index, team_id in enumerate(team_ids, start=1):

        print(f"\n[{index}/{len(team_ids)}] Team {team_id}")

        try:
            roster = get_roster(
                competition_id,
                team_id,
                overwrite=overwrite
            )

            tables.append(roster)

        except Exception as error:

            failed.append(team_id)
            print(f"[ERROR] {error}")

    if not tables:
        raise ValueError("No rosters collected")

    players = pd.concat(
        tables,
        ignore_index=True
    )

    players = players.drop_duplicates(
        subset=[
            "competition_id",
            "team_id",
            "person_id"
        ]
    )

    path = (
        METADATA_DIR
        / str(competition_id)
        / "players.csv"
    )

    players.to_csv(
        path,
        index=False,
        encoding="utf-8-sig"
    )

    print("\n--- ROSTER SUMMARY ---")
    print(f"Teams: {len(team_ids)}")
    print(f"Successful: {len(tables)}")
    print(f"Failed: {failed}")
    print(f"Roster entries: {len(players)}")
    print(f"Unique players: {players['person_id'].nunique()}")

    return players
