# Getting started

[Back to the project overview](../README.md)

## Installation

The reference environment is **Windows with Python 3.11.9**. The dependency
versions are from the tested environment. A clean installation on a second
Windows computer verified startup, the synthetic demo and initial live
collection through the dashboard. Run the tests on each updated installation.

### Windows (PowerShell)

If Python 3.11 is not installed, obtain the Windows 64-bit installer from the
[official Python 3.11.9 release page](https://www.python.org/downloads/release/python-3119/).
During installation select the option to add Python to PATH and keep the Python
launcher enabled. Open a new PowerShell window afterward. No PyCharm or other
IDE is required.

Extract the source ZIP into a new directory (or clone the repository). Open
PowerShell in the project root, where `main.py` and the requirements files are
located. Run:

```powershell
py -3.11 --version
py -3.11 -m venv .venv

.\.venv\Scripts\python.exe -m pip install -r requirements-dashboard.txt -c constraints-windows-py311.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

If the Python launcher (`py`) is not installed, use the Python 3.11
interpreter directly. Run commands from the project root. Activating the
environment is optional; the explicit interpreter above also works if PowerShell
script execution is restricted.

`requirements-dashboard.txt` includes the core environment. For CLI-only work,
install `requirements.txt` with the same constraints instead. The Windows
constraints file records package versions observed in the tested environment;
it does not require installing unrelated development tools. It is not a
hash-verified lock for every platform. Do not copy another machine's virtual
environment; create a fresh one.

The code uses portable paths and the single-process engine supports Windows and
Linux. For Linux, create a Python 3.11 virtual environment and use
`.venv/bin/python`; installation against the pinned versions needs separate
verification. Some optional parallel batch workflows require Linux.

### Open the dashboard

```powershell
.\.venv\Scripts\python.exe -m dashboard
```

Open [http://127.0.0.1:8050](http://127.0.0.1:8050). A fresh installation
should display a missing local catalog, not zero-valued basketball statistics.
The dashboard is read-only by default and binds to the loopback interface.
Stop it with Ctrl+C.

On Windows, `Start_Basketball_Data_Atlas_Updates.cmd` starts the local server with
updates enabled, waits for its health endpoint and opens the default browser.
Keep the launcher in the project directory; create a desktop shortcut rather
than moving it. Assign `Basketball_Data_Atlas_Icon.ico` to that shortcut. Stop any
existing server on port 8050 before starting another instance.

### Try the offline demo

Double-click `Start_Basketball_Data_Atlas_Demo.cmd` after installing the requirements.
It generates a synthetic round-robin tournament in a separate `demo_data/`
directory on first launch and opens the read-only dashboard on port 8051.
No provider requests are made. See [the demo guide](DEMO.md).

## Build your first local dataset

After installing the requirements, open `Start_Basketball_Data_Atlas_Updates.cmd` on
Windows (or run `python -m dashboard --enable-updates`). No initial dataset or
manual database setup is required.

1. Open **Data Center → Updates & history**.
2. Under **Advanced workflows**, choose **Import competition by ID (first dataset or new edition)**.
3. Enter a numeric FIBA competition edition ID for a small completed 5v5 edition.
   For an initial test, you may try the previously verified example `208927`;
   availability and source coverage are not guaranteed.
4. Review the scope, confirm local writes and FIBA requests, and click
   **Run selected workflow**.
5. The worker creates the missing local dataset/job state, refreshes the schedule,
   collects completed games, reconstructs the edition, computes routine analytics
   and publishes the global catalog. Review the execution status and quality
   warnings, then refresh the catalog and browse games.

Alternatively, in **Update data by date**, choose a narrow date range and
explicitly select **Include newly discovered competitions** to initialize
and populate a dataset from discovery. **Existing competitions only** cannot
import an unknown first edition. A missing job database alongside existing
materialized files requires recovery, not initialization. Regular read-only
startup and the isolated demo do not initialize the real data directory.

The import requires network access to the source provider through the installed
sportsdataverse package. Only completed scored games in the selected edition
are collected; the full selected edition may contain many games. Respect source
access limits. RAPM refits remain explicit.

### Alternative: command-line first collection

No remote calls are needed to open the empty dashboard or run most tests.
The following commands are the optional equivalent of the in-app import.

The example uses competition edition ID `208927`, previously used for engine
verification. It is an example, not a guarantee of current endpoint availability.
Substitute an appropriate numeric edition ID if necessary.

Run from the root, with the dashboard update worker stopped. With the virtual
environment active, `python` is equivalent to the explicit interpreter:

```powershell
$python = ".\.venv\Scripts\python.exe"
$competition = 208927

# Download a schedule and all completed scored games in the edition.
& $python main.py competition $competition

# Reconstruct the entire locally collected competition, retaining documented
# exclusions / possession-only results in the separate partial snapshot.
& $python main.py reconstruct $competition --allow-partial

# Create the materialization state and compute routine competition analytics.
& $python -m analytics.materialization.executor --competition $competition --retry-failed

# Publish the global catalog used by the dashboard.
& $python -m analytics.materialization.catalog build --write
```

Run the stages individually and inspect the outputs before proceeding. In
particular, the collection CLI records per-game results in
`data/metadata/<competition_id>/collection_report.csv`; a process finishing
does not prove every game was downloaded successfully. Review unexpected
errors, missing inputs, excluded games and unavailable or blocked analytics.
Reconstruction and materialization can produce a legitimate partial dataset,
but missing metrics must not be interpreted as zeros. If a stage fails,
investigate its report before publishing the catalog.

Run `dashboard` again, or refresh the catalog in an already running read-only
dashboard. Browse the competition, teams, players and individual games. To
discover edition IDs, use:

```powershell
& $python main.py discover --start 2025-01-01 --end 2025-12-31
& $python main.py schedule $competition
```

Discovery, collection and large batch runs can involve many requests and take
time. Start with a bounded scope, respect source access limits, and do not run
multiple data-writing commands concurrently. Do not bypass access restrictions
or rate limits. The upstream library and source endpoints may change without
notice; consult the error output when an upstream runtime dependency or
network request fails.

Use `python main.py --help` for the core CLI and each module's `--help` for its
specialized commands. For example, `main.py game` downloads and processes one
game, `main.py process` reprocesses a local raw payload, and `main.py rosters`
collects roster metadata. The dashboard reads materialized analytics, not just
the raw or legacy diagnostic outputs.

## Update your data

After the first successful materialization and catalog publication, launch
`python -m dashboard --enable-updates` (or use the Windows launcher).

1. Open **Data Center → Updates**.
2. Select the From date (inclusive). The end date is the server's current
   calendar date, frozen when the workflow starts.
3. Keep **Existing competitions only** to update relevant editions already
   represented by local schedules. Select **Include newly discovered
   competitions** only when you want to expand the dataset.
4. Click **Update data**, review the progress and execution history, and refresh
   the catalog view when publication succeeds.

The worker refreshes candidate schedules, collects missing completed games in the
selected interval, rebuilds the affected **entire local competition** snapshots,
runs routine analytics and publishes the global catalog. Existing cached games
are reused; this does not forcibly refresh corrected historical inputs.
Competition discovery depends on the available schedule/activity signals and is
not a guarantee that every ongoing competition is found.

Earlier missing games outside the interval are reported, not automatically
collected. A new competition may therefore have incomplete historical coverage.
RAPM refits and separate roster refreshes are explicit operations, not automatic
steps. A failed or interrupted update can retain completed local writes; retry
the interval or repair the individual competition after reviewing the logs.
There is no full-transaction rollback.

See [date-based update details](dashboard/DATE_UPDATE.md) for limits, scope,
failure handling and the safe-stop mechanism.

**Security:** the update switch is a local write gate, not user authentication
or authorization by role. Do not expose the dashboard to a network or deploy
it as a public write-enabled service. Do not run external data-writing CLI
commands during an update. Do not delete lock files to force a retry.

## Testing

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

The Windows suite includes tests for the core engine, the dashboard, the
synthetic demo, first-import workflows and application branding. Linux-only
parallel-runner tests are intentionally skipped on Windows.
Optional UI and Parquet checks require their real dependencies. Unit tests
primarily use synthetic/local inputs; they do not prove live source availability,
visual browser behavior, or exact agreement with every real-world event.

For a new machine, confirm the missing-catalog screen, run the tests, try the offline demo, build a
small competition, browse its analytics, perform a bounded date update and
check its quality and execution logs.
