# Part 4.7D1: Schedule strength ID parsing and explicit competition RAPM

## Repair and fingerprint compatibility

Nine routine schedule_strength attempts failed on integral organisation IDs stored
as decimal text (e.g. `811.0`). `schedule_team_id` now parses exact positive
integers using Decimal, rejects fractional, missing, nonfinite, and out-of-int64
values, and leaves original metadata CSVs intact.

The shared engine fingerprint was deliberately conservative. This revision adds
an explicit compatibility record for the exact audited production transition:
`ddff183998218578346a9ca5f777a3e3bccb67673a185b35506039d11fe47343` to the
`current_engine` value in `compatibility_47d.json`. Only the 15 unaffected
routine jobs retain the old fingerprint component. This is not a general
fingerprint bypass: the current full-engine identity must match exactly,
including raw Python source bytes and fingerprinted dependency versions.
Unrecognized changes continue to invalidate normally. No old receipt or state
fingerprint is rewritten. Schedule strength receives a new fingerprint in every
competition, so recalculate it with verified existing box/scouting dependencies.
RAPM receives the current engine identity as well. The batch identity command
reports the actual new engine identity; old benchmark plans must not be used.

This explicit transition is limited to the exact production code and Python 3.11.9
with the recorded package versions. Future changes require a new explicit review
or the normal conservative invalidation; a general per-job dependency hashing
architecture is not implemented here. Preserve LF source bytes on both systems.

## Commands (after complete, quiescent production)

1. Back up the state database using SQLite backup, preserve the old production
   report and source code, apply the same ZIP on both systems.
2. Verify the actual engine identity against the manifest; do not execute any jobs
   if it differs. Run focused tests and check existing routine fingerprints via
   planner; only schedule_strength should become STALE where eligible.
3. Generate a new benchmark plan from unchanged source data and the new engine.
4. Use `batch run --jobs schedule_strength --competition ID ... --workers 3`
   first for the nine failures; then `--all-eligible --jobs schedule_strength`
   to refresh only that job and its dependency closure. Never use --force here.

## Explicit competition RAPM

The routine default remains exactly 16 jobs. Use the existing RAPM inventory as
an upper-bound candidate screen, and require explicit competition IDs with at
least five candidate games for the production selection. Run a small pilot first.

```
python -m analytics.materialization.batch run --plan NEW_PLAN.json \
  --competition ID1 --competition ID2 --jobs rapm --allow-selective \
  --workers 1 --report-dir NEW_REPORT
```

The serial executor accepts the same explicit job and opt-in flag. The fork
runner retains the shared OS lock, checkpointing and reports. The RAPM builder
keeps the existing model, grouped CV, bootstrap and LOO defaults. If strict
extraction yields fewer than five eligible games, publish quality diagnostics as
UNAVAILABLE rather than treating a small sample as a computational crash. The
legacy builder defaults to its prior behavior. No thresholds are lowered.

RAPM uses dense competition-local matrices; initial concurrency should be one,
and large competitions require measured runtime and peak RSS. Do not extrapolate
the routine-job runtime to RAPM. Multi-competition RAPM is separate and still uses
its existing explicit cohort/temporal pipeline; no new model fit in this patch.

Tests use real PyArrow when installed, otherwise test-only mock serialization.
The migration is tested against exact recorded production identity, fixture
fingerprints, parsing parity, model parity, explicit scope and resume behavior.
Verify actual real-data results and all checksums before release.
