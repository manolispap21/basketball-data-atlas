import argparse
from branding import APP_NAME



def main():

    parser = argparse.ArgumentParser(
        description=f"{APP_NAME} - Data Collection, Reconstruction & Analytics"
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True
    )

    # Discover competitions

    discover = commands.add_parser(
        "discover",
        help="Discover competitions by date range"
    )

    discover.add_argument("--start", required=True)
    discover.add_argument("--end", required=True)

    # Download schedule

    schedule = commands.add_parser(
        "schedule",
        help="Download competition schedule"
    )

    schedule.add_argument("competition_id", type=int)
    schedule.add_argument("--refresh", action="store_true")

    # Download individual game

    game = commands.add_parser(
        "game",
        help="Download and process a game"
    )

    game.add_argument("competition_id", type=int)
    game.add_argument("game_id", type=int)

    # Process existing JSON

    process = commands.add_parser(
        "process",
        help="Process an existing local game JSON"
    )

    process.add_argument("competition_id", type=int)
    process.add_argument("game_id", type=int)

    # Download entire competition

    competition = commands.add_parser(
        "competition",
        help="Download all completed games"
    )

    competition.add_argument("competition_id", type=int)
    competition.add_argument("--refresh", action="store_true")

    # Download rosters

    rosters = commands.add_parser(
        "rosters",
        help="Download teams and player rosters"
    )

    rosters.add_argument("competition_id", type=int)
    rosters.add_argument("--refresh", action="store_true")

    # Offline reconstruction, independent of the API client.
    from reconstruction.pipeline import add_arguments
    reconstruct = commands.add_parser(
        "reconstruct", help="Rebuild local games and export analytical snapshots"
    )
    add_arguments(reconstruct)

    from analytics.pipeline import add_arguments as add_analytics_arguments
    analytics = commands.add_parser("analytics", help="Compute offline basketball analytics")
    add_analytics_arguments(analytics)

    args = parser.parse_args()

    if args.command == "analytics":
        from analytics.pipeline import run
        try:
            return run(args.competition_id, box_only=args.box_only, csv_only=args.csv_only, players=args.players,lineups=args.lineups,onoff=args.onoff,opponents=args.opponents,rotation=args.rotation,shots=args.shots,possession_profiles=args.possession_profiles,oncourt=args.oncourt,playmaking=args.playmaking,game_flow=args.game_flow,rapm=args.rapm)
        except (ValueError, ImportError) as exc:
            parser.error(str(exc))

    if args.command == "reconstruct":
        from reconstruction.pipeline import run_batch
        try:
            return run_batch(
                args.competition_id, args.game,
                csv_only=args.csv_only, allow_partial=args.allow_partial
            )
        except (ValueError, ImportError) as exc:
            parser.error(str(exc))

    if args.command == "discover":
        from collectors.competitions import build_competition_catalog

        build_competition_catalog(
            start_date=args.start,
            end_date=args.end
        )

    elif args.command == "schedule":
        from collectors.schedules import get_schedule

        get_schedule(
            args.competition_id,
            overwrite=args.refresh
        )

    elif args.command == "game":
        from collectors.games import download_game
        from processing.parsers import process_game

        download_game(
            args.competition_id,
            args.game_id
        )

        process_game(
            args.competition_id,
            args.game_id
        )

    elif args.command == "process":
        from processing.parsers import process_game

        process_game(
            args.competition_id,
            args.game_id
        )

    elif args.command == "competition":
        from collectors.batch import collect_competition

        collect_competition(
            args.competition_id,
            refresh_schedule=args.refresh
        )

    elif args.command == "rosters":
        from collectors.players import get_competition_players

        get_competition_players(
            args.competition_id,
            overwrite=args.refresh
        )


if __name__ == "__main__":
    raise SystemExit(main())
