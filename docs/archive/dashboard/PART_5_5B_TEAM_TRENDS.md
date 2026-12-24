# Part 5.5B — Advanced team statistics & trends

The team edition detail page now contains an opt-in Advanced team statistics & trends panel. The existing profile, roster and game log remain unchanged. The method dropdown selects the verified `teams_box` or `teams` job with an exact competition/organisation filter. The query projects 51 or 53 columns from `team_game_stats`, ordered by game date and ID. A single bounded page contains up to 200 games; more than 200 is rejected, not truncated. Only AVAILABLE/EMPTY publications with a receipt and no missing columns are accepted. Duplicate or unexpected team-game identities are rejected. No cross-request server result cache and no writes to the data or engine.

## Methodology

- Individual game values in tables and chart traces come from the published game rows. The selected reconstructed method never falls back to estimates. Four Factors TOV% always uses estimated possessions and is labelled as such.
- All/Wins/Losses are small presentation-time aggregates, not new publications. W/L is taken from the published win/loss flags. All includes unclassified outcomes; W and L exclude them. Rates use totals rather than averages of game percentages. Complete raw inputs are required within each split, matching `analytics.team_stats.aggregate_teams`; missing data are not treated as zeros. Box denominators may differ across metrics.
- Rating aggregation uses matched positive offensive/defensive possession pairs. Pace requires known positive duration. The shared `analytics.metrics.box_metrics`, `possession_metrics` and `ratio` functions are reused. Rating coverage is relative to published box games in that split, not scheduled games. Different method jobs can have different sets of games.
- Rolling NetRtg uses the trailing three published game rows (including the current row) with paired eligible possession totals, never an unweighted mean of game ratings. The hover reports eligible games out of three. No rolling points before three rows. Dates are in published query order, with ID tie-breaker; unknown dates cannot establish true chronology.
- Data are kept in a bounded browser store for the current view; the explicit load/refresh action verifies the publication again, and changing the method after loading issues a new verified read. Theme changes re-render without data access. No guarantee of continuing freshness after loading. Source freshness and coverage are shown.
- Existing global catalog links continue to use exact IDs. No changes to the analytics engine or required libraries.

## Verification

Run `python -m unittest discover -s tests -p "test_dashboard*.py"`. Open a team profile, choose Estimated, click Load / refresh advanced stats, then compare the four possession methods, W/L samples, missing values and theme. Check a team with no losses, and a competition without reconstructed games. Inspect the advanced game log links and compare All vs published competition ratings for the same method/publication. No full regression required until milestone completion.
