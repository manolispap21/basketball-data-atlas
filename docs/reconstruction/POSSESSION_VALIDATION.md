# Part 2.7 — Possession quality and boundary audit

## Run (from project root)

```powershell
python -m unittest tests.test_substitutions tests.test_lineups tests.test_stints tests.test_reconstruction_validation tests.test_free_throws tests.test_possessions tests.test_possession_lineups tests.test_possession_validation -v
python -m scripts.audits.possession_audit
python -m scripts.audits.possession_lineup_audit
python -m scripts.audits.possession_validation_audit
```

The audit recomputes from processed PBP, not cached possession results. No API calls, additional dependencies, or box-score fitting. Optional `--competition`, `--game`, `--output` work as in earlier audits. Exit nonzero on FAIL/ERROR; review is deliberately not failure.

## Boundary improvement

An adjacent JS -> opposing TO/TTO -> ST by the JS side at the same clock within the same period, with an explicit JS description (`Alternating possession gained` or `jump ball situation; throw-in`), is treated as one control-change sequence. JS is auxiliary, the recorded turnover is the terminal event, and all three source rows are retained. The turnover possession is marked `MATCHED_JS_TURNOVER` and the ledger JS role is `JS_TURNOVER_AUXILIARY`. This is a conservative contextual hypothesis, not verified by video. No rule is applied to unmatched JS or an intervening event. On the development sample: 50 matched sequences, 9 fewer candidate possessions, 50 fewer EXPECTED_SIDE_MISMATCH rows, 41 fewer CONTROL_AWARD_MISMATCH rows, 456 additional candidate seconds. No score/TO changes. Two regression tests exercise matching and nonmatching sequences.

Example 208853/122972 Q1: source events 14 (A missed P3), 15 (B defensive team rebound), 16 (A alternating possession gained), 17 (B turnover), 18 (A steal), 19 (A turnover). Events 16–18 share 8:15. Assign the B possession ending at 17, not a second B possession after a presumed award at 16. The exact physical control sequence is not directly observed. A different case 208853/122983 events 379–383 shows a missed shot, block, JS award and then a team rebound; leave this separately flagged, not merged by the new rule. 208853/122964 events 457–462 has a missing rebound/control transition plus a contradictory rebound label; no invented correction. 208210/102060 events 11–15 has two undescribed FTs followed by the other team's shot; consistent with ordinary FTs but penalty type cannot be established. These are targeted source checks, not a random or gold-standard validation sample.

## Quality outputs

Under `data/reconstruction/possession_validation/`: `game_quality.csv`, `team_quality.csv`, `period_quality.csv`, `possession_quality.csv`, `unknown_ft_trips.csv`, `issue_context.csv`. Filtered runs write suffixed files. The context report contains windows of up to nine source events around each issue (not manual annotations). Recompute possession and integration exports after an engine update; possession IDs can change. Join quality to coverage by competition_id, game_id, period_number, possession_id only after recomputation.

Checks: source identity/order and shot value, per-possession event interval/point/FGA/FTA/TO/ORB conservation, valid explicit terminal event type and side, durations, overlap, game/period scores, FGA/FGM/FTA/FTM/TO vs box, PBP metadata. The period-level alternation alert is diagnostic: adjacent candidate possessions with the same offense or absolute side count difference >1 may reflect real retained-control situations or missing events. It is not proof of an error and does not change counts. `period_context_review` propagates any issue or alternation alert to all possessions in that period for an intentionally strict sensitivity filter. `conservative_candidate` additionally excludes games with reference or structural problems and direct flags. This is not a probability or recommended default denominator: dropping possessions selectively can bias ratings. Use complete candidate counts for exploratory aggregate metrics with uncertainty reports, not the clean subset as a replacement denominator. `ppp_including_tails` and `ppp_excluding_tails` include recognized technical points in total team scoring and differ only by the expected-tail convention; neither is an accuracy bound. Unknown FT penalties remain UNKNOWN; 219 trips. No invented turnovers. No independent video labels or holdout games; development counts cannot establish accuracy of every possession. A separate holdout/manual benchmark is needed for measured boundary accuracy.

## Development baseline

106 games: 103 PBP; 16,109 candidate possessions, 670 direct REVIEW, 3,881 conservative candidates, 419 periods (77 alternation alerts; 16 absolute side-count differences >1; 33 periods with unlinked issues), 170 expected tails (15,939 without). 5 REVIEW_REFERENCE, 96 REVIEW, 2 STRUCTURAL_PASS, 3 SKIP; no FAIL/ERROR. 54,433 events; all 103 game/period scores match. 10 team TO discrepancies in 5 games; no FGA/FGM/FTA/FTM reference discrepancies. Integration PASS 103, SKIP 3, 18,278 segments; 15,761 fully known lineups; 15,104 supported and fully known. 106 total unit tests. No modifications to Part 1.
