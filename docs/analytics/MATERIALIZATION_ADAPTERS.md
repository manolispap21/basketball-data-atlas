# Part 4.2B — routine execution adapters

Requires Part 4.1 (`8c1a244`) and Part 4.2A. No new dependencies.

`analytics.materialization.adapters.compute(data, comp, key, dependencies)` returns
an in-memory Result with frames, coarse status, reason and policy metadata. No
output is published and no job state is updated. The caller must verify the
fingerprints and version of all inputs; do not mutate source data concurrently.
Only the 16 routine competition jobs and their original default policies are
supported here. Selective RAPM and on-demand profiles remain separate workflows.

- Players reuse the corresponding box-only or full team frames.
- Both opponent jobs reuse the box-only player frames. For full opponent analytics,
  diagnostic-only player results are also acceptable because event eligibility is
  independent; no quality gate is bypassed.
- Scouting uses the box-only player frames and existing quality gates. The pure
  builder returns the tables and competition metadata; default policy and metric
  definitions are retained by the adapter.
- Schedule strength reuses box-only teams, players and scouting profiles. The
  adapter requires exact scouting policy compatibility with StrengthPolicy's
  coverage parameter. The original CLI continues to compute its own appropriate
  policy and publish the same CSV contract.
- Other jobs invoke their existing registered builders, not the legacy exporter.
  They still read and validate their own reconstruction tables; no shared snapshot
  cache or repeated event-pass optimization is introduced in this patch.

Registry version 1.1 points scouting and strength to their pure builders. Their
original run() functions remain supported, but must not be used by the new
materializer. Table sets, table types, duplicate column names and nonempty
competition IDs are checked. Empty primary data return UNAVAILABLE with the
original quality frames. COMPLETE means computed in memory and at least one
primary table is nonempty, not that every subanalysis is eligible or a file was
published. Full opponent box-only results get an explicit diagnostic reason.
Unexpected exceptions are not converted to missing data.

## Read-only diagnostic pilot

Run with the dataset idle (no concurrent updates). Explicitly choose one
competition and a small set of jobs. The probe reads source fingerprints and
existing snapshots, runs only the requested builders and dependencies, displays
row counts and discards outputs. The probe deliberately ignores existing
materialization state to test computation, and never writes to the data tree.
Intermediate dependency frames are reused in memory and released after use.

```powershell
python -m analytics.materialization.probe --competition 208853 --jobs schedule_strength opponents_box
python -m analytics.materialization.probe --competition 4323 --jobs opponents lineups possession_profiles
python -m analytics.materialization.probe --competition 208927 --jobs lineups onoff shots
```

A missing snapshot or no eligible primary rows is UNAVAILABLE, not FAILED.
Failed prerequisites block jobs, except explicitly supported quality-only input
as above. Source integrity failures and unexpected errors are shown, and FAILED
or BLOCKED returns a nonzero process exit code. This is diagnostic only; it is
not a resumable execution run or a general audit.

## Next steps / limitations

- 4.2C must integrate these adapters with persistent attempts, input rechecks,
  retry/recovery, dependency receipts, immutable publication and reuse of stored
  dependencies. The 4.2A planner currently treats cached UNAVAILABLE prerequisites
  as blocking; the durable executor must explicitly support diagnostic-only
  player dependencies of the full opponent job before bulk operation.
- Preserve quality-only artifacts even if the primary dataset is unavailable.
  Storage compatibility with existing CSV consumers is not implemented here.
- The current probe still reloads event snapshot tables across different engines.
  Profile memory/time on the real dataset before introducing shared caches.
- Local tests exercise all 16 output contracts on synthetic data without eligible
  events, with stubbed snapshot IO, real box/scouting/strength calculations,
  reuse parity, legacy CSV export parity, dependency handling and no-write probe.
  The actual Parquet dataset and the complete original suite require the full
  project checkout and dependencies; run the requested real-data pilots there.
