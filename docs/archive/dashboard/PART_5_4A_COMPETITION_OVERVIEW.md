# Part 5.4A — Competition overview

## Scope

Adds a competition-scoped overview to `/competitions/<competition_id>`, preserving the existing metadata detail and interactive analytics preview. No engine, source data, dependencies or materialization changes.

- Team records: `teams_box / team_competition_stats`; published eligible box-score games only. Sort W% descending, total point difference descending, organisation ID ascending. This is **not** official FIBA standings, group rank, final placement or tie-break order. PF/PA are totals, coverage uses the engine's existing denominator.
- Game results: `teams_box / team_game_stats`, `team_side = A` (one row per eligible game), descending game date and ID. A/B are schedule sides, not necessarily home/away. Results unavailable in the verified publication are not inferred from metadata.
- Schedule and team directory: exact competition membership from the catalog snapshot. Schedule ascending date, missing date last, ID tie-break. Directory in existing catalog alphabetical order. These are metadata, not verified analytics. The catalog does not contain final scores.
- Both box views use QueryService and existing AccessSession locking and verification. Pages of 50; publication receipt checked between pages. Reload or switch view to start a new page sequence. Metadata pages check the catalog creation timestamp between pages, not an independent content digest. There is no live watcher. Separate views can reflect separate publication/snapshot versions.
- Links to team and game detail routes are identity-based; target pages may still be metadata-only or unavailable in the catalog.

## Verification

Selected fields, order columns and filters were checked against all live schema variants in the supplied dashboard_catalog_audit.json for the two tables. 11 added unit/integration tests; 9 passed in author environment, 2 skipped (Dash absent). Existing dashboard test suite with patch: 128 tests, 104 passed, 24 skipped (missing optional dependencies). Real data and browser verification remain local tasks.

Suggested local smoke test: `/competitions/208853`; team records, game results and next page, schedule, directory, detail links, existing preview and both themes. Then `/competitions/208943` to inspect schedule entries alongside eligible published box results. Check a catalog competition without published boxes: empty/unavailable status rather than invented scores. Catalog family grouping/cascading behavior is untouched.

Next: advanced metrics and Four Factors, with explicit estimated vs reconstructed possession sources and coverage, then additional competition leaders/visualizations. Official group standings require a trustworthy group and tie-break source or separately validated implementation.
