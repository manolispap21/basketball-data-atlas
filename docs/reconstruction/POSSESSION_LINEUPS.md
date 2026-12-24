# Part 2.6c — Possession / lineup integration

Run `python -m scripts.audits.possession_lineup_audit` from the project root.
Optional `--competition`, `--game`, and `--output` match existing audit conventions.
The audit rebuilds the two upstream engines from processed CSVs, not cached results.

## Outputs

`data/reconstruction/possession_lineups/{competition_id}/{game_id}/`:

- `possession_stints.csv`: one row per (possession_id, stint_id) with positive
  time overlap OR at least one explicitly linked possession event. Includes
  elapsed bounds, time share, points, attempts, turnovers, offensive rebounds,
  terminal event link, both lineups and their status/inference method, and
  possession confidence and flags.
- `event_stints.csv`: every source event, its possession link if supplied by
  the possession engine, its stint accounting ID, lineups, status, scoring
  allocation, and clock. Substitution rows are assigned to the outgoing stint
  until the atomic transition completes. This is an accounting convention,
  not a claim that five players were physically present throughout the change.
  Administrative rows without explicit possession membership stay unlinked.
  Technical free throws are preserved here, never reassigned to a possession.
- `possession_coverage.csv`: one row per candidate possession, with segment
  counts, known-lineup seconds/points, full segment coverage, OT inference
  flag, confidence and terminal stint (when supported by the event link).
- `game_audit.csv` in the output root: game-level totals, structural PASS/SKIP/ERROR.

Identifiers are local to the game; use competition_id and game_id in joins.
The data inherits the upstream chronological event ordering and monotone clock.
Unknown lineups stay unknown. A zero-duration segment with linked events is
kept. Purely administrative instantaneous stints without linked possession
activity need not appear in possession_stints, but all source events remain in
 event_stints. Durations are estimated game-clock intervals, not tracking data.

## Denominator policy

Do not count each segment as a possession. Candidate count is the number of
rows in possession_coverage. `time_share` sums to one per positive-duration
possession and is null for zero-duration possessions. It is an optional
exposure weight, not an assertion of actual possession responsibility. A
`terminal_event_link` identifies the stint of an explicitly linked standard
terminal event; it does not give that stint credit for all the possession's
points or actions. Period-end or inferred boundaries may have no terminal
link. Do not mix terminal counts and split scoring in a rating without an
explicit metric definition. No final lineup rating convention is selected.

## Checks

Every source event must map to exactly one stint by source-order range, with
matching period and elapsed interval. Each linked event must belong to a
valid possession in its period and interval. Points must reconcile per stint
(including technical points), and each possession's duration, points, FGA,
FTA, turnovers and offensive rebounds must reconcile over its segments.
Partial lineups and possession flags propagate, and no data are fabricated.
Structural PASS is not an independent proof of correct possession boundaries.
