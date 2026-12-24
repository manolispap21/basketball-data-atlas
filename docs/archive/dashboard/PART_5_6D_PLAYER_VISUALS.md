# Part 5.6D — Player visualizations and integration

Player detail pages gain a section navigation bar, an explicit-load Player visualizations panel, and competition-wide catalog coverage (not individual coverage). Existing player summary, game log, trends and career panels remain intact.

## Data contracts

A single QueryService.batch reads two existing published tables; no new materialization or engine modifications:
- `shots/shot_profile_competition_stats`: exact competition/organisation and `direction=OFF`, `kind=SHOOTER`, `group=str(player_id)`, selected dimension. The engine includes verified shooter identities only. Source systems remain separate; no pooling or inference of missing buckets. Shot profiles exclude free throws. Geometry/distance values are estimates. Represented GP is bucket-specific. Dimensions: VALUE, ZONE, STYLE, GEOMETRIC_ZONE, DISTANCE_BAND. Charts offer attempts, attempt share, eFG% and points per shot. Table additionally includes FG%, FGM, points and location/spatial coverage.
- `scouting/scouting_player_percentiles`: exact competition and player ID, all three peer scopes. These percentiles pool team entries for the player within the edition as implemented by the scouting engine; they are NOT specific to the selected organisation. Existing engine FEATURES and LABELS define six role and seven production axes. Higher role percentile describes style, not desirability; turnover percentage ranks lower values higher. No new ranking, peer selection or similarity computation is performed. Eligible percentiles and peer counts must be valid; ineligible/missing axes are null; incomplete radars are markers only, never filled across absent axes. Axis status, peer count, group, direction and raw value are available in interactive tables.

Each query is limited to 200 rows with overflow detection and no partial display. Publication status/receipt and exact identities are checked independently; unavailable data do not block an independently valid table. Source freshness follows the existing access service. A shot dimension change requires a reload; metric, scope and theme changes reuse the current loaded data. Grid filters do not affect charts. PNG export uses local Plotly functionality. No new dependencies. Actual coordinate-level shot charts, player comparison, similarity and on-court lineup data remain later work.

## Validation

`python -m unittest discover -s tests -p "test_dashboard*.py"` expected 255 tests. Local development environment: 210 passed, 45 skipped (missing Dash, AG Grid, DuckDB/PyArrow); nine new tests passed, one new UI test skipped. Both query contracts checked against all live schema variants in supplied catalog audit. Browser smoke test required on actual local dataset.

Full milestone regression expected 802 tests (798 pass / 4 existing skips) on the user's environment, if all previous patches and no extra tests. Run `python -m unittest discover -s tests`, inspect Git status and commit only source files after successful validation.
