import pandas as pd
import traceback

from collectors.games import download_game
from collectors.schedules import get_schedule, get_game_ids
from processing.parsers import process_game
from config import METADATA_DIR


def collect_competition(
    competition_id: int,
    refresh_schedule: bool = False
) -> pd.DataFrame:

    schedule = get_schedule(
        competition_id,
        overwrite=refresh_schedule
    )

    game_ids = get_game_ids(
        schedule,
        completed_only=True
    )

    results = []

    report_path = (
        METADATA_DIR
        / str(competition_id)
        / "collection_report.csv"
    )

    print(f"\nCompetition: {competition_id}")
    print(f"Games to process: {len(game_ids)}")

    for index, game_id in enumerate(game_ids, start=1):

        print(f"\n[{index}/{len(game_ids)}] Game {game_id}")

        result = {
            "competition_id": competition_id,
            "game_id": game_id,
            "status": None,
            "error": None
        }

        try:

            download_game(competition_id, game_id)

            tables = process_game(
                competition_id,
                game_id
            )

            for name, df in tables.items():
                result[f"{name}_rows"] = len(df)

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

        temp_path = report_path.with_suffix(".tmp")

        pd.DataFrame(results).to_csv(
            temp_path,
            index=False,
            encoding="utf-8-sig"
        )

        temp_path.replace(report_path)

    report = pd.DataFrame(results)

    print("\n--- COLLECTION SUMMARY ---")
    print(f"Total games: {len(game_ids)}")

    if not report.empty:
        print(report["status"].value_counts())
        print(f"Report: {report_path}")

    return report
