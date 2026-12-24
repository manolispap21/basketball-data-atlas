# Part 5.1B — Application foundation

This additive patch introduces the optional local Dash application. It does not
modify the analytics engine, registry, fingerprints, storage, or any dataset.

## Run (Windows PowerShell, active project venv)

Install `requirements-dashboard.txt` with constraints for the existing scientific
library versions (pandas, numpy, pyarrow, scipy, scikit-learn, duckdb). Dash is
pinned to 3.4.0; Plotly is installed transitively. AG Grid will be installed when
its first actual table is implemented. No Enterprise functionality is used.

```powershell
python -m dashboard
```

Open http://127.0.0.1:8050 manually. The CLI binds to loopback only, disables
debug/reloader and serves local assets. `--port` changes the port; `--data-dir`
allows testing against an alternate local directory. Default data directory is
anchored to the project, not the current working directory. Ctrl+C stops it.
`/healthz` is a liveness endpoint only, not a dataset integrity check.

## Scope and implementation decisions

- `create_app()` constructs a fresh app per call; importing the package does not
  start a server or read data.
- Ten top-level routes; home and data center display the same real snapshot
  summary. Other routes explicitly indicate they are under development.
- The status service reads `data/materialized/catalog/global_catalog.json`, the
  existing Part 4 catalog contract (schema 1, scope ALL). For this summary-only
  operation the service reads the atomic JSON directly, avoiding a long-lived
  exclusive AccessSession. Future analytics queries will use the unified API.
  The existing producer's `summary` is used as-is, with inexpensive checks of
  list lengths. No row aggregation or analytics query is executed.
- Initial read parses the metadata JSON once; only the small immutable summary
  is retained. A stat signature and process-local lock avoid repeated parsing,
  and changes invalidate the cache. An observed concurrent replacement fails
  gracefully; Refresh catalog rechecks the published file, never rebuilds it.
  This is not a cryptographic cache or a source freshness check. Existing
  publication verification and materialization locks remain untouched.
- Missing catalog, empty catalog, recorded errors and malformed/unreadable
  catalog are differentiated. Unknown counts are not rendered as zero.
- All external scripts/styles are disabled; assets use system fonts. The CSS
  is deliberately basic; full theme and navigation polish are Part 5.1C.

## Verification

```powershell
python -m unittest discover -s tests -p test_dashboard_foundation.py -v
python -m unittest discover -s tests
```

HTTP tests require Dash (otherwise they are explicitly skipped). They exercise
Flask endpoints and Dash callback requests, not a real browser. For local visual
verification, open Home, Competitions and Data Center; refresh the catalog and
check the narrow viewport. Stop and run with `--data-dir` pointing to a nonexistent
project-local folder to check no-dataset mode. No test creates real data there.
The true catalog's source freshness and live publication verification remain
unverified by design, as shown in the UI. Do not interpret snapshot counts as
unique entities or live verified stats.
