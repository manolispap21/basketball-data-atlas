# Part 4.8B: portable Multi-competition RAPM access

Competition RAPM remains in the normal checkpoint store. Multi-competition
RAPM has separate immutable sample, experiment and final folders. Explicitly
register completed cohort runs below `data/materialized/multi_rapm`:

```bash
python -m analytics.materialization.multi_rapm register --run /absolute/path/to/run --expected-count 1
python -m analytics.materialization.multi_rapm verify --expected-count 1
python -m analytics.materialization.catalog build --write
```

Repeat `--run` for every cohort to include in a single registration. Registration
atomically replaces the whole cohort index; it rejects duplicates and invalid
manifest chains. Do not select runs by directory timestamp alone. The index
uses POSIX relative paths and pins manifest hashes and experiment/final CSV
hashes after validating row counts. The sample facts themselves are checked by
`rapm_multi.read_sample` and `checked_facts` in the separate production audit;
registration does not repeat the expensive sample validation. Hashes established
at registration detect subsequent changes, not pre-registration alteration.

Read under `AccessSession(data).open()` with `session.multi_rapm(cohort, player_id)`.
The cohort match is exact on gender, age, type, discipline and official. The
profile API automatically uses this index if present; explicit legacy
`multi_path` / `--multi-rapm` remains a caller-selected override. No compatible
cohort, no player rows and invalid publication are distinct statuses. The
registered holdout diagnostics include the overall and fully-known-player
subsets, and the response exposes the retrospective cutoff and primary window.
No claim of predictive superiority is implied by successful publication. Never
interpret a final retrospective estimate as the rating available at an earlier
tournament date. The catalog exposes the cohort index as `multi_rapm` (not a
competition-scoped table). No original model or materialization fingerprint
changes. Source freshness remains `NOT_CHECKED`.

The executor does not store a SQLite record for a dependency-blocked job that
never started; those jobs can appear as NOT_MATERIALIZED in the catalog. Retain
the production batch logs to explain the 12 known blocked jobs in this release.
