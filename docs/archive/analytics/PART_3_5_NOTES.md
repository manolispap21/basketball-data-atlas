# Part 3.5 — Opponent and event shooting analytics

Run `python main.py analytics <competition_id> --opponents`. For historical
box-only analysis add `--box-only`. The output is a separate immutable-input
analytics snapshot under `data/analytics/opponents/{full,box_only}/parquet/competitions/`.
No raw data or reconstruction snapshots are changed.

## Tables

- `opponent_player_{game,competition}_stats`: opposing players' official box
  statistics, keyed by the defending organisation and the opponent organisation
  and player ID. DNP and unknown participation are excluded.
- `opponent_position_{game,competition}_stats`: opposing player totals by
  declared position (PG/SG/SF/PF/C/G/F/UNKNOWN) or by group (G/F/C/UNKNOWN).
  These are independent partitions; never sum across position levels. Per
  represented game means a position bucket had a participating player; per
  covered game divides by all games with a usable opponent player box. Box
  quality and scheduled coverage must be considered separately. Team-only
  rebounds and turnovers are not assigned to a player/position.
- `lineup_shooting_{game,competition,period}_stats`: 2–5 player combinations;
  `players` contains canonical JSON IDs. `onoff_shooting_*`: `player_id` and
  `state` (ON/OFF/MIXED/UNKNOWN). `tactical_shooting_*`: three independent
  partitions (`tactic`, `state`) of the known lineup: declared_center = C,
  two_bigs = at least two PF/C (generic F is ambiguous), three_guards = at
  least three PG/SG/G. UNKNOWN is not NO. These are declared roster labels,
  not tracking-based positions, and do not establish who actually played C.
- `opponent_coexistence_{game,competition}_stats`: shared seconds and
  opponent-player events while both players are on court, both lineups known
  and the shooter's individual shot counts agree with the official box.
  This is coexistence, never identification of the primary defender.
- `opponent_position_onoff_{game,competition}_stats`: opponent player events
  by declared position/group while a specific player is ON or OFF in played
  games. Requires both lineups known and the opponent individual shooting
  reference. The exposure denominator is *opponent player-seconds* (e.g.
  two guards for 10 seconds = 20 guard-seconds), not team seconds. UNKNOWN
  position labels are preserved; team-only events are not assigned to positions.
- `opponent_analytics_quality`: per game/team side gates, known shot/event
  counts, individual/team shooting/rebound/turnover reference indicators,
  supported possession event match counts, and prior lineup quality fields.

Use the Part 3.1 `opp_*` fields and Part 3.3 `lineup_matchup_*` tables for
opponent team totals/ratings and direct five-v-five matchups, respectively.
The new tables supplement rather than overwrite Parts 3.1–3.4.

## Independent samples and rates

`event`: all explicit P2/P3/FT (effective made flag), directional REB/TREB,
and primary TO/TTO events attributed to the actual event lineup. Includes
technical free throws. Stint seconds/points are a separate matching ledger.
No possession rating or possession-based TOV% is computed in this sample.

`supported_full_event_checked`: only supported, non-empty-tail possessions in
reference-checked games, with all segments present, exactly reconciled
points, shots, turnover and offensive rebound totals, and stat-bearing event
links to the correct period and stint. Technical points without a possession
are excluded. A combination must be present in all segments; player ON/OFF
requires a complete known sequence. Tactical states must remain established
throughout; changes are MIXED, ambiguous labels UNKNOWN. `sample_minutes`
measures combined sampled offensive and defensive possession time, not
stint time. Never combine these two samples. This is a more restrictive
sample than the general ratings in Part 3.3/3.4 if event reconciliation fails.

Within each sample: eFG% = (FGM + .5*3PM)/FGA, TS% = PTS/[2*(FGA+.44*FTA)],
FTr = FTA/FGA (percent scale), alternative FTM/FGA, OREB% = OREB/(OREB+opp DREB),
TOV% = TO/possessions, ORtg and DRtg = 100*points/side-specific possessions.
For supported possessions opponent DREB counts only linked events in that
sample. REB/TREB are included when direction is explicit, consistent with team
box totals. Unknown rebound direction is not guessed. Turnover and rebound
reference discrepancies suppress those fields independently of shooting.
Per-player rebound and turnover checks also gate coexistence/position ON/OFF
counts. Missing numerators/denominators remain NaN; ratios are pooled from
additive counts, not averaged across games. A zero denominator yields NaN.
Sample filters should consider games, attempts, possessions and shared time.

## Limitations

No defensive assignment, tracking positions, inferred shot location or true
individual defensive matchup. Part 3.3/3.4 original rating samples remain
available; new shooting/Four Factor tables are separate. No significance
claim follows from descriptive ratings; small samples need filtering. Older
snapshots with conflicting event/team/roster references are excluded from
on-court calculations; box profiles can still be published. No new mass
reconstruction or historical fixes. CSV diagnostic source is for testing only;
normal CLI reads Parquet. The local runtime used for development lacks
PyArrow, so full Parquet round-trip must be confirmed on the user's machine.
