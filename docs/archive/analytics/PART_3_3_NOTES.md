# Part 3.3 — Lineup Analytics

Run `python main.py analytics 208853 --lineups` (requires the published partial
reconstruction snapshot, schedule, processed team/player boxes and period scores).
Use `--csv-only` for CSV output without writing Parquet; production input is still
Parquet. The Python-only `source_csv=True` option is for diagnostic tests with
exported reconstruction CSVs and requires `csv_only=True` in the pipeline.
No collection or reconstruction is performed.

## Tables

Output: `data/analytics/lineups/full/parquet/competitions/<competition_id>/`.
Every table also has a CSV copy. `manifest.json` describes the publication.

- `lineup_game_stats`: one unordered player combination (size 2–5) per team/game.
- `lineup_competition_stats`: the same combination aggregated over games.
- `lineup_period_stats`: combination per team/game/period, including overtime.
- `lineup_matchup_game_stats`: five versus five, from each team's perspective.
- `lineup_matchup_competition_stats`: five versus five across games.
- `lineup_analytics_quality`: two team-side records per completed scheduled game,
  including excluded games. Team identity uses organisation_id within competition;
  players are sorted JSON arrays of official player IDs. Matchups are directional.
  Names can be resolved using player analytics. Game rows include opponent and win
  for filtering. Use `aggregate` on filtered game rows to compute additive splits.

## Metrics and attribution

- Seconds, stints, points_for, points_against, plus_minus and plus_minus_per40
  come from stints with a known eligible own lineup. Zero-second event stints
  contribute their actual points. A missing opposing lineup does not invalidate a
  known own lineup. A matchup requires both. Do not sum different combination
  sizes or combinations as though they were disjoint.
- `full_*`: a possession is credited once to each combination present throughout
  every segment (including zero-time event segments). The opposing combination
  must also be present throughout for a matchup. Includes reference-checked
  reconstruction candidates with boundary review, including expected empty tails.
- `supported_full_*`: same attribution but only SUPPORTED non-empty-tail
  possessions. This is a more selective descriptive sample, not strict validation;
  period context, lineup inference and selection bias may still matter.
- `terminal_*`: alternative credit of an entire possession, points and event
  totals to combinations in the unique terminal-event stint. If no such link or
  known lineup exists, do not credit it. Earlier points/duration may be attributed
  to a later lineup under this alternative. Do not add these counts to full counts.
- Off/def points, attempts, turnovers and offensive rebounds are the matched
  possession ledger totals. Technical/unallocated scoring outside those possessions
  is retained in stint points but excluded from possession-sample rating numerators.
  In particular, stint +/- is not the difference of possession-sample numerators.
- ORtg = 100 * off_points/off_possessions; DRtg = 100 * def_points/def_possessions;
  net = ORtg - DRtg. TOV% uses the matched count. FTA/FGA is a ratio, not percentage.
  Sample pace = 1200 * (off_possessions+def_possessions)/(off_seconds+def_seconds),
  a per-40 estimate for the credited full-possession sample, not all on-court time.
  Terminal pace is intentionally not published. Zero denominators give missing rates.
- Rates aggregate from sums, not means of game rates. `games` counts distinct
  observed games; method-specific games count games with any credited possession.
- FGM/3PM/FTM and defensive rebound opportunities cannot be obtained from these
  aggregate segment tables alone. FG%, eFG%, TS%, OREB% and complete Four Factors
  are deferred until event-level attribution can be validated. No estimates are
  substituted for the missing measurements.

## Reliability

Current schedule/box team identity and period scores must agree; stint time must
cover each period without gaps or overlap. IDs must match the current side's player
roster. Use only VERIFIED_EXACT, VERIFIED_TOLERANCE or PARTIAL team sides with
valid minutes/plus-minus references and no residual-bound violations. For PARTIAL,
only known stints count. Clock/OT inference flags remain visible, as do missing time
and score. This conservative policy may exclude older games with missing references.
Possession attribution also requires compatible game status, no reference or
structural failure, consistent totals, valid segment/stint identities and segment
bounds. Failed possession attribution does not erase otherwise valid stint metrics.
The quality table's candidate denominator is the number of reconstructed
possessions of BOTH sides in the eligible game; each method's five count measures
how many of those could be attributed to a known five on that side. These are counts
of team-side possession observations, not unique league possessions. Unallocated
score is the difference between official game score and linked segment points.
The engine does not rewrite old team mapping snapshots or run new global audits.

Use `filter_lineups(table, method='supported_full', min_minutes=10,
min_off_possessions=20, min_def_possessions=20)` on a game or competition table.
These are illustrative thresholds, not evidence of statistical significance.
Compare full and terminal results and coverage, and display sample sizes.
