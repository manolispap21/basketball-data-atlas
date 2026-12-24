import traceback
import pandas as pd

from collectors.competitions import get_competition_id
from collectors.schedules import get_schedule, get_game_ids
from collectors.games import download_game
from processing.parsers import process_game
from config import METADATA_DIR


FAMILY_ID = 208

SEASONS = [
    2005,
    2007,
    2011,
    2013,
    2017,
    2022,
    2025
]


def main():

    results = []

    for season in SEASONS:

        print(f"\n{'=' * 60}")
        print(f"EuroBasket {season}")
        print("=" * 60)

        result = {
            "season": season,
            "competition_id": None,
            "game_id": None,
            "total_games": None,
            "status": None,
            "error": None
        }

        try:

            competition_id = get_competition_id(
                family_id=FAMILY_ID,
                season=season
            )

            result["competition_id"] = competition_id

            schedule = get_schedule(competition_id)

            game_ids = get_game_ids(schedule)

            result["total_games"] = len(game_ids)

            if not game_ids:
                raise ValueError("No completed games")

            # Select one game per edition
            game_id = game_ids[0]

            result["game_id"] = game_id

            print(f"Competition ID: {competition_id}")
            print(f"Total games: {len(game_ids)}")
            print(f"Test game: {game_id}")

            download_game(
                competition_id,
                game_id
            )

            tables = process_game(
                competition_id,
                game_id
            )

            for name, df in tables.items():
                result[f"{name}_rows"] = len(df)

            pbp = tables["pbp"]

            if not pbp.empty:

                result["substitutions"] = (
                    pbp["action_code"] == "SUBST"
                ).sum()

                shots = pbp[
                    pbp["action_code"].isin(["P2", "P3"])
                ]

                result["field_goal_attempts"] = len(shots)

                result["shots_with_coordinates"] = (
                    shots[["shot_x", "shot_y"]]
                    .notna()
                    .all(axis=1)
                    & (
                        (shots["shot_x"] != 0)
                        | (shots["shot_y"] != 0)
                    )
                ).sum()

            complete = (
                len(tables) == 4
                and all(
                    not df.empty
                    for df in tables.values()
                )
            )

            result["status"] = (
                "PASS" if complete else "INCOMPLETE"
            )

        except Exception as error:

            result["status"] = "ERROR"
            result["error"] = str(error)

            traceback.print_exc()

        results.append(result)

    report = pd.DataFrame(results)

    path = METADATA_DIR / "historical_coverage.csv"

    report.to_csv(
        path,
        index=False,
        encoding="utf-8-sig"
    )

    print("\n--- HISTORICAL COVERAGE ---")
    print(report.to_string(index=False))
    print(f"\nReport: {path}")


if __name__ == "__main__":
    main()
