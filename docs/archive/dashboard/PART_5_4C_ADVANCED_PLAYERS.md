# Part 5.4C — Advanced player statistics

The existing competition/Leaders grid now exposes seven additional player views.
All use published `player_competition_stats` through the same bounded verified
query service. No reconstruction, statistical recalculation, materialization,
new dependency, or change to engine identity is required.

| View | Job | Meaning |
|---|---|---|
| Player shooting & efficiency | players_box | Pooled shooting percentages, eFG, TS, attempt rates |
| Player role & estimated opportunity rates | players_box | Minute-scaled USG, AST, ORB, DRB, TRB, STL, BLK proxies, player TOV and AST/TOV |
| Player production per 40 minutes | players_box | Counting stats normalized to validated minutes |
| Player per 100 · Estimated (box) | players_box | Box possession estimates scaled by player minute share |
| Player per 100 · Reconstructed candidate | players | Candidate team possessions scaled by player minute share |
| Player per 100 · Reconstructed reference-checked | players | Reference-checked team possessions scaled by player minute share |
| Player per 100 · Reconstructed strict | players | Strict team possessions scaled by player minute share |

Every advanced rate is accompanied by its published `*_games` and
`*_denominator` fields (at the right of the grid; present in CSV). GP and
minutes describe general participation, not necessarily the rate sample.
Matched zero-exposure/zero-event games can count toward sample GP. Filter by
both sample GP and exposure as appropriate. Denominators are not universally
counts: TS uses twice weighted shot opportunities; per40 uses seconds/2400;
per100 uses the minute-scaled mean of both sides' possessions. Chart hovers
show the selected rate's matched GP and denominator. Team player-box coverage
is a team-level coverage measure, not individual rate completeness.

No fallback between possession methods. All per100 views are **estimated player
exposure**, even when team counts are reconstructed. Observed on-court event
rates and supported-full possession rates from the oncourt job are separate
and belong in the later lineup/on-court integration. No imputed missing rates
or sample-size qualification by default. Charts continue to rank highest values
first, not necessarily best. Raw values, IDs, receipt and freshness are preserved
by the existing CSV service. Definitions reflect `analytics/player_metrics.py`
and `analytics/player_stats.py`.

## Verification

- Against the supplied 2026-12-10 catalog audit, every projected column was
  found in every recorded live schema variant of the corresponding job/table
  (311 AVAILABLE publications per job; availability is not individual coverage).
- 147 dashboard unit/integration tests enumerated in the build environment:
  119 passed, 28 skipped (missing Dash/AG Grid and DuckDB/PyArrow).
- New tests: 8 passed, 2 skipped. The skipped tests cover a synthetic verified
  publication and UI component integration respectively.
- Browser/real local dataset testing remains required. Run
  `python -m unittest discover -s tests -p "test_dashboard*.py"` and inspect
  competition 208853. Try 3P% with 3P% exposure >= 20, role with sample GP >= 3,
  per40 and all four per100 sources, chart hover and CSV. Strict data may be
  null or unavailable; this must not trigger fallback.
