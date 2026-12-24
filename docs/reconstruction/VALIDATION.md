# Part 2.5 — Lineup validation

This update requires the previous substitutions, lineups and stints packages.
It replaces `reconstruction/lineups.py` and `tests/test_lineups.py`, and adds
`reconstruction/validation.py`, `scripts/audits/validation_audit.py`,
`tests/test_reconstruction_validation.py`, and this file. No Part 1 files change.

## Secondary assist evidence

When more than one candidate satisfies the original substitution and actor
constraints, an immediate `ASS` after a made `P2` or `P3` for the same team,
period and clock, with a different identified player, is additional evidence.
The candidate must satisfy all such evidence, and exactly one candidate must
remain. Otherwise the period stays ambiguous. This is not a general hard
constraint: no already resolved period is changed and no actor conflict or
inconsistent substitution is overridden. `PeriodResult.inference_method` is
`MATCHED_ASSIST` for this path; `inference_event_indices` records the source
assist events and `actor_candidates` retains the count before secondary evidence.
Official minutes and PM never enter the candidate solver.

## Validation

```
python -m unittest tests.test_substitutions tests.test_lineups tests.test_stints tests.test_reconstruction_validation -v
python -m scripts.audits.lineup_audit
python -m scripts.audits.stint_audit
python -m scripts.audits.validation_audit
```

The validator rebuilds stints and checks period scores, final scores, elapsed
coverage, lineup membership/cardinality, player conservation and box-score
reference agreement. It checks raw metadata (if available) against the final
score and period, and requires completed/result/statistics/PBP statuses for
verification. Historical `CLOS` is accepted as a completed status if the other
conditions agree. Reference minutes must be complete, integral and in range,
not all positive values divisible by 60 (a coarse-precision warning heuristic),
and consistent in aggregate within `roster_count * tolerance_seconds`.
Reference PM must be complete, integral, bounded by the game score, and sum to
five times the team's score differential. A reference can be unreliable even
if it passes these plausibility checks.

- `VERIFIED_EXACT`: both teams complete, acceptable references/metadata, exact seconds and PM.
- `VERIFIED_TOLERANCE`: same but player seconds differ by at most configured tolerance (2s default); PM must still match exactly.
- `PARTIAL`: one or more unknown side-periods, no detected failure in available checks.
- `REVIEW_REFERENCE`: full reconstruction, but insufficient/inconsistent references or source metadata.
- `FAIL`: usable reference mismatch or player conservation failure.
- `ERROR`: structural inconsistency or exception, reported with details.
- `SKIP`: no PBP.

Clock adjustments/tail extrapolation/missing markers are independent flags.
Use verified statuses plus the absence of unwanted flags for conservative
analytics filtering. These are quality categories, not proof of every lineup.
For partial teams, residual official seconds must be within [-tolerance,
unknown_seconds+tolerance], and residual PM within [-unknown_points_against,
unknown_points_for]. Passing these necessary bounds does not resolve a lineup
or justify full-game statistics. The validator does not fit box scores.

Reports: `data/reconstruction/validation/{game_quality,team_quality,player_quality,unresolved_periods}.csv`.
Filter with `--competition ID`, `--game ID`; filtered reports have their own
suffix. `--tolerance-seconds 2` is the default. FAIL/ERROR return a nonzero exit
code; partial/reference review are visible but do not abort the batch.

## Observed results for original 102-game fixture

- 42 unit tests pass; 91/99 PBP games structurally complete, 8 partial.
- 76 exact, 14 tolerance, 1 reference review (9604/73932: raw PBP status EMPTY), 8 partial, 3 skip, no FAIL/ERROR.
- 2215 comparable player-game records: 2164 exact seconds, all within 2s; all PM exact.
- No remaining ambiguity; 6 actor conflicts and 3 impossible substitution sequences.
- 3,126 comparable immediate same-clock assists in previously resolved periods matched the reconstructed players (3,163 qualifying rows total). The ambiguous 122982 Q4 A resolves with matching assist evidence and independent exact box comparisons.

## Real overtime fixtures — tested

The four games 208210/102060 (OT1), 208210/102087 (OT2), 208943/127101
(OT1) and 208943/127089 (OT3) were collected and independently compared
with their official box scores. Five previously ambiguous OT team-periods
are now inferred with the marked continuity hypothesis (see LINEUPS.md).
The first two games are VERIFIED_EXACT; the latter two VERIFIED_TOLERANCE
(maximum 1s across these four games; all player PM exact). The heuristic
never uses reference minutes or PM for selection. It was designed using
these fixtures, so future OT games should be held out for further evaluation.

The `ot_boundary_inferred_team_periods` column in game_quality and
team_quality counts the periods using this heuristic. For strict analyses,
filter the corresponding game/team or individual stint rows by provenance
in addition to reference-verification status. A verified status reflects
box-score agreement, not direct observation of every lineup.

106-game result: 78 VERIFIED_EXACT, 16 VERIFIED_TOLERANCE, 8 PARTIAL,
1 REVIEW_REFERENCE, 3 SKIP, no FAIL/ERROR; 2310 comparable player rows,
2251 exact time, all within 2s, all PM exact. 49 unit tests pass.
