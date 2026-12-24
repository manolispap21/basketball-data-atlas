# Part 5.7A — Game Center: box scores

Game detail routes `/games/<competition_id>/<game_id>` now include a game-center section, loaded automatically and reloadable. No data migration or analytics-engine changes are required.

## Sources and scope

One `QueryService.batch` opens the existing verified AccessSession under the dataset writer lock. The exact game ID and competition scope are applied to all three queries:

- `teams_box/team_game_stats` (40 columns): published final score, team metrics, round/date and duration.
- `teams_box/team_period_stats` (10 columns): per-quarter and overtime points, with the published total cross-checked.
- `players_box/player_game_stats` (39 columns): published player box rows with participation and reference flags.

All requested columns were checked against every corresponding live schema variant of the supplied catalog audit (311 publications for each table). Verification checks publication receipts, not source freshness; source freshness remains NOT_CHECKED. Coverage is per publication/table and the presence of exact game rows is checked independently. Team and player publications may differ in coverage. No fallback to raw files, network or recomputation.

Each query returns at most 200 rows (plus the query service's overflow detection row). Overflow is reported and the affected table omitted. Unknown, unavailable, previous-only and missing-column results never become zeroes. Team/period receipts must agree where present; team side / organisation identities must agree across the returned sections. Duplicate identities, contradictory scores and inconsistent period sequences are rejected. Published periods require a complete matching team score pair. Players are grouped by published A/B side, not by names; DNP and unknown participation show no played-stat values. The shared client-side AG Grid handles sorting/filtering/visible columns/pagination of each full bounded player box. Numeric counts and made/attempted cells retain raw values for sorting, and MIN sorts by decimal minutes. Team comparisons and periods are fixed summary matrices rather than sortable rankings.

## Local verification

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` (expected 266 tests if no additional local tests). Start `python -m dashboard`, hard-refresh browser, choose a game from Games or a team game log. Check final score, player links, sorting, DNP, periods and overtime, and a scheduled or older game with missing stats. Reload and verify no exception in server logs. Full regression at 5.7 completion; if not yet performed at 5.6 completion, run it now (expected 813 tests with four existing Windows skips).

Implementation environment: 220 of 266 dashboard tests passed, 46 skipped due to missing optional dependencies; 10 new service tests passed, one new UI test skipped. Real dataset and browser verification remain local. The base was reconstructed from the original source archive and the provided patches through 5.6D; local unshared changes were not available.

## Next

5.7B: play-by-play timeline and event filtering, using a bounded read-only processed-game adapter with explicit identity and availability checks. 5.7C: score progression, runs and shot-event charts from published game flow/shot analytics. 5.7D: game center integration, quality, navigation and regression. Detailed lineup and possession views remain in 5.8.
