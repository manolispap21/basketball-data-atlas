# Part 5.1A — Source & API audit

Baseline: `46c02fcc559849aa8294c34ace720b72f3e921ab`. Registry 1.1: 23 jobs (17 competition, 3 cohort, 1 dataset, 2 player query); 113 competition job/table contracts, including 16 diagnostic contracts. `REGISTRY_UI_MATRIX.csv` maps every registry output contract to its proposed UI destination. A contract is not proof of data availability, and a destination is a plan, not an implemented screen.

## Existing interfaces and missing adapters

| Source | Existing contract | UI approach |
|---|---|---|
| Materialized competition tables | `analytics.materialization.access.AccessSession.query`, `query_table`; verified exact current publications, projection, AND scalar filters, ordering, limit/offset | Short scoped sessions; stable table-specific tie-breakers; preserve per-competition coverage and diagnostics opt-in. No implicit full/box mixing. Add bounded query/count operators only when necessary. |
| Catalog | `AccessSession.catalog_rows`, `catalog.load`; metadata snapshot, timestamp | Fast bounded discovery/indexing; validate actual publication upon drill-down. Snapshot freshness and current publication verification are different. Do not copy catalog file paths into DuckDB queries. |
| Entity discovery | `SearchSession.entities`, `competitions`, `career` | Use catalog for responsive suggestions; live search for verified results when required. player_id, organisation_id, competition_id are identity fields; team_id is competition-specific; no name merging. Career is competition entries, not aggregate career rates. |
| Scouting/similarity | `SearchSession.scouting`, `similarity` | Explicit policy, cohorts, eligibility and skipped competitions. Compute similarity on demand using existing code; no new materialization. |
| Multi-RAPM | `AccessSession.multi_rapm`, `multi_rapm.load/verify` | Existing API retrieves one player; cohort rankings and full diagnostics need an allowlisted verified read adapter. Distinguish retrospective windows from temporal holdout predictions. |
| Processed games | `analytics.loaders.read_game_table`, `schedule_games`; processed CSVs, Parquet export in `processing/export_parquet.py` | Bounded game access with identity and schema checks; retain PBP order, raw box and schedule statuses. |
| Reconstruction | `reconstruction.snapshot_schema.TABLE_COLUMNS`, `reconstruction.pipeline.publish_snapshot`; manifest-pinned Parquet tables | Read exact table/manifest, validate identity/hash/schema and filter by game; no eager whole-competition `load_snapshot` in UI. Respect rejected and POSSESSION_ONLY games, per-side quality and coverage. |
| Updates | `main.py`, materialization planner/executor/batch, catalog build | Reuse existing CLI/locks; serialize UI reads and writes. Collection/reconstruction publishers are not universally covered by materialization writer lock; coordinate all mutations in application update workflow. Do not allow simultaneous out-of-band source edits. |

## Cross-cutting constraints

- `AccessSession.open()` acquires the exclusive nonblocking executor lock, loads state and creates a per-session verification cache; it must not persist across callbacks. A process-local coordinator is needed even for reads; cross-process writer conflicts must be handled without bypassing the OS lock.
- `storage._verify` checks receipt identity and hashes every output in each selected job bundle. `query` additionally checks Parquet footers and compatible type families, then uses DuckDB in-memory. Never replace verified access with direct arbitrary glob scans. Benchmark cold and warm requests before choosing cache design; source freshness remains NOT_CHECKED. Receipt-based caching must also handle latest attempt status, pruning, integrity changes and explicit invalidation. Do not claim a cached result has been freshly verified.
- `QueryResult.coverage[].rows` is the unfiltered publication row count, not the filtered total. Scalar predicates are AND-only; offset requires explicit ordering but does not enforce uniqueness. Use real stable tie-breakers or avoid offset for unknown grains. AG Grid infinite model can request bounded pages; filtered counts or end-of-stream detection must not misrepresent coverage.
- `catalog.load` loads the whole metadata JSON snapshot, not analytics rows. It includes a potentially large table/quality index, so measure memory/time; cache a minimal projected discovery index rather than duplicating the full snapshot per callback. Never put full datasets in browser stores.
- No implicit conversion of null/unavailable/empty/invalid to zero. Spatial calibration, on-court eligibility, confidence intervals, missing columns, previous-only, and diagnostics have separate semantics. `schedule_strength`, tactical shooting, coexistence (not defensive matchup), timeout/foul context and temporal model validation must be included in coverage review.
- `engine_identity` fingerprints top-level analytics Python files, top-level materialization Python files, scientific library versions and Python version. Keep UI/services separate; preserve currently installed scientific versions. Existing subpackages are not automatically fingerprinted by that function; changes to access contracts still need tests and review. Do not bypass identity or rematerialize solely to install UI libraries.
- Dependency-blocked attempts without a state record can be `NOT_MATERIALIZED` in catalog, not `BLOCKED`. Batch logs are needed to distinguish them. A catalog manifest entry is not validation of a reconstruction snapshot. Schedule index counts are not processed-game counts.

## Foundation decision (5.1B)

Use a separate `dashboard` package with a framework-independent service layer; Dash is an adapter. Use project-relative defaults from `config.DATA_DIR`, localhost-only binding, debug/reloader disabled by default, local assets, no dataset writes on application launch, and explicit empty/missing/invalid/partial data states. Dashboard dependencies should be additive and separate initially; check scientific library versions before and after install. Home should show catalog snapshot counts with provenance (not hardcoded production figures). No materialization or refresh as a side effect of startup. UI English by default. Page shells must clearly mark features not implemented yet.

## Local metadata audit

From project root, run:

```powershell
python -m unittest discover -s tests -p test_dashboard_catalog_audit.py -v
python -m scripts.audits.audit_dashboard_catalog
```

The command writes `reports/dashboard_catalog_audit.json` (ignored by Git). It reads only `data/materialized/catalog/global_catalog.json` and the registry; no analytical Parquet, raw player records, entity names, state writes, hash scans, or materialization. Reports aggregate index counts, per-contract status counts, declared schema variants, common/union columns including nonempty-only variants. It does not verify physical Parquet types, hashes, source freshness or row counts. `catalog_live_rows` means rows reported by the saved catalog for AVAILABLE/EMPTY/DIAGNOSTIC statuses, not a filtered count or unique events. The full catalog JSON is parsed once; memory usage is not a UI benchmark. The report can be shared without the underlying datasets. If the schema/catalog is incompatible or missing, the CLI exits with an explicit error. The report is a planning input to 5.1B/5.2, not a replacement for live access validation.

## Verification

Source archive inspected; registry mapping enumerated from actual registry. Five new audit tests cover synthetic metadata, schema variants, empty catalog, invalid entries, read-only behavior and missing file. Production catalog and full project suite are not verified in the audit environment (no real data, several existing runtime dependencies absent); run locally. No existing source files changed. No Dash UI or dependencies installed in 5.1A.
