# Part 2.6b — Candidate possession state machine

## Run

From the project root (existing pandas environment):

```powershell
python -m unittest tests.test_substitutions tests.test_lineups tests.test_stints tests.test_reconstruction_validation tests.test_free_throws tests.test_possessions -v
python -m scripts.audits.possession_audit
python -m scripts.audits.possession_audit --competition 208943 --game 127589
```

The audit recomputes free-throw normalization directly from each processed PBP; it does not depend on previously exported trips. No API requests, no changes to Part 1, no box-score fitting. A filtered run writes suffixed aggregate reports; per-game output is refreshed for games selected. The audit exits nonzero on ERROR, not on review flags.

## Semantics

`reconstruct_possessions(pbp)` returns three pandas frames: candidate possessions, an event ledger, and issues. Input is a single game's processed PBP in increasing `event_index` order. A possession never crosses a period. Regulation periods are 600 seconds and OT periods 300 seconds. A monotone elapsed-time envelope handles clock reversals without reordering. No official counts, minutes, or plus/minus are used to choose possession boundaries.

A made FG normally ends the possession unless an and-one is linked. A missed FG or ordinary final FT awaits a rebound or other control evidence. An offensive rebound continues the possession; a defensive rebound ends it. TO/TTO end a possession; ST and BS are auxiliary events (do not double count them). JS with a known award side and JB with an explicit winner inform control. A blank JB/JS winner is recorded as uncertain. A change inferred from incompatible offensive evidence is flagged, not treated as an observed turnover. A gap without a defensible assignment of control is left uncovered.

Ordinary last made FT ends a possession; missed last FT awaits control evidence. Recognized technical FT scoring is separate and does not change control. Recognized retained penalties continue the offense; conflicting previous control is flagged. UNKNOWN penalties remain unknown: their scoring is provisionally assigned to the shooter's candidate possession and their disposition uses subsequent observed control evidence, where available. Unknown technical penalties may consequently be misallocated; do not treat these candidate counts as final. Numbering defects and clock-split continuation are flagged. The normalizer's matched and-ones are supported; a provisional 1–3-second drift rule also links a confirmed ordinary one-shot trip to the same shooter's immediately preceding made FG when there is a matching RFOUL and no intervening live action. This threshold is development-sample based, not a FIBA rule. An unknown same-clock one-shot trip by the same scorer is only an explicitly flagged and-one candidate.

If a period ends with an expected next offense but no observed offensive action, the positive-duration tail is a separate `EXPECTED_TAIL` candidate marked `EMPTY_PERIOD_TAIL`. It is not necessarily a real possession; compare counts with and without these candidates. A zero-duration tail with no actions is not created. Missing end markers are handled at the standard period boundary and unobserved tails are flagged. The model is for completed standard 5-on-5 games, not live, abandoned, or nonstandard-duration games.

## Outputs

`data/reconstruction/possessions/<competition_id>/<game_id>/`

- `possessions.csv`: ID unique within game, offense side, period, start/end clock and game-elapsed time, duration, first/last associated offensive or control event, end boundary event, points (excluding separately identified technical FT), FGA, nontechnical FTA, TO, matched ORB, action count, start/end reason, confidence and flags. First/last event indices are evidence bounds, not a guaranteed inclusive range of every event in the possession. Start/end times are estimates; a `SUPPORTED` label means no attached flags, not ground truth or perfect time resolution. Flags elsewhere in the period may still affect the interpretation. `EXPECTED_TAIL` rows have no observed offense and can be filtered. Zero duration with scoring is allowed.
- `event_possessions.csv`: one row per source event in source order, adjusted and original clock, possession ID where directly assigned, event role, point allocation, score delta for each team and FT penalty type when relevant. A defensive rebound maps to the ending offensive possession; the rebounder belongs to the opposite team. Administrative events, technical FT, and auxiliary events can have null possession IDs; no range-join inference is implied. `point_allocation=POSSESSION` includes missed attempts with zero points. `TECHNICAL` includes made and missed recognized technical FT. Unknown penalties remain tagged UNKNOWN. All score deltas are checked against corrected made_effective and running score. Do not equate event mapping coverage with identification of control at every instant.
- `issues.csv`: each event/possession-level uncertainty flag. Multiple flags can refer to one event or possession; some flags are game-level evidence without a possession ID.

Aggregate `game_audit.csv`, `team_audit.csv`, `issues.csv` are stored under the output root. Candidate counts vs the box estimate `FGA - ORB + TO + 0.44*FTA` are diagnostics only. This estimate is not a possession reference or a fitting target. Candidate seconds count the sum of nonoverlapping candidate durations, including uncertain tails; this is not verified control-time coverage.

Statuses: `STRUCTURAL_PASS` (no issues, score/stat reference checks agree), `REVIEW` (uncertainty flags), `REVIEW_REFERENCE` (at least one reference discrepancy, may also have uncertainty flags), `SKIP` (no PBP), `ERROR` (failure of structure, source alignment, conservation, or processing). None is a certification of exact possession boundaries. The audit checks per-side FGA, FTA, TO conservation against PBP, score allocation, nonnegative nonoverlapping intervals, ID linkage, game and period scores and comparisons against box totals. A PBP/box mismatch is not repaired artificially.

## Development baseline (106 local games)

103 games with PBP; 54,433 ledger events; 16,118 candidate possessions, 670 marked REVIEW (including 170 empty tails); 48 recognized technical FT points outside ordinary possession scoring; 248,009/249,300 candidate seconds. All 103 agree with game and period scores. Five games have TO reference discrepancies (10 team rows), which remain unresolved. 2 STRUCTURAL_PASS, 96 REVIEW, 5 REVIEW_REFERENCE, 3 SKIP; no ERROR. 19 new unit tests, 83 total. All four real OT games are processed. These are development results, not independent gold-standard validation.

## Next

Inspect the expected-side conflicts, unknown penalty disposition, empty tails, and TO reference differences before certifying denominators. In 2.6c use source event IDs to link scoring and terminal events to lineup snapshots/stints; do not assign an entire possession to every lineup that overlaps it. Preserve unknown lineup periods and OT inference provenance. In 2.7 use manual annotated samples and holdout games to validate boundaries, compare possession count and attribution conventions, and define analytics eligibility. No ORtg, DRtg, pace, lineup PPP or RAPM is produced by this module.

## Part 2.7 update

The development baseline above describes Part 2.6b. The engine now marks exact adjacent matched JS/TO/ST sequences as contextual inference (`MATCHED_JS_TURNOVER`); current baseline is 16,109 candidates. See `POSSESSION_VALIDATION.md` for current results and quality gates. Rebuild possession and integration exports after the update.
