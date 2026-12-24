"""Entry point for the failed games recovery profile."""
from scripts.recovery import recovery


def main(argv=None):
    return recovery.main(
        plan_name='recovery_plan.csv',
        default_limit=30,
        default_max_urls=3,
        argv=argv,
    )


if __name__ == '__main__':
    main()
