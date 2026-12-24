# Documentation

Start with the [project README](../README.md).

## Current user guides

- [Getting started: installation, first collection, analysis, updates and tests](GETTING_STARTED.md)
- [Synthetic offline demo](DEMO.md)
- [Architecture, data storage and interpretation limits](ARCHITECTURE.md)
- [Date-based updates](dashboard/DATE_UPDATE.md)
- [Local recovery inputs and isolated recovery tools](collection/RECOVERY.md)

## Reconstruction methodology

- [Pipeline and table contracts](reconstruction/PIPELINE.md)
- [Substitutions](reconstruction/SUBSTITUTIONS.md)
- [Lineups](reconstruction/LINEUPS.md)
- [Stints](reconstruction/STINTS.md)
- [Possession inputs](reconstruction/POSSESSION_INPUTS.md)
- [Possessions](reconstruction/POSSESSIONS.md)
- [Possession lineups](reconstruction/POSSESSION_LINEUPS.md)
- [Lineup validation](reconstruction/VALIDATION.md)
- [Possession validation](reconstruction/POSSESSION_VALIDATION.md)

## Analytics and materialization

- [Registry](analytics/MATERIALIZATION_REGISTRY.md)
- [Planning and state](analytics/MATERIALIZATION_PLANNER.md)
- [Adapters](analytics/MATERIALIZATION_ADAPTERS.md)
- [Executor and incremental checkpoints](analytics/MATERIALIZATION_EXECUTOR.md)
- [Versioned storage](analytics/MATERIALIZATION_STORAGE.md)
- [Verified access API](analytics/MATERIALIZATION_ACCESS.md)
- [Global catalog](analytics/MATERIALIZATION_CATALOG.md)
- [Search](analytics/MATERIALIZATION_SEARCH.md)
- [Benchmark](analytics/MATERIALIZATION_BENCHMARK.md)
- [Parallel batch and portable checkpoints](analytics/MATERIALIZATION_BATCH.md)
- [Multi-competition RAPM](analytics/MATERIALIZATION_MULTI_RAPM.md)
- [Materialization compatibility notes](analytics/MATERIALIZATION_47D.md)

The [development archive](archive/README.md) includes the individual statistical
engines' input eligibility, outputs, validation and limitations. The
[dashboard registry/UI matrix](dashboard/REGISTRY_UI_MATRIX.csv) is available
for developer reference.

## Historical and specialized workflows

- [Catalog collection development workflow](collection/CATALOG_COLLECTION.md)
- [Data inventory](archive/dashboard/PART_5_11A_DATA_INVENTORY.md)
- [Freshness](archive/dashboard/PART_5_11B_FRESHNESS.md)
- [Explicit update workflows](archive/dashboard/PART_5_11CD_UPDATE_WORKFLOWS.md)
- [UI redesign notes](archive/dashboard/PART_6_UI_REDESIGN.md)
- [Complete development archive](archive/README.md)

Technical documents were written incrementally. Early stage descriptions,
test counts, file paths and future-work statements describe their original
development milestone, not the current release. For current setup and the
public dashboard workflow, prefer the user guides above.
