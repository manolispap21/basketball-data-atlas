# Part 2.3 — Period-wise lineup reconstruction

Requires the existing substitution module. No changes to Part 1, no new dependencies.

Run `python -m unittest tests.test_substitutions tests.test_lineups -v` and
`python -m scripts.audits.lineup_audit`. Filter with `--competition` and `--game`.
Outputs are under `data/reconstruction/lineups/`: game_audit.csv, period_audit.csv,
and competition/game/event_lineups.csv. Filtered runs produce suffixed audit reports.

## Algorithm and assumptions

* Standard 5-on-5 basketball, roster IDs from box_players, declared starters fixed in Q1.
* For later periods, enumerate starting reference states using first IN/OUT constraints,
  then replay normalized substitutions in original event order. Selected actor events
  (P2, P3, FT, REB, ST, BS, TO, JB with a player ID) must belong to the on-court team.
  FOUL, RFOUL, ASS and other events are not hard constraints in this version because
  the event can be attributed late or concern a bench player. Even the selected codes
  may be miscoded; conflicts are reported rather than silently repaired.
* For regulation periods, prior-period end is compared against the unique candidate, not used to break ties.
  An immediate same-clock assist after a made teammate field goal can resolve an ambiguity.
  In overtime only, the optional `OT_MIN_BOUNDARY_CHANGE` heuristic described below may resolve a tie.
  STARTERS = Q1 fixed and compatible; CONTINUITY = unique later reference state matches
  prior end; INFERRED = unique later reference state differs or prior end unavailable.
  A reference state before full-clock substitutions is not necessarily the actual opening five.
* ACTOR_CONFLICT = substitution-compatible candidates but none satisfy actor constraints;
  NO_TRANSITION_SOLUTION = no substitution-compatible candidate; AMBIGUOUS = multiple clean
  candidates. The whole affected team-period is withheld; the other side and later periods
  can still be resolved. `conflict_event_indices` is the union of actor-conflict indices
  among minimum-conflict candidates, not a proven correction.
* `event_lineups.csv` retains one row per PBP event. Before/after states are sorted player-ID
  tuples serialized as text in CSV (empty = unavailable); use Python `ast.literal_eval`
  if reading these tuple strings. During separate atomic substitution groups, the affected
  side's intermediate before/after states are null by design. Use the first row's before
  and the last row's after. The other side is unaffected. Event index, not clock order,
  determines the sequence. No clock correction, duration, or scoring calculation yet.
* RESOLVED means all team-periods have a unique compatible state under these assumptions,
  not verified minutes or plus/minus or full game-time coverage. PARTIAL means at least
  one team-period is withheld; SKIP means empty PBP; ERROR means invalid input or runtime error.
  Missing events, technical fouls, legal short-handed play and incorrect actor tags may
  require future handling. No automatic substitution repair or fitting official box stats.

## Reference run (102 local games)

90 RESOLVED, 9 PARTIAL, 3 SKIP; 782/792 resolved team-periods (195 STARTERS,
530 CONTINUITY, 57 INFERRED); 6 ACTOR_CONFLICT, 3 NO_TRANSITION_SOLUTION, 1 AMBIGUOUS.
20 tests passed including the previous 10 substitution tests. Real OT not present in sample;
synthetic test only. Stints and independent minutes / plus-minus validation are next.

## Overtime continuity hypothesis (Part 2.5 follow-up)

When strict constraints and matched-assist evidence leave multiple compatible
initial lineups in OT, consider the remaining candidates only if they share
four players, the preceding end state is known, and exactly one candidate
minimizes the number of unrecorded boundary replacements (at most one).
If linked assists contradict all candidates, there is a tie, more than one
unknown slot, no previous state, or the preceding period itself used this
heuristic, abstain. No official seconds, PM or DNP status are used. This is
an assumption about continuity, not an observed substitution or unique PBP
solution. It never changes regulation-period selection. `actor_candidates`
retains the original strict candidate count. `inference_method` records
`OT_MIN_BOUNDARY_CHANGE` in period_audit; event_lineups and stints now include
`inference_method_a` and `inference_method_b`. Strict diagnostic callers can
use `reconstruct_lineups(pbp, box_players, allow_ot_inference=False)`.
The default pipeline enables it; independent validation may still flag FAIL.

Observed four-game OT development sample: all five ambiguities resolved;
all eight team box PM totals agree per player, maximum player time error 1s.
Across 106 games: 95 resolved, 8 partial, 3 skip; 829/838 team-periods resolved.
All regulation initial/final states and statuses are unchanged from the
previous run. This is development-sample evidence, not an out-of-sample test.
