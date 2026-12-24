# Part 5.6B — Advanced player statistics & performance trends

The player-edition page includes an opt-in advanced panel. Select one of the seven existing PLAYER_VIEWS and load. A single verified QueryService batch reads the player competition summary and chronological player-game rows for the exact competition/organisation/player identity. Both tables must have the same valid receipt. Up to 200 listed games; overflow is explicitly rejected. No new dependencies, engine changes or materialization.

- Published metric value, matched GP, denominator and formula per rate.
- All / wins / losses computed over PLAYED games using existing published matched rate components and the engine's scale/ratio conventions. Valid zero numerator/denominator pairs count in matched GP but a zero pooled denominator yields null. All can include unknown team outcomes.
- Advanced game log uses the shared complete interactive grid: raw numbers for sorting/filtering, selectable columns, linked opponents and game IDs. DNP/unknown rows retain status but do not display played rates. Reported minutes and time-reference status are shown separately.
- Choose a metric and trailing 3, 5 or 10 played games. The chart uses published game rates and pooled rolling numerator/denominator pairs; missing values are gaps, sample counts and denominators appear on hover. The rolling window is based on played game order, including played games missing the chosen rate; no partial early windows. No query for changing the chart metric, window or theme. Changing rate family after load triggers a verified reread.
- Player exposure for every per-100 method is minute-scaled team/opponent possessions, not actual on-court possession counts. No fallback across methods. Role rates are estimated box opportunities. Team box coverage is not player-specific. Different jobs may use different eligible samples.
- Existing profile, career navigation and competition/team sections remain unchanged except for adding the new panel and registering callbacks. Cross-edition career analytics are deferred to 5.6C; on/off, lineup combinations and actual on-court stats to 5.8.

## Verification

Run `python -m unittest discover -s tests -p "test_dashboard*.py"`. Restart dashboard, hard refresh browser, navigate to a player profile, load advanced stats, switch seven rate families, inspect matched GP and denominator, test sortable game log and links, chart metric/window/theme, and an edition without reconstructed data. A local browser smoke test is required; Python tests alone do not validate actual browser interactions.
