# Part 5.2D — Charts and bounded exports

Additive dashboard-only patch, based on Part 5.2C. No engine changes, dependency upgrades, materialization, or external assets. Plotly is already a Dash dependency.

## Usage
Open Leaders, load a table, apply filters and wait for the grid to finish loading. Below the grid select a metric and click Generate / refresh chart. The horizontal bars show at most 15 matching numeric values, highest first, regardless of grid ordering. Ties use the grid's canonical keys. NULL is excluded, zero and negative values are retained. The chart is a snapshot of the filters at generation time, not live-linked to subsequent changes. Theme changes re-render the small chart payload without an analytics read. Hover includes games and, for lineups, full possession samples and partial games. The Plotly modebar downloads a PNG locally; the chart title includes the competition ID. No Kaleido dependency.

Export filtered CSV uses the latest grid request's filter model and sorting, beginning at offset zero, not the current browser page. Five bounded reads (200 rows each) run in one existing QueryService.batch/AccessSession, under its existing process coordinator and OS lock. Every page must match the verified loaded publication and be AVAILABLE or EMPTY with no missing requested columns. A changed/unavailable publication, invalid request, busy lock, inconsistent pagination, or more than 1,000 matches produces no file. An empty selection produces no file. This is deliberately not a full-dataset export facility.

CSV has UTF-8 BOM, canonical field names, all grid columns (including hidden IDs), competition ID, receipt SHA-256, source freshness; null is empty and numbers are not display-rounded (precision is that of the existing JSON DTO). Formula-like text is prefixed with an apostrophe to reduce spreadsheet injection risk. No local export files are created by the server; the browser handles the download. Use a CSV-aware reader; Excel may auto-convert types or need comma delimiter selection depending on locale.

## Scope and limitations
Chart and export requests reverify the selected publication; no cross-request cache, no live verification of already displayed data, no freshness check against inputs. Chart ranking is a highest-value display, not a player evaluation; lower may be better for some metrics. Small samples and full-method lineup ratings remain subject to the 5.2C notes. Player IDs in lineup labels are not resolved yet. Only the three existing table specs are exposed. A filtered export and a chart are independently requested snapshots, not a transactional pair. Filter changes need an explicit chart refresh. Browser wiring requires local verification with Dash 3.4.0, Dash AG Grid 32.3.2 and installed Plotly. No claim of browser verification in the patch authoring environment.

## Tests
`python -m unittest discover -s tests -p "test_dashboard*.py"`

Then use real EuroBasket 2025 player statistics: generate PTS chart; apply GP >= 3; regenerate; export CSV and verify more than the first 50 rows where applicable, all GP >= 3, and raw values. Try TS%, switch theme, use PNG modebar, test teams and lineups, and try a filter with no matching rows. Run full suite before committing Part 5.2.
