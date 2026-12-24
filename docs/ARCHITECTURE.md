# Architecture and methodology

[Back to the project overview](../README.md)

## Architecture and local storage

```text
collectors/             FIBA discovery, schedules and game/roster collection
processing/             Raw payload parsing, validation and exports
reconstruction/         Lineups, stints, free throws and possessions
analytics/              Statistical engines and impact models
analytics/materialization/
                        Incremental jobs, verified Parquet, catalog and access API
dashboard/              Dash UI, query services and local workflow controller
scripts/                Developer, maintenance and research tools
docs/                   Methodology, workflows and historical development notes
tests/                  Regression and integration tests

data/                   Local only; excluded from Git
  raw/                  Original game JSON / compressed JSON
  processed/            Parsed CSV tables
  metadata/             Schedules, game/roster and collection metadata
  analytics/            Reconstruction and standalone analytics snapshots
  materialized/         Versioned job outputs, SQLite state and global catalog
  dashboard_updates/    Local workflow status and logs
```

The basketball engine is separate from the presentation layer. The dashboard
operates on the local catalog and verified materialized results. Immutable job
versions and durable state support incremental rebuilds, and catalog publication
is atomic. A catalog is still an index snapshot, not proof that every source
input or metric is current. Keep data backed up separately, copy complete
quiescent datasets, and do not casually mix outputs from different engine or
package versions. The [materialization](analytics/MATERIALIZATION_EXECUTOR.md)
and [portable checkpoint](analytics/MATERIALIZATION_BATCH.md) documentation
describes the version and fingerprint contracts.

## Interpretation and limitations

- The engine targets standard FIBA five-player teams with four 10-minute
  quarters and five-minute overtime periods. Do not apply it to 3x3 or other
  incompatible formats.
- Missing PBP, ambiguous substitutions or scoring, incomplete box scores and
  historical differences in recording practice can limit available metrics.
  Reconstructed lineups and possessions are estimates constrained by recorded
  events and independent checks, not video tracking.
- Quality statuses such as READY, REVIEW, POSSESSION_ONLY, SKIP and ERROR
  describe distinct reconstruction outcomes. A review warning is not evidence
  of a fabricated value or a guarantee of exact reconstruction. Read the
  quality tables and method-specific eligibility fields.
- Short FIBA tournaments are particularly useful for describing what happened
  in an individual game or tracking a team in that competition. Small samples,
  opponent quality, roles and minutes limit player-to-player comparisons.
  Do not treat tournament rates, on/off, similarity or RAPM as definitive
  measures of general ability or future performance. Use multiple samples,
  contextual information and independent observation for scouting.
- RAPM estimates and uncertainty depend on sample size, model assumptions,
  lineups, opponents and the fitted cohort. A date update does not refit RAPM.
- The catalog contains competition-specific entries, not necessarily unique
  career entities. Different providers and cross-provider entity resolution
  are outside this release.
- The source-only project does not guarantee availability of historical
  statistics or future compatibility with upstream services.

See the [documentation index](README.md) for the reconstruction,
analytics, materialization and dashboard contracts. The [development archive](archive/README.md) retains the historical stage notes,
including their original test counts and caveats; it is not a current install guide.
