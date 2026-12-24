"""Entry point for the recent games recovery profile."""
from scripts.recovery import recovery


def main(argv=None):
    return recovery.main(
        plan_name='recovery_recent_plan.csv',
        default_limit=64,
        default_max_urls=1,
        argv=argv,
    )


if __name__ == '__main__':
    main()
