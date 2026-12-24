"""Run the dashboard on the local loopback interface."""
import argparse
from pathlib import Path
from branding import APP_NAME
from .config import DashboardConfig, DEFAULT_DATA_DIR


def main(argv=None):
    parser = argparse.ArgumentParser(description=f'Run the local {APP_NAME} dashboard')
    parser.add_argument('--port', type=int, default=8050)
    parser.add_argument('--data-dir', type=Path, default=DEFAULT_DATA_DIR, help='Local dataset directory (default: project data/)')
    parser.add_argument('--enable-updates', action='store_true', help='Enable explicit local data update workflows')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('port must be between 1 and 65535')
    try:
        from .app import create_app
    except ModuleNotFoundError as exc:
        if exc.name != 'dash':
            raise
        parser.exit(1, 'Dash is not installed. Install requirements-dashboard.txt in the project environment.\n')
    app = create_app(DashboardConfig(args.data_dir, enable_updates=args.enable_updates))
    app.run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False)


if __name__ == '__main__':
    main()
