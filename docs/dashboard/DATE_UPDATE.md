# Update data by date

The local dashboard remains read-only by default. Launch once with
`python -m dashboard --enable-updates` to enable update buttons. The server
binds to 127.0.0.1. This is a local write gate, **not** authentication or roles;
do not expose the write-enabled server to a network.

Open **Data Center → Updates & history** (the original UI has the workflows
section directly on Data Center). Select a From date and competition scope,
then click **Update data**. The default is **Existing competitions only**.
The end date is the server's current calendar date, frozen at launch. Game
date selection uses the same UTC date/local fallback policy as the existing
global catalog. Both dates are inclusive. No separate CLI steps are needed.

On a source-only installation, explicitly choose **Include newly discovered
competitions** to initialize the dataset and job state before discovery.
The default existing-competitions scope will not initialize an unknown dataset.
For a bounded first import, choose **Advanced workflows → Import competition
by ID**, enter one completed edition ID, confirm and run. The same worker
handles schedule, collection, reconstruction, analytics and catalog publication.
A missing job database alongside existing materialized files requires recovery
rather than initialization. See [Getting started](../GETTING_STARTED.md#build-your-first-local-dataset).

## Scope and processing

- Existing competitions only: freeze the set of locally saved competition
  schedules before the discovery request. Select relevant known IDs from
  FIBA's date-range discovery, local schedules spanning the interval and
  known active IDs in the previous target_competitions.csv (if available).
  Never request a schedule or collect games for an ID outside the frozen
  existing set. New discovery IDs are counted and logged, not imported.
- Include newly discovered competitions: explicit opt-in to the earlier
  behaviour (all relevant existing editions, including known active editions,
  plus new IDs reported by date-range discovery).
  Both scopes depend on available discovery/schedule/target metadata and do
  not guarantee detection of an ongoing edition absent from every relevant
  signal. Historical editions without relevant dates/activity are skipped.
- Refresh the schedules of those candidates, then select only completed
  VALID/CLOS games with scores dated within the interval. Explicitly different
  or mixed disciplines (e.g. 3x3) are skipped for collection/analytics. An
  undated completed game in a candidate competition is reported as an error
  rather than silently considered to be in range.
- Reuse the current raw/processed cache and existing collector, using the
  existing presence-based skip rule for all four processed tables and raw
  file. A cached completed game is not forcibly downloaded. Older missing
  games outside the interval are reported, not silently downloaded.
- Reconstruct the entire local snapshot for each competition with completed
  games in range (not just individual games), then run its routine materialized
  analytics with existing checkpoint reuse and retry-failed enabled. No forced
  analytics rebuilds; no implicit RAPM refit, no global multi-cohort RAPM
  refit, no separate roster refresh. Re-running can re-use downloads but
  reconstructs the qualifying competition again. A new competition without
  older local games may have incomplete competition-wide analytics coverage.
- Build and publish the global catalog once at the end. Use Browse updated
  games, navigate to other pages or refresh the catalog view to see the new
  publication.

Limits: 366 inclusive days, 150 candidate competitions, existing 2,000-game
bounds per competition. Use a shorter range if necessary. Only the default
project data directory is write-enabled for FIBA collection.

## Reliability

The existing workflow/process locks, writer locks, durable logs, polling and
cooperative stop are retained. The date action counts candidate competitions,
updated/failed competitions, and games in the current competition. Collection
errors skip subsequent stages of the failed competition; other candidates are
attempted unless a stop is requested. If any candidate fails, the date workflow
is FAILED and the global catalog is not republished. Completed local writes and
previously published analytics are retained; there is no all-stage rollback.
Retry the same interval to recover from transient errors. The preexisting
explicit advanced workflows remain available for individual repairs.

No other data-writing CLI command should run while this worker is active.
Do not delete lock files. A stop request takes effect between games,
competitions or stages; a running network request/reconstruction/fit cannot
be interrupted safely from the UI.

## Local verification

```powershell
python -m unittest discover -s tests -p "test_dashboard*update*.py"
python -m unittest discover -s tests -p "test_dashboard*.py"
python -m dashboard --enable-updates
```

Try a short date range first and inspect the execution log, Data Center
coverage and the updated games. A real FIBA request is not used in unit tests.
