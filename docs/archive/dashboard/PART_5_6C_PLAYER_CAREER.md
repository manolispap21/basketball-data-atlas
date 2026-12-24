# Part 5.6C — Cross-competition career analytics

Adds an opt-in career analytics section to the player edition profile. The exact
FIBA player ID is the only identity join; competition and organisation IDs remain
part of each row. Names are never used to merge players. The scope is the local
catalog, not a complete career biography.

## Reads and coverage

* Project player entries and competition metadata from one catalog snapshot.
* Optional exact filters: season, gender, age category, competition type and
  explicit edition IDs. Missing metadata is an explicit `(Unknown)` category.
* Select no more than 32 editions and 200 indexed player/team/edition rows.
  An overflowing publication response is rejected rather than truncated.
* Request only explicit columns and exact player ID through QueryService.batch;
  use one verified access session for basic and selected advanced metrics.
  Same-job requests combine projections; reconstructed methods use a separate
  job within the same session. Never read unverified Parquet directly.
* Verify returned identity and coverage; reject duplicates, unknown rows and
  incomplete coverage. Missing columns, non-live publications and absent player
  rows remain explicit statuses with null metrics. Catalog changes may require
  reloading/rebuilding the index. Source freshness is reported, not assumed.
* No new materialization, engine edits, external service or dependency.

## Presentation

The shared complete AG Grid supports numeric sorting/filtering, text search,
column selection and links. Basic per-game statistics include their matched GP;
all seven existing advanced families include their own matched GP and exposure.
Team player-box coverage is not individual coverage. The chart selects a metric
and minimum matched GP independently of grid filters. It groups markers by
catalog gender, age and competition type, preserves team/edition identity, uses
season-label ordering (not an exact chronology), and does not connect points or
interpolate across cohorts. Different competition strength, formats, age
categories and sample sizes limit comparisons. Per-100 player exposures are
minute-scaled estimates, not actual on-court possessions. No pooled career
averages, age inference, or competition-strength adjustment are performed.

## Verification

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` and start
`python -m dashboard`. Hard-refresh the browser after the patch. In a player
profile, load Career analytics & development, filter by season/age/type, change
rate family and reload, compare chart metrics and minimum sample GP, and verify
links, sorting, null values and dark/light themes. Check an older box-only
edition and a player with several age categories. Browser and full dependencies
are needed for the UI integration test; no actual dataset is bundled.
