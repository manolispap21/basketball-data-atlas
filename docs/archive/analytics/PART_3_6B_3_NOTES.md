# Part 3.6B.3 — Observed on-court player rates

## Invocation

`python main.py analytics 208853 --oncourt` (also 208927). Read-only source: processed box scores/PBP and explicit partial reconstruction snapshot. Output: `data/analytics/oncourt/full/parquet/competitions/<competition_id>/` (CSV and Parquet). The original player and lineup analytics are not overwritten. Use `--csv-only` to write CSV output; production input is still Parquet. Internal `source_csv=True` is a diagnostic-only option for CSV mirrors of the snapshot.

## Samples and definitions

One player-game row for observed/played athletes on an eligible team side; DNP without evidence of participation is excluded. Require identity, clock/stint, score and minutes/plus-minus quality checks from Part 3.3 and event-level references from Part 3.5. Known lineup is not the same as a complete game. Never use a missing lineup to infer who was on court. `on_seconds`, `reported_seconds`, `on_seconds_minus_reported`, `observed_vs_reported_time_pct`, and `team_known_time_pct` expose time coverage. Slightly above 100% can be rounding; low coverage can be material. Aggregate reported-time comparisons use only rows with a reported duration.

### Event sample: only actions with known own-team lineup containing the player

* `on_event_usage_proxy_pct`: 100 times (player FGA + .44 FTA + TO) / same team on-court sum. Observed events, conventional .44 free-throw weighting; NOT a count of possessions ended by the player. Includes technical FTs in event sample.
* `on_event_fg_ast_pct`: 100 times linked field-goal assists / (team on-court FGM minus player's FGM). FIBA assists can be credited on scoring free-throw trips; do not put those in an FGM denominator. Use only if player-side assist and shooting references pass and all the player's validated assists are unambiguously linked. `on_event_fg_assists` and `on_event_ft_assists` are observed matched counts, not guaranteed full-game assist totals. `on_event_assists` includes all validated recorded assists during known own-lineup events. The original Part 3.2 estimated AST% uses total reported assists and is not directly comparable.
* `on_event_oreb_pct`, `on_event_dreb_pct`, `on_event_treb_pct`: player's recorded offensive, defensive, or total rebounds / corresponding team+opponent rebound opportunities (including recorded team rebounds). Suppress if relevant player/team reference is unreliable.
* `on_event_blk_per100_opp_fga`: blocks / all opposing FGA while on court, times 100. `on_event_blk_2pa_pct`: linked blocks of 2-point attempts / on-court opposing 2PA, times 100. Neither includes unobserved attempts. Require complete player block linking for both metrics. Avoid assigning blocks of three-pointers to a two-point denominator.

### Possession sample: reference-checked supported full possessions

Require the game-level possession gate from Part 3.3, SUPPORTED, not empty tail, verified segment links, exact event scoring/FGA/FTA/TO/OREB reconciliation and known own-side lineup in EVERY segment (including zero-duration event segments). The player must be present in their intersection; mixed/unknown possessions are not counted. Technical points/events not allocated to a possession are excluded. Numerators are computed from the same linked events, never full-game box totals. `supported_off_possessions`, `supported_def_possessions`, `eligible_off_possessions`, `eligible_def_possessions` expose counts.

* `supported_full_<stat>_per100`: 100 times player's event count on the selected possessions / mean of own offensive and defensive possession counts. Points, 2P/3P/FT makes/attempts, total FG makes/attempts, OREB, DREB, total rebounds, TO, AST, STL, BLK. Rebound and turnover reference gates apply independently.
* `supported_full_stl_pct`: linked steals / own defensive possessions times 100.
* `supported_full_usage_proxy_pct`: same usage proxy as event sample but with both components restricted to the supported-full sample.
* Assists, steals and blocks initially have no possession ID in the source. Link a unique credit to a compatible target in the same game, period, recorded clock and stint, with compatible lineups and distinct actors: ASS -> made FG or made FT context; ST -> opponent TO; BS -> opponent missed FGA. Multiple made FTs may resolve to one possession/recipient; never count a separate assist for each FT. FG+FT only resolves as FG context when the single FG and FTs share recipient and possession. Reject ambiguous, technical or missing links. This is a conservative inferred association, not explicit pass/defender tracking. If any validated credit for that player/stat cannot be linked, suppress corresponding possession rate for that player-game. If the side reference is invalid, suppress that metric for all players on the side. Fouls and fouls drawn are checked for future event analytics, but not assigned to a possession in this patch.

All rate rows retain numerator/denominator. Pool matched components across games, not percentages. Zero/zero produces NaN for that game but is a valid zero-exposure contribution when pooling. Competition `_games`, `_positive_exposure_games`, `_coverage_pct` count matched rows, rows with positive opportunity, and matched-row fraction among represented eligible player-game rows (not all scheduled games). Sample sizes and coverage must accompany rates. Do not compare estimated Part 3.2 rates with these different samples as if their numerators/denominators are identical.

## Validation

96 games in two sample competitions, 192/192 event eligible sides, 190/192 possession eligible sides, 2,072 game-player and 379 competition-player rows. All eligible on-court time and supported-full offensive/defensive counts match Part 3.4. No supported-event count mismatches in eligible games. Fourteen new regression tests cover FG/FT/and-one assists, ambiguous and duplicate links, technical FTs, steals/blocks, matched components and mixed possessions. All 133 tests present in supplied files passed. Real-data CSV source + output tested; local full regression and actual Parquet required.

## Reference

FIBA Statisticians' Manual 2024, section 6.1 (assists include scoring free throws): https://assets.fiba.basketball/image/upload/documents-corporate-fiba-statisticians-manual-2024-v2.pdf . Historical definitions may differ; preserve source credits and classify event context instead of retroactively altering box scores.
