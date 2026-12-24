# Part 4.1 — Analytics registry

Baseline: `b8f242279d165378835485281507c3033cda8f7d`. FIBA only.
Registry 1.1: scouting/strength now resolve pure builders (Part 4.2B). See
`MATERIALIZATION_ADAPTERS.md` for execution contracts and remaining limitations.

The registry is metadata and dependency ordering, not a batch executor. It does not
read competition files, run reconstruction, publish outputs or change the Part 3
quality policies. `Job.resolve()` returns the original function, not a new metric
implementation. The CLI does not even import the statistical engines.

```powershell
python -m analytics.materialization.registry
python -m analytics.materialization.registry --plan
python -m analytics.materialization.registry --plan scouting_profile
python -m analytics.materialization.registry --plan rapm_final
python -m analytics.materialization.registry --json
python -m unittest discover -s tests -p test_materialization_registry.py -v
```

## Contracts

- 16 routine competition jobs (including box-only variants), 5 selective RAPM
  jobs (competition model, dataset inventory, extraction, temporal fitting and final
  refit), 2 on-demand player jobs. Default `plan()` is the ordered routine
  candidate list, not the actual per-competition execution schedule. No cohort
  model is fitted implicitly. No all-pairs similarity calculation is planned.
- `processed` lists input CSV stems, `snapshot` lists the tables the existing
  loaders read, `schedule` signals the metadata schedule input. Published input
  snapshots currently reside under
  `data/analytics/reconstruction/partial/parquet/competitions/<competition_id>/`.
  These are input dependencies, not blanket eligibility requirements on every
  game. Missing optional per-game inputs (e.g. period scores) must still be
  handled by the existing quality rules. Manifest integrity is checked by the
  existing loaders; a file's presence is not proof of eligible rows.
- `dependencies` describes intended ordering and reusable input frames/bundles;
  it is not a requirement for positive row counts. In particular a quality-only
  player result is not grounds to suppress independently eligible event results.
  Part 4.2B implements reusable team/player/scouting frames for the batch adapters.
  The existing scouting/strength `run` functions still have publishing side effects;
  do NOT use them directly as transactional batch builders. Strength must retain
  its own player policy when it differs from the scouting policy.
- `optional_dependencies` are possible enrichments and are never auto-selected by
  `plan()`. In particular missing RAPM or lineup data must not block a basic
  scouting profile. Similarity uses existing published percentile bundles and
  compatible cohort/policy filters. Unified profiles call similarity internally.
- `outputs` gives logical table stems or named file outputs where the legacy
  interface is not table-based. `quality_tables` identifies dedicated tables,
  not all quality information (scouting/strength have in-row statuses).
  `primary_any` is only a coarse nonempty-table hint copied from the Part 3
  publication guards, not a replacement for quality checks or sufficient evidence
  for every subanalysis. Empty output and availability must be recorded per table.
- `legacy_path` is relative to the data directory; it describes current standard
  Parquet destinations or CSV/query destinations, not the new storage design.
  Caller-selected paths for cohort RAPM and inventory are intentionally blank.
  Standard exporters also write CSV; scouting and strength currently use CSV
  exclusively. Existing profile/similarity readers expect CSV and legacy manifests.
  Keep these consumers compatible while introducing versioned Parquet storage.
- `kwargs` records non-default arguments for box-only builds. Other defaults and
  policy parameters stay in the original functions until execution adapters
  explicitly capture them in the fingerprint. RAPM requires at least five
  eligible games for the competition model, and additional original model gates.

## Decisions for the next step

1. Discover competitions from schedules as well as snapshots, not only the 313
   snapshot competitions. Use box-only where reconstruction is absent and maintain
   validated box-only inputs for the scouting cohort. Do not publish duplicate
   full and box views as if they were disjoint samples. `teams`, `players`, and
   `opponents` full jobs are planned only when a snapshot exists; the standalone
   Part 3 functions may fall back to box inputs.
2. Separate execution state, source availability, per-table sample eligibility,
   and published version identity. Do not interpret no eligible rows as an engine
   crash or an unhandled exception as data unavailability.
3. Reuse intermediate frames where the original policy and inputs match. Avoid
   redundant opponent box output when the full bundle has equivalent box results;
   measure and choose the storage policy in 4.2–4.3. Keep box-only and full sample
   semantics explicit.
4. Use input fingerprints, versioned staging and atomic manifest publication.
   Existing legacy exporters unlink the old manifest before replacing tables;
   this is not a crash-safe versioned publication protocol. Do not modify those
   exporters or run a bulk job until the new storage/execution layer is tested.
5. Expensive cross-competition RAPM requires explicit cohort/date/model policies.
   Preserve existing validated artifacts; do not silently repeat extraction or
   train a model for each arbitrary cross-competition selection.

The new tests cover registry integrity, lazy callable/signature compatibility,
loader table contracts, profile dependency coverage, deterministic ordering,
JSON CLI and real box builders on a synthetic fixture. They do not execute all
full reconstruction-based analytics or inspect the live dataset. The complete
project regression suite should be run on the user's actual checkout.
