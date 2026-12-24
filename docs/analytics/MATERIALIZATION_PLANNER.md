# Part 4.2A — competition planning and durable job state

This is a read-only planner, not an analytics executor. Run from the repository root:

```powershell
python -m analytics.materialization.planner --competition 208853
python -m analytics.materialization.planner --competition 208210 --competition 208853 --jobs scouting
python -m analytics.materialization.planner --competition 4323
python -m analytics.materialization.planner --summary
```

The last command discovers numeric `data/metadata/<competition>/schedule.csv` directories,
not just reconstruction snapshots. It may read substantial data; use selected competitions
first. `--json` emits the full plan, `--force` marks eligible jobs for recomputation but does
not execute them, `--data-dir` and `--state` override paths. No directory, SQLite database,
CSV, or Parquet is created by the CLI. The routine plan selects 16 registry jobs; explicit
competition RAPM can be requested with `--jobs rapm`. Dataset/cohort and player-query jobs
are deliberately not accepted by this competition planner.

## Source identity

- Completed game IDs follow the existing loaders (`VALID`, `CLOS`). Hash the schedule's
  entire contents (including metadata) and required processed CSVs for completed games.
  Missing files are explicit nulls, not fabricated data. Missing all team box files or no
  published reconstruction snapshot (for a snapshot job) is coarse unavailability.
- Snapshot inputs use the published **partial/parquet** manifest and actual content hashes
  for the declared tables. Existing manifest checksums are checked when present. An
  interrupted publication, missing table or checksum mismatch blocks the relevant jobs.
  No table is decoded and no basketball quality gate is rerun. Individual missing game
  files are left to the existing engines. This is not a guarantee of eligible analytics.
- Include registry job definition, required dependency fingerprints, Python and numerical
  library versions, and all top-level analytics and materialization Python source hashes.
  The engine hash is intentionally conservative: a code change may invalidate more jobs
  than strictly necessary. A schedule edit may invalidate jobs even if it is only metadata.
- Within a plan, identical files are hashed once per stable stat signature; across plans,
  re-read contents to detect changes even when sizes or timestamps coincide. There is no
  persistent file hash cache yet. Run against a quiescent data tree; this is not snapshot
  isolation against simultaneous writers. The executor must recheck sources before publication.

## State and status

`data/materialized/catalog/jobs.sqlite3` is the proposed durable state store. The read-only
planner does not create it. The `State` class provides atomic `start`, `finish`, and explicit
`recover` operations, one record per competition/job with an attempt token and a separate
last-success fingerprint and receipt path/hash. Failed or interrupted updates preserve that
last-success metadata. A running attempt cannot be overwritten by a second `start`.
The caller must establish that an executor is no longer active before recovering an attempt.
There is no CLI for mutating state in this stage. Single executor is the v1 design.

`PENDING` = new/forced; `STALE` = changed inputs or missing/changed receipt; `UP_TO_DATE` =
matching successful fingerprint and receipt file; `RUNNING` = active or interrupted attempt;
`FAILED` = recorded failure for the same fingerprint; `UNAVAILABLE` = missing coarse inputs
or recorded engine unavailability; `BLOCKED` = source error or blocked dependency.

A plan is dependency ordered, not an execution schedule. Pending/stale prerequisites can be
planned ahead of dependents; failed/unavailable/running prerequisites block dependents.
`UP_TO_DATE` is provisional at this stage: only the receipt itself is verified. Full output
manifest validation, immutable publication, actual executor, force/retry/resume behavior,
quality tables for empty outputs and real-data pilot runs are subsequent work. No existing
legacy analytics bundle is adopted automatically. No cohort/query caching yet.

**Part 4.2C update:** the executor is now available; see `MATERIALIZATION_EXECUTOR.md`.
Its published diagnostic receipts can be reused by the full opponent job. The state
publication pointer also supports diagnostic-only `UNAVAILABLE` bundles.
