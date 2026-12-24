"""Audit schedule metadata for the selected FIBA competition catalog.

This does not download game pages or claim actual PBP availability.
Run from the existing Basketball_Data_Atlas project.
"""
import argparse
import json
import time

import pandas as pd


def write_csv(df, path):
    tmp = path.with_suffix(".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(path)


def status_values(df, column):
    if column not in df:
        return pd.Series("MISSING", index=df.index, dtype="object")
    return df[column].fillna("MISSING").astype(str)


def summarize(schedule, completed, competition_id):
    pbp = status_values(completed, "game_play_by_play_status_code")
    box = status_values(completed, "game_statistic_status_code")
    info = {
        "schedule_rows": len(schedule),
        "scheduled_unique_games": schedule["game_id"].nunique(),
        "completed_games": len(completed),
        "pbp_declared_valid": int(pbp.eq("VALID").sum()),
        "pbp_declared_empty": int(pbp.eq("EMPTY").sum()),
        "pbp_other_or_missing": int((~pbp.isin(["VALID", "EMPTY"])).sum()),
        "box_declared_valid": int(box.eq("VALID").sum()),
        "pbp_status_counts": json.dumps(pbp.value_counts().to_dict(), sort_keys=True),
        "box_status_counts": json.dumps(box.value_counts().to_dict(), sort_keys=True),
        "game_status_counts": json.dumps(status_values(schedule, "status_code").value_counts().to_dict(), sort_keys=True),
    }
    fields = ["game_id", "game_date_time_utc", "game_date_time", "status_code",
              "game_play_by_play_status_code", "game_statistic_status_code",
              "statistic_system", "round_round_name", "round_round_code",
              "team_a_code", "team_b_code", "team_a_score", "team_b_score"]
    games = completed.reindex(columns=fields).copy()
    games.insert(0, "competition_id", competition_id)
    return info, games


def main():
    from config import METADATA_DIR, REQUEST_DELAY
    from collectors.schedules import get_schedule, get_completed_games

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="Spread a pilot sample across the historical catalog")
    parser.add_argument("--core-only", action="store_true")
    parser.add_argument("--refresh-active", action="store_true",
                        help="Refresh schedules for competitions marked In Progress")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")

    source = METADATA_DIR / "target_competitions.csv"
    targets = pd.read_csv(source)
    if targets["competition_id"].duplicated().any():
        raise ValueError("Duplicate competition IDs in target catalog")
    targets = targets[targets["scope"].isin(["core"] if args.core_only
                                             else ["core", "historical_review"])]
    targets = targets.sort_values(["season", "competition_id"]).reset_index(drop=True)
    if args.limit is not None and args.limit < len(targets):
        if args.limit == 1:
            targets = targets.iloc[[-1]]
        else:
            positions = [round(i * (len(targets)-1)/(args.limit-1))
                         for i in range(args.limit)]
            targets = targets.iloc[positions]
    suffix = "pilot" if args.limit is not None else "full"
    if args.core_only:
        suffix += "_core"
    out = METADATA_DIR / "catalog_audit" / suffix
    out.mkdir(parents=True, exist_ok=True)
    rows, games = [], []
    for i, row in enumerate(targets.itertuples(index=False), 1):
        cid = int(row.competition_id)
        print(f"[{i}/{len(targets)}] {cid} {row.official_name} ({row.season})", flush=True)
        record = {"competition_id": cid, "family": row.family,
                  "scope": row.scope, "season": row.season, "gender": row.gender,
                  "official_name": row.official_name, "competition_status": row.status,
                  "audit_status": "ERROR", "error": ""}
        cache = METADATA_DIR / str(cid) / "schedule.csv"
        refresh = args.refresh_active and row.status == "In Progress"
        needs_request = refresh or not cache.exists()
        try:
            schedule = get_schedule(cid, overwrite=refresh)
            completed = get_completed_games(schedule)
            info, game_rows = summarize(schedule, completed, cid)
            record.update(info)
            record["audit_status"] = "OK" if len(completed) else "NO_COMPLETED_GAMES"
            games.append(game_rows)
        except Exception as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
            print(f"[ERROR] {cid}: {record['error']}", flush=True)
        finally:
            if needs_request:
                time.sleep(REQUEST_DELAY)
        rows.append(record)
        write_csv(pd.DataFrame(rows), out / "schedule_audit.csv")

    all_games = pd.concat(games, ignore_index=True) if games else pd.DataFrame(
        columns=["competition_id", "game_id"])
    write_csv(all_games, out / "completed_game_index.csv")
    report = pd.DataFrame(rows)
    print("\n--- AUDIT SUMMARY ---")
    if len(report):
        print(report["audit_status"].value_counts().to_string())
    print(f"Completed game rows: {len(all_games)}")
    print(f"Output: {out}")


if __name__ == "__main__":
    main()
