# Part 4.2C — durable incremental competition execution

From the repository root, against a quiescent local data tree:

```powershell
python -m analytics.materialization.executor --competition 208853 --jobs teams_box
python -m analytics.materialization.executor --competition 208853 --jobs schedule_strength opponents_box
python -m analytics.materialization.executor --competition 208853 --jobs schedule_strength opponents_box
python -m analytics.materialization.executor --competition 4323 --jobs opponents lineups possession_profiles
python -m analytics.materialization.executor --competition 208927 --jobs lineups onoff shots
```

The first command publishes a team checkpoint. The next command must reuse it,
compute the remaining dependencies and selected jobs, and publish the new bundles.
The identical third command should report five `UP_TO_DATE` jobs when inputs have
not changed. The older competition can publish diagnostic-only event bundles;
these are `UNAVAILABLE`, not fabricated zero-valued statistics.

## Execution semantics

- Only the 16 routine competition batch jobs are accepted. `--competition` can
  be repeated. `--all` is an explicit opt-in, intended for the later mass run;
  use the bounded pilots first. `--jobs` defaults to the full batch plan.
- `--force` recomputes selected jobs and their required dependencies. With no
  force, matching complete checkpoints are verified and reused. A failed job
  with unchanged inputs is skipped until `--retry-failed`; changed inputs are
  automatically planned again. Source errors and rejected dependencies block
  consumers, not unrelated work. Exit code 1 indicates failed/blocked work.
- The exclusive OS writer lock is held for the run, including recovery. Windows
  uses `msvcrt`, POSIX uses `flock`. Never delete the lock file: its existence
  is not evidence that a writer is active. A killed/interrupted process releases
  the OS lock; selected abandoned RUNNING attempts are recovered automatically
  on the next invocation. No parallel writers and no simultaneous collection or
  reconstruction updates are supported. SQLite is the commit boundary.
- The executor checks fingerprints before and after serializing a computed
  bundle. The shared in-run digest cache uses file stat signatures; each new
  run rehashes content. This detects ordinary changes but is not snapshot
  isolation against arbitrary concurrent writers. Keep inputs quiescent.
- Existing engine gates and output schemas are unchanged. Diagnostic-only
  results with actual quality frames receive receipts and remain reusable;
  coarse input unavailability has no receipt. `UNAVAILABLE` dependencies are
  normally rejected; the existing full-opponent exception for diagnostic-only
  `players_box` is retained. The read-only planner only checks receipt hashes;
  the executor additionally verifies the table hashes before reusing a bundle.
- The executor holds dependency tables only while needed by later jobs. A
  resumed run decodes persisted dependency tables when required by the plan.
  Even a cache-hit run currently reads the dependency tables used in the plan;
  lazy decoding, faster file discovery and batch tuning remain later work.

## Checkpoints and state

```
data/materialized/
  catalog/jobs.sqlite3
  catalog/executor.lock
  competitions/<competition_id>/<job>/versions/<attempt_id>/
    receipt.json
    <table>.parquet
```

Each version includes all declared output tables, including empty tables and
quality diagnostics. Parquet uses PyArrow and Zstandard, no CSV duplication.
Receipt includes the source fingerprint, identity, status, row counts, columns,
file hashes and original adapter metadata. Each attempt stages files in its
own directory, then renames the complete directory and commits the receipt
pointer in SQLite. An interruption after rename but before the SQLite commit
may leave an orphan directory; it is not current. A failed or interrupted
attempt preserves the previous publication pointer; a successfully published
UNAVAILABLE bundle becomes the current diagnostic publication. Older versions
are retained. Do not query globbed versions as if they were all current.
No automatic pruning, adoption of old legacy CSV bundles, catalog views or
migration of Part 3 scouting readers in this stage. Part 4.3 will formalize
schema/storage and version management; Part 4.5 will provide the unified API.

The state fields named `good_fingerprint`, `receipt_path`, and `receipt_sha256`
identify the latest successful publication (including diagnostic-only bundles),
not necessarily an eligible statistic or a result matching today's inputs.
`status` describes the latest attempt; older results must not be presented as
current if its fingerprint/status does not match. Power-loss/filesystem-level
durability beyond normal local filesystem and SQLite semantics is not claimed.

## Tests

```powershell
python -m unittest discover -s tests -p test_materialization_executor.py -v
```

Tests exercise recovery, reuse, corruption, source mutation, unavailability,
write failures, and explicit scope. If PyArrow is installed, all checkpoint
integration tests use actual Parquet. Without it, control-flow tests use a
mocked test-only serialization codec and the actual Parquet test is skipped.
The production CLI always requires PyArrow and never uses pickle.
