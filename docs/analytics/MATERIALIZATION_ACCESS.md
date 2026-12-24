# Part 4.5 — Data access

Install `duckdb` into the existing virtual environment (`python -m pip install duckdb`). PyArrow remains the Parquet dependency. DuckDB runs in memory and reads only exact verified current publication files. No persistent duplicate analytical database, arbitrary SQL, or recalculation.

```python
from analytics.materialization.access import query_table, AccessSession
result = query_table('data', 'players_box', 'player_competition_stats',
    competitions=[208853], columns=['player_id','first_name','last_name','points_per_game'],
    filters=[('games_played','>=',3)], order_by=[('points_per_game','desc'),('player_id','asc')], limit=10)
print(result.frame, result.coverage)
```

`competitions=None` selects discovered schedule IDs, recorded job IDs and IDs from the saved catalog if present. CLI requires `--all` or repeated `--competition`. No implicit mixing of full and box-only jobs. `coverage` contains one row per requested competition, publication receipt SHA, attempt/publication status, unfiltered table row count, missing requested columns, and reason. Unavailable, previous-only, corrupt and missing publications are excluded explicitly. Diagnostics require `diagnostics=True`. `require_all=True` rejects incomplete publication/column coverage. Empty publications are not scanned. Missing columns in nonempty files are null after union by name, never zero; incompatible Arrow type families fail rather than implicitly turn numeric metrics into text. A column found only in empty publications is not queryable if other nonempty files lack it. Empty results without schema cannot validate column names. No default semantic aggregation of rates or cohorts. Explicit stable tie breakers are needed for pagination; no guaranteed order without order_by. Rows are limited to 1000 by default; `limit=None` is explicit unlimited Python access. Filters are ANDed; supported scalar operators = != < <= > >=, is_null/not_null (value None). SQL values are bound parameters and identifiers validated against receipts. `catalog_rows` returns a metadata snapshot plus its creation timestamp, not live coverage. Source freshness NOT_CHECKED; planner required for freshness.

Use a short `with AccessSession('data').open() as s:` session to reuse verified receipt bundles for several queries. The executor lock excludes materialization and pruning for its duration. Do not retain a session across dashboard interactions or externally mutate files during a session. Verification hashes all files in selected job bundles, then checks selected Parquet footers; first access may be slower than a raw DuckDB query. No concurrency with writer in v1. Cross-competition RAPM and on-demand scouting adapters are not covered here.

CLI example:

```powershell
python -m analytics.materialization.access --competition 208853 --job players_box --table player_competition_stats --columns player_id first_name last_name points_per_game --order-by points_per_game desc --limit 10
```
