# Part 4.4 — Global catalog and quality index

The catalog is a derived, offline index of local schedules, reconstruction manifest metadata and **verified current materialization receipts**. It does not execute analytics, reconstruction, or the RAPM inventory. It does not verify reconstruction files or compare source fingerprints. All source freshness is `NOT_CHECKED`.

```powershell
python -m analytics.materialization.catalog build --competition 208853
python -m analytics.materialization.catalog build --competition 4323
python -m analytics.materialization.catalog build --write
python -m analytics.materialization.catalog show
```

Preview never publishes a catalog. Both preview and write acquire the existing executor lock (creating its small lock file if necessary). Run offline, with source collection/reconstruction stopped. Full build atomically replaces `data/materialized/catalog/global_catalog.json`. Filtered builds cannot replace the global catalog. The catalog is a point-in-time index; rebuild after materialization/source changes, and validate current receipts when using paths in a future access API. No automatic refresh yet.

## Relations (JSON arrays)

- `competitions`: schedule metadata using the existing cohort metadata rules, schedule coverage, dates, reconstruction manifest status/counts. `MANIFEST_ONLY` is not a quality pass.
- `games`: schedule-derived identifiers, dates, statuses, team identifiers; not a processed-game or reconstruction audit.
- `jobs`: one row per competition/job, including selective competition RAPM (not automatically run). Dataset/cohort/query jobs are outside the competition index. `NOT_MATERIALIZED` means no recorded attempt, not proven absence of source data. Planner-only blocked/unavailable jobs without a recorded attempt also remain `NOT_MATERIALIZED` here. `PREVIOUS_ONLY` distinguishes a verified older receipt from the latest failed/running attempt. `INVALID_PUBLICATION` flags invalid pointers or content.
- `tables`: per-job output contract, row count, schema and relative path from verified receipts. `EMPTY` means a zero-row table in a complete publication; `UNAVAILABLE` means a non-diagnostic table of an unavailable publication. `DIAGNOSTIC` identifies declared quality tables, including empty ones. No automatic fallback across jobs or versions. Same table name can appear in separate jobs (e.g. full vs box-only); preserve the job key.
- `quality`: distributions of existing reason/status/eligibility/boolean flag columns by table, including missing values. Counts refer to table rows, not necessarily games. Do not combine counts from different grains. Full quality tables remain available through storage.
- `teams`, `players`: validated box-only competition-stat rows, projected to identifiers, labels and games played. No name-based merges. Player entries are competition/team/player records, not distinct career identities or a complete roster index. Only current complete publications are indexed; unmaterialized competitions have no entity entries yet. Schedule teams remain visible in game rows.
- `errors`: source metadata or publication/index decoding failures. A catalog may be published with explicit errors; inspect before downstream use. Decode errors are also recorded on affected table entries. The old catalog remains intact if the build or replacement itself fails.

Only receipt/table content hashes and selected entity/quality tables are read from analytics storage. No large event data frames are decoded. The catalog is stored as compact JSON initially, to avoid another database dependency before DuckDB integration. The future query layer can import these relations. No top-level engine files are changed, so existing fingerprints remain unchanged.
