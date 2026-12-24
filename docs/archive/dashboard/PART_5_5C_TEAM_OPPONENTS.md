# Part 5.5C — Team opponent and tactical analysis

Team edition pages gain a lazy `Opponent & tactical analysis` section. The user selects a view and clicks Load / reload; after the first load, changes in view reload the first page. Previous / Next read 50 rows at a time through the same QueryService, with exact competition and organisation filters and verified publication receipt checks between pages. No materialization or data writes. No cross-request result cache. Missing/invalid/unavailable coverage prevents display of rows; empty data are not interpreted as zero statistics. No external dependencies added.

## Sources and interpretation

- `opponents_box / opponent_position_competition_stats`: separate declared-position and G/F/C group views. UNKNOWN remains visible. Represented games count games with a played opponent in that bucket; covered games count the team’s games with opponent played box rows. Per-covered-game and per-represented-game rates answer different questions. Player seconds are summed opponent player exposure, not team elapsed time. These are box-score profiles, not defensive matchups. Do not sum declared and grouped buckets together.
- `opponents_box / opponent_player_competition_stats`: opponents' played box production against the selected team, ordered by total points; stable opponent organisation/player identifiers link to corresponding edition profiles. Per-game rates use represented games for that player.
- `opponents / tactical_shooting_competition_stats`: separate `event` and `supported_full_event_checked` views. Tactics are declared_center (C only), two_bigs (at least two PF/C), three_guards (at least three PG/SG/G). Unknown positions may prevent classification. YES/NO/UNKNOWN/MIXED are preserved; tactics overlap. Event rows use attributed shot events, stint minutes and score differential; they do not have possession-based ratings. Possession rows use supported, non-empty-tail, event-reconciled full-five possession samples. Changes in tactical state within a possession may produce MIXED. Possession sample minutes are the sum of offensive and defensive possession seconds, not stint minutes. Do not compare unlike samples as identical. No causal inference.
- Tactical queries request shared raw columns because empty publications omit derived rates. Display-only shooting percentages, minutes, plus/minus and ratings reproduce the engine's `add_event_rates` formulas using the published totals. Zero denominator and missing input produce null; no fallback. Tests compare against the engine itself.
- `shots / shot_profile_competition_stats`: separate OFF (team shots) and DEF (opponent shots) views; TEAM rows only, one dimension per view (source zone, shot style, value, estimated geometric zone, estimated distance band). No double counting across dimensions, lineup or on/off profiles. Free throws are excluded. The attempt share denominator is per source statistic system, direction, team and dimension. Show location coverage, spatial coverage, represented games and estimated mean distance. Do not merge systems or infer missing locations. UNKNOWN remains visible.

## Scope and limits

15 fixed views; no extra per-game or W/L tactical filters, custom lineup group definitions, interactive charts, CSV export or AG Grid sorting on these new tables yet. The broader tactical lineup/on-off/coexistence analysis belongs in 5.8. Shot location scatter/court rendering is not included. Independent views can read different publications following an update; reload after updates. No new claims of full-schedule coverage. Catalog audit from Dec 10: required query/filter/order columns checked across all recorded variants, including empty tactical schema. Browser and actual local-data tests remain for Windows. No modifications to engine or previously materialized tables.

## Test and run

```
python -m unittest discover -s tests -p "test_dashboard*.py"
python -m dashboard
```

Expected suite: 189 tests, all passing on the existing Windows environment if dependencies are installed. In build environment 155 passed, 34 skipped (missing Dash/AG Grid and other existing optional dependencies). New tests: 9 passed, 2 skipped. On team page select the new views; compare opponent box profiles, declared vs grouped positions, both tactical samples, shot directions/dimensions, and coverage on an older edition. Check pagination and links. Full regression at 5.5D.
