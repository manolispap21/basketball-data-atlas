# Part 3.4 — Player on/off analytics

Run `python main.py analytics 208853 --onoff` from the project root.
The engine reads the existing partial reconstruction snapshot and processed team/player
boxes and schedule. It does not rerun or modify reconstruction. Its validation
path is shared with Part 3.3; that engine's default path is unchanged.

## Population and attribution

Only eligible game/team sides contribute. Each player's sample is restricted to
games where the player has positive participation evidence (the Part 3.2 box-score
rule or an observed known lineup). DNP and unknown participation without known
on-court appearance do not contribute OFF exposure. Contradictions are flagged.
A separate availability/team-without-player comparison, including missed games,
is not implemented by this module. Competition aggregates are pooled exposure
across eligible played games, not an average of per-game on/off differences.
Games may contribute only one of ON/OFF (e.g. a player plays the entire game).

For stints, ON/OFF means presence/absence from a known five-player lineup.
UNKNOWN means a missing lineup; such time and scoring are excluded from both
ON and OFF but retained in their own columns. Zero-duration scoring stints
remain included. ON/OFF plus/minus and per-40 use stint scoring and time,
including technical points. Their score sample can differ from rating samples.

The `full`, `supported_full`, and `terminal` methods use the validated possession
ledger from Part 3.3. Full: every segment must be known, and the player must be
present in all (ON), absent in all (OFF), or present in only some (MIXED).
If any segment is unknown, classify as UNKNOWN. Supported full further excludes
REVIEW possessions and empty tails. Terminal uses the lineup at the linked
terminal event, or UNKNOWN if absent. For each method, every candidate in its
sample belongs to exactly one state per eligible player; excluded REVIEW/tails
are outside the supported sample. Methods are independent alternatives, not
additive. No prorating by elapsed seconds and no assumption that missing is OFF.

ORtg/DRtg = 100 * matched sample points / offensive/defensive possessions.
Net rating = ORtg - DRtg. `*_net_rating_diff` = ON net rating minus OFF net rating.
`*_drtg_diff` is also ON minus OFF, so a negative value is favorable defensively.
Undefined ratios (zero denominator) are NaN. Points and denominators are from
exactly the same state and method. All derived ratios are calculated after pooling
additive counts. Sample pace is a selected-possession metric, not total game pace.
Supported-full possessions remain reconstructed, not ground truth.

## Output

`data/analytics/onoff/full/parquet/competitions/<competition_id>/`:
* `onoff_game_stats`: player per eligible played game, with context/flags.
* `onoff_competition_stats`: player/team competition totals, method coverage,
  counts of games with each exposure, and team schedule/stint eligibility counts.
* `onoff_period_stats`: player per eligible played game/period, including periods
  spent entirely OFF; box participation refers to the game, not that period.
* `onoff_analytics_quality`: team-side eligibility and reconstruction coverage.

All tables are published as CSV and Parquet with a manifest. `on_`, `off_`,
`mixed_`, `unknown_` prefix the additive fields; rates are only reported for ON
and OFF. `*_classified_pct` is the ON+OFF share of that method's selected sample
by offense/defense, not a percent of all game possessions. `known_time_pct` uses
all eligible played-game duration. `team_*_eligible_games` are team-level counts,
not player availability coverage. Game and period rows retain the opponent and
win flag; use `aggregate_onoff(games, by='win')` or `by='opponent_organisation_id'`
for splits, or filter first. To compare only games with both time exposures,
filter to `on_seconds>0` and `off_seconds>0` before aggregating. Sample filters
in `filter_onoff` require separate ON/OFF minutes and all four possession counts.

On/off is descriptive, not causal player impact. Teammates, opponents, game
context, substitution patterns and incomplete attribution can bias comparisons.
No automatic significance claims. Shooting four factors await event-level work.

## Tests

13 new tests plus the 47 available prior tests pass in the development container.
Real CSV snapshots for EuroBasket 2025 and U16 Women Division C 2025: 96 games;
all 192 sides eligible for stint metrics, 190 for possession-based metrics.
Conservation checks confirm time, score, candidate partitions and five-player
minutes for every eligible player-game/team-side. CSV diagnostic publication
verified. Real Parquet read/write and the full local regression suite require
validation in the user's environment (PyArrow unavailable in this container).
