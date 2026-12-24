# Part 5.5D — Team visualizations and integration

Team edition pages now have in-page section links and an explicit Team comparisons load action. Six bounded queries (maximum 200 rows each) use one existing QueryService batch / AccessSession: grouped and declared opponent positions, event and supported-full-event-checked tactical profiles, and offensive and defensive shot profiles for one selected dimension. No engine changes, persistent cache, data updates, or new dependencies. Team profiles remain exact competition/organisation scoped. The coverage details on the profile are competition-wide catalog metadata, not team-specific verification.

## Semantics

- Position chart: choose points/rebounds/assists per covered game, or 3P%, eFG%, TS%. These are opponent box-score position buckets, not defensive matchups. Hover contains represented and covered games, playing seconds, and shot attempts. Unknown is separate.
- Tactical charts: select declared center, two bigs, or three guards. Event stint plus/minus and supported-possession ORtg/DRtg/NetRtg are separate plots; use the existing tactical_display derivations. Hover gives games, minutes, points or possessions as appropriate. Do not combine different criteria, or infer UNKNOWN as NO.
- Shot chart: compare team and opponent by selected dimension and metric. Keep statistic systems, group/state and buckets separate; do not aggregate published rates. Missing buckets and zero attempts are not interchangeable. No free throws or court coordinate plot here.
- New reads only when Load / refresh is pressed. Changing shot dimension hides old charts until reloaded. Other controls use the loaded browser store. Data are a point-in-time read, not continuously verified. Individual job receipt tokens need not match across jobs, but must be consistent within a job. Missing/invalid coverage and oversized pages are not plotted, with messages rather than truncated values.
- PNG via local Plotly modebar. Other team table filters are independent. No W/L filter for tactical/shot aggregates yet. Existing trend and W/L section is unchanged. Combination-size analysis remains scheduled for Part 5.8.

## Verification

Reconstructed source from the Part 5 source ZIP and all patches through 5.5C. All requested columns were checked against every recorded live schema variant in dashboard_catalog_audit.json. Local dashboard suite: 200 tests, 164 passed, 36 skipped (unavailable dependencies). New tests: 9 passed, 2 Dash/AG Grid integration tests skipped. Real-data browser testing is required on the user's Windows environment; no actual dataset is bundled.
