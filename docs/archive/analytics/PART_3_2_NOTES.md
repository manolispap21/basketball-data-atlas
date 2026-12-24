# Part 3.2 — Player analytics (v1)

CLI: `python main.py analytics 208853 --players` (default `--teams` unchanged).
`--box-only` bypasses reconstruction; `--csv-only` changes output format only.
Writes separate `data/analytics/players/{full|box_only}/{parquet|csv}/competitions/<id>`
with player_game_stats, player_competition_stats, player_analytics_quality and manifest.
Team context is built in memory using Part 3.1 from the current input, not a possibly stale team export.
No collection or reconstruction run, no writes to team tables or existing reconstruction.

## Identity, participation and reliability
- Keys: competition_id, game_id, organisation_id, player_id; aggregate by competition, organisation, player.
- Include completed VALID and CLOS schedule games; quality has two rows per scheduled game.
- Eligible team box pair is required. Player side/identity and shooting checks reject contradictory data.
- PLAYED if reported true, positive time/counting evidence, nonzero reported plus/minus or starter flag;
  DNP if reported false, zero time and known-zero counting fields, otherwise UNKNOWN.
  Preserve original participation flag, time and PM; conflict is explicit. DNP/unknown excluded from GP/rates.
- Traditional totals sum available played observations; per-game divides by observed games for that field;
  every stat/rate has a *_games coverage count. Missing is not zero. Listed games are not all roster games.
  `team_player_box_coverage_pct` uses scheduled completed team games, not inferred roster membership.
- Team player shooting sums reconcile with team reference when complete; missing fields remain missing.
  Rebound/TO gaps compare individual totals to team totals less separately recorded team-only events.
- Minutes: seconds_played is reported time, not reconstructed time. Time-scaled metrics require
  non-coarse times and team sum within one second per listed player of 5 * game seconds.
  Historical whole-minute data retained as reported, not used for time-scaled rates.
- Box PM is usable only if complete team-side sum equals 5 * score differential and not all zero.
  Team totals cannot prove each player's individual PM is right; no on/off rating is calculated here.
- Starts require five known starters and all starter flags present. Efficiency is provider-reported.

## Formula definitions
Percent metrics use 0–100 units, other ratios as indicated. Let s = player seconds / game seconds,
U = FGA + .44 FTA + TO. Team/opponent inputs are game totals; rebounds use official totals including
team-only rebounds, so rebound shares are box-score opportunity proxies, not individual rebound chances.
- eFG = 100*(FGM+.5*3PM)/FGA; TS = 100*PTS/(2*(FGA+.44*FTA)); 3PAr = 100*3PA/FGA; FTr = 100*FTA/FGA.
- Player TOV% = 100*TO/U (not team TOV per possession); estimated USG% = 100*U/(s*team U).
- Estimated AST% = 100*AST/(s*team FGM - player FGM).
- Estimated OREB%, DREB%, TREB% = 100*player rebound count/(s*(corresponding team + opposing rebound totals)).
- Estimated BLK% = 100*BLK/(s*opponent 2PA); estimated STL% = 100*STL/(s*opponent possessions).
- Per40 = 2400*count/player seconds; per100_estimated = 100*count/(s*mean(team,opponent possessions)).
  Separate estimated, reconstructed_candidate, reconstructed_reference_checked, reconstructed_strict sources.
  Even reconstructed-source per100/STL rates estimate on-court exposure by time share; not actual on-court possessions.
- Game Score = PTS + .4 FGM - .7 FGA - .4(FTA-FTM) + .7 OREB + .3 DREB + STL + .7 AST + .7 BLK - .4 PF - TO.
- Aggregation pools matched numerators and denominators; zero denominator with zero numerator can be pooled,
  but no standalone rate is emitted. Invalid/missing opportunities are excluded with coverage reported.
  No arbitrary clipping (estimated shares can exceed 100). *_games includes matched zero-opportunity rows.
- Median and sample standard deviation (ddof=1) on played observations; no arbitrary minute cutoff.
  Consumers should filter by games/minutes/attempts and coverage before comparing or ranking players.
- `aggregate_players(filtered_game_rows)` and `aggregate_player_splits(game_rows, by)` support win/loss,
  opponent, starter and round_name splits. No extra split files exported automatically.

Conventional formula references: https://www.basketball-reference.com/about/glossary.html
FIBA adaptations: 40-minute normalization, actual game length including OT, separate possession sources.
