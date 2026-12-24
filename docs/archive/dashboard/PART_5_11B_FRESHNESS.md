# Part 5.11B — Local freshness and update detection

Open `/data`, expand **Freshness & update detection**, select one competition edition and click **Check local freshness**. The Data Center inventory remains a catalog snapshot and does not change automatically.

## Analytics update plan

The existing materialization planner is called with explicit competition and registered job IDs, including dependencies. All jobs includes selective single-competition RAPM (planning only). No job is executed. Statuses and reason strings come from the engine, not a new UI heuristic:

- `UP_TO_DATE`: current source fingerprint and receipt hash match the recorded complete publication. This does not verify every output Parquet file.
- `STALE`: inputs changed or receipt missing/mismatched, or another recorded attempt requires a new plan.
- `PENDING`: no materialization for the current inputs.
- `UNAVAILABLE`, `BLOCKED`, `FAILED`, `RUNNING`: inspect the exact planner reason; do not assume these all require a retry. RUNNING may be an interrupted attempt.

The planner checks source file bytes, the relevant reconstruction tables and dependency/engine identities. This is not a network request. A job may match a reconstruction snapshot whose original processed inputs have since changed. Always check the reconstruction view separately before running updates.

## Local game inputs & reconstruction freshness

Select All jobs. Includes completed (`VALID`, `CLOS`) games in the local schedule plus game IDs recorded by the partial competition Parquet snapshot. A future/non-completed game is not automatically a missing download. Raw presence is reported separately (compressed raw preferred), as is the existence of the four processed CSVs required by reconstruction. Existing empty CSVs are not treated as missing; presence alone does not establish valid content.

Verifies the published `game_manifest.parquet` SHA-256, metadata size, row count and competition/game identity; checks the latest attempt receipt if available. Computes the exact same input SHA-256 as `reconstruction.pipeline.load_game`, without loading all input DataFrames. A raw file is optional in that engine. Input changes include adding/removing/changing optional raw bytes. Displays `MATCHING_INPUTS`, `INPUTS_CHANGED`, `NOT_RECONSTRUCTED`, `MISSING_PROCESSED_INPUTS`, `EXCLUDED_OR_FAILED`, `NO_SOURCE_HASH` independently of the snapshot's quality status. Missing inputs take precedence, with snapshot status separately visible. No published manifest in an existing snapshot directory, inconsistent latest attempt or corrupt game manifest cause an explicit check error, not a false freshness result. Pipeline version shown separately; matching bytes do not prove engine-version equivalence or output quality.

## Boundaries

- One competition per request; 2,000 games, 16 MiB game manifest Parquet, existing 8 MiB metadata limit. No partial result when limits exceeded. File content is hashed on demand, with within-check digest reuse only.
- Requires existing materialization state. Uses the dashboard read gate and existing OS writer lock; no state/database update or analytics publication, except lock file creation if missing. The lock protects against materialization executors, not independent collectors/reconstruction CLI. Do not run external writers concurrently. Checks are not a transactional snapshot of all raw/processed files; no claim of continuous freshness after the check.
- Only local schedule/source consistency; no FIBA polling, no detection of remote revisions, no raw-to-processed provenance guarantee, no automatic repair, no full verification of all reconstruction output tables or multi-cohort freshness.
- The user must run both views again after an update. 5.11C will handle explicitly requested execution workflows.

## Tests

`python -m unittest discover -s tests -p "test_dashboard*.py"`

Includes planner dependency order, real state/receipt invalidation, input digest parity with the reconstruction engine, missing and future games, scope bounds, read-only operation and lock contention. Parquet and Dash integration tests require the corresponding installed dependencies.
