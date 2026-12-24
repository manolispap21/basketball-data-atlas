# Basketball Data Atlas

<img src="Basketball_Data_Atlas_Logo.png" alt="Basketball Data Atlas project logo" width="160">

**v1.0.0 · Local basketball research and analysis**

**Author:** Emmanouil Papoutsakis

Basketball Data Atlas (BDA) is an independent Python platform for collecting
basketball data, reconstructing game events, computing statistics and exploring
results through an interactive local dashboard. Version 1 supports available
FIBA competition data. BDA is not affiliated with or endorsed by FIBA.

The application targets standard five-player basketball, including supported
national-team and club competitions across age groups and genders. Coverage
depends on the available source data.

**The repository contains source code, documentation and tests, not collected
datasets.** Downloaded data and generated analytics are stored locally.

## Features

- **Game analysis:** box scores, play-by-play, shot profiles, game flow,
  reconstructed lineups and possessions.
- **Competition and team analysis:** traditional and advanced metrics, rankings,
  trends, opponents, rotations, lineup combinations and tactical splits.
- **Player analysis:** game logs, competition and available career history,
  shooting, playmaking, on/off, comparisons and player similarity.
- **Impact models:** competition and multi-competition RAPM with uncertainty
  and reliability information where available.
- **Data management:** local catalog, coverage and freshness checks, date-based
  updates, execution history and diagnostic workflows.

## Quick start (Windows)

Use Python 3.11 in a fresh virtual environment. The reference environment is
Windows with Python 3.11.9. The clean-install trial on a second Windows
computer verified application startup, the synthetic demo and initial live
collection through the UI. Re-run the regression suite after source changes.
See [Getting started](docs/GETTING_STARTED.md) for installing Python and testing.

From the project directory in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dashboard.txt -c constraints-windows-py311.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m dashboard
```

Open [http://127.0.0.1:8050](http://127.0.0.1:8050). The empty dashboard is
expected on a fresh install: there is no bundled dataset. Alternatively,
generate the synthetic demo below to explore the app immediately.

To build your first real dataset, use `Start_Basketball_Data_Atlas_Updates.cmd`
(or `python -m dashboard --enable-updates`), then select **Data Center →
Updates & history → Advanced workflows → Import competition by ID**.
The app creates the missing local dataset and job state, collects completed
games, reconstructs events, calculates analytics and publishes the local
catalog. See the **[first-competition workflow](docs/GETTING_STARTED.md#build-your-first-local-dataset)**
for instructions and the optional CLI equivalent.

The update switch is a local write gate, **not authentication**. Do not expose
the write-enabled dashboard to a network.

## Try the synthetic demo

After installing the requirements, double-click
`Start_Basketball_Data_Atlas_Demo.cmd` (Windows). The first launch generates four
fictional teams, 48 players and six complete games, runs reconstruction and
routine analytics, and opens an isolated read-only dashboard at
[http://127.0.0.1:8051](http://127.0.0.1:8051).

The demo needs no network collection and does not change `data/`. It generates
original synthetic events, not anonymized real games. See the [demo guide](docs/DEMO.md)
for CLI commands, validation, limitations and regeneration.

## Project structure

```text
collectors/                 Competition, schedule and game collection
processing/                 Parsing, validation and exports
reconstruction/             Lineups, stints and possessions
analytics/                  Basketball statistics and impact models
analytics/materialization/  Versioned results, checkpoints and catalog
dashboard/                  Local interactive application
scripts/                    Maintenance and research tools
tests/                      Regression and integration tests
docs/                       User guides and technical methodology
data/                       Local datasets and results (not tracked)
demo_data/                  Generated synthetic demo (not tracked)
```

## Documentation

- [Installation, first dataset, updates and tests](docs/GETTING_STARTED.md)
- [Synthetic demo](docs/DEMO.md)
- [Architecture, storage and statistical limitations](docs/ARCHITECTURE.md)
- [Date-based update details](docs/dashboard/DATE_UPDATE.md)
- [Technical documentation index](docs/README.md)

Historical development notes are preserved separately in the
[development archive](docs/archive/README.md).

## Interpretation

Missing or ambiguous source data can restrict the availability and reliability
of reconstructed metrics. Check the quality and coverage information before
interpreting the results. Short FIBA tournaments are particularly useful for
describing games and following a team in a competition, but small samples,
opponent quality, roles and minutes limit player comparisons and general
scouting conclusions. RAPM refits are explicit, not automatic date-update steps.
See the [methodology and limitations](docs/ARCHITECTURE.md#interpretation-and-limitations).

## Data sources and attribution

Data collection uses the FIBA-facing functionality of
[sportsdataverse](https://py.sportsdataverse.org/). Underlying basketball data
and third-party packages remain subject to their respective terms and rights.
This independent project does not redistribute the collected dataset and does
not grant rights to the underlying statistics, marks or source services.
Review the applicable source access and redistribution terms before collection
or redistribution. The project license grants no rights to third-party data,
trademarks, source services or dependencies.

The synthetic demo generates fictional games and does not include collected
FIBA data.

## Development approach

Basketball Data Atlas was developed by Emmanouil Papoutsakis with substantial
AI assistance from OpenAI's ChatGPT and Anthropic's Claude. The project
requirements, analytical objectives, development decisions, testing, validation
and release management were directed by the author. AI-assisted outputs are
subject to human review and the same project quality and verification standards.

## License

Copyright © 2026 Emmanouil Papoutsakis for original project contributions.

The original project code is licensed under the **GNU Affero General Public
License, version 3 only (AGPL-3.0-only)**. See [LICENSE](LICENSE) for the full
license text. Contributions and redistribution must comply with the applicable
license terms. The AGPL does not grant rights to any underlying third-party
data or marks, and dependencies retain their respective licenses.

This project is intended for local use. Anyone offering a modified version as
a network service must provide its corresponding source as required by section
13 of the AGPL.

## Third-party software

Basketball Data Atlas uses separately installed dependencies, including:

- [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-py),
  [DuckDB](https://duckdb.org/), [curl_cffi](https://github.com/lexiforest/curl_cffi),
  [Dash](https://github.com/plotly/dash), [Plotly.py](https://github.com/plotly/plotly.py)
  and [Dash AG Grid](https://github.com/plotly/dash-ag-grid) (MIT).
- [NumPy](https://github.com/numpy/numpy), [pandas](https://github.com/pandas-dev/pandas),
  [SciPy](https://github.com/scipy/scipy), [scikit-learn](https://github.com/scikit-learn/scikit-learn)
  and [psutil](https://github.com/giampaolo/psutil) (BSD 3-Clause).
- [Apache Arrow / PyArrow](https://github.com/apache/arrow) (Apache 2.0).

The dashboard uses free [AG Grid Community](https://www.ag-grid.com/eula/community/)
functionality. AG Grid Enterprise is separately licensed and its features are
not enabled by this project. The upstream packages, bundled components and
transitive dependencies may carry additional notices or different licenses;
consult their own license files and metadata. No third-party package is
relicensed under the project license.
