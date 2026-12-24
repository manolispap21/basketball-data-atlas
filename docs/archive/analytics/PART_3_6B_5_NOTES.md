# Part 3.6B.5 — Game flow and contextual analytics

Run `python main.py analytics <competition_id> --game-flow`. Requires the same
validated reconstruction snapshots, processed box scores and PBP as 3.6B.4.
No changes to reconstruction or previous analytics. CSV diagnostic source is
available programmatically via `run(..., game_flow=True, csv_only=True, source_csv=True)`.

## Tables
- `game_flow_summary`: one team/game, largest lead and deficit, final margin,
  largest unanswered run for/against, time leading/tied/trailing, ties after
  opening and lead changes (change in nonzero leading side, through ties).
- `game_flow_events`: ordered score chain (before/after), event clock, stint,
  known lineups; use with game summary for a score/rotation timeline.
- `game_flow_runs`: maximal uninterrupted sequences of scoring events for one
  side, including free throws and technical points, possibly across periods.
  Start/end refer to first/last scoring event, not the entire scoreless stretch.
  Observed lineups are the distinct known lineups at events in that range,
  not necessarily lineups present throughout the run.
- `game_flow_time_windows`: best/worst point differential for each side over
  120/180/300 seconds of game clock. All integer start seconds considered;
  [start,end), except include the final game endpoint in the final window;
  earliest start wins ties. Period breaks do not consume game-clock time.
- `game_flow_possession_windows`: overlapping windows of 10 total supported
  possessions (both sides combined), same period, contiguous IDs and time
  boundaries, both offensive teams represented. Ratings use separate side
  denominators; windows overlap and are not independent samples.
- `game_flow_context_game_stats` and `game_flow_context_competition_stats`:
  LEADING/TIED/TRAILING and COMPETITIVE_PROXY/GARBAGE_PROXY partitions.
  Separate elapsed time and pre-event scoring sample from the supported
  possession sample; a possession is classified by its start time and score
  before its first linked event (an approximation to the exact start score).
  Rating numerators are only points of the matched possessions. Ineligible
  possession counts/points are null, not zero; competition totals sum eligible
  contributions and report possession-eligible games represented in each bucket.
- `game_flow_timeouts`: one row per phase (BEFORE/AFTER) for each side-identified
  TIMO event. Immediate adjacent possession with recorded event range in the
  same period, checked by event order and time boundary, then gated on support.
  No skipping a candidate with known boundaries just because it is unsupported.
  Exclude timeouts spanning a possession and duplicate same-side/phase credits.
  No claim of causal effect or first offensive play called by coach; either
  team may have the adjacent possession. Unknown/missing boundaries limit coverage.
- `game_flow_timeout_competition_stats`: eligible adjacent possessions by
  calling team, phase and OFF/DEF direction; sum points/count for PPP.
- `game_flow_foul_exposure` and `game_flow_foul_competition_stats`: verified
  personal foul credits, count before interval, ON/OFF/UNKNOWN seconds for
  rostered players (includes DNP). Foul trouble proxy: >=2 in Q1, >=3 in Q2,
  >=4 in Q3/Q4/OT. Not an inference that a coach benched a player because of fouls.
  Only eligible lineup sides with personal foul totals matching references.
- `game_flow_quality`: explicit game-level event/possession gates and side foul
  gates. Event score chain and final score must match; supported possessions
  require the existing reference gate and event ledger reconciliation.

## Garbage-time policy
Only Q4: absolute margin >=20 in the last five minutes OR >=15 in the last
 two minutes. Applied dynamically, not permanently; never classifies OT.
This is a fixed descriptive proxy, not a calibrated win probability model.
The event sample uses pre-event score; elapsed intervals split at thresholds.

## Verification / scope
14 new tests (score chain, ties, runs, final endpoint, contiguous possessions,
context splits, matched ratings, timeout ambiguity/temporal boundaries, foul
exposure, CLI). Tested CSV snapshots of 208853 and 208927; local Parquet
verification still required. Historical coverage not assumed. No tracking,
causal timeout/substitution effects, win probability, true play types or
first/second-chance event split in this patch. Keep the existing possession
profiles for whole possessions with/without OREB. No broad reconstruction audit.
