# Part 5.4B — Advanced team statistics

The existing interactive statistics panel, on competition profiles and Leaders, now offers five additional datasets. Competition profile IDs are read-only in the control. The table dropdown replaces radio buttons as the number of views grows. All existing grid, filters, receipt checks, charts and bounded CSV output are reused; the engine, registry, datasets and dependencies are unchanged.

| View | Job | Source |
|---|---|---|
| Team ratings · Estimated (box) | teams_box | estimated |
| Team ratings · Reconstructed candidate | teams | reconstructed_candidate |
| Team ratings · Reconstructed reference-checked | teams | reconstructed_reference_checked |
| Team ratings · Reconstructed strict | teams | reconstructed_strict |
| Team Four Factors & shooting (box) | teams_box | pooled box plus estimated turnover rate |

All query `team_competition_stats` with explicit columns and exact competition ID. No fallback between methods. Estimated possession counts use FGA − ORB + TOV + .44 FTA; candidate counts pass the engine's structural and score checks but may include reviews/empty tails. Reference-checked adds the source/reference gate; strict adds conservative boundary eligibility. Ratings use points and possessions from matched eligible games. Pace uses a timed subset. Rating coverage uses eligible box GP as denominator; box coverage is relative to scheduled completed games. Box and full jobs have distinct receipts; do not assume an identical sample or publication. Strict zero sample is not a zero rating. Keep unavailable metrics null.

Four Factors convention: eFG%, TOV per estimated possession, ORB%, FTM/FGA; display FTA/FGA separately. Opponent metrics describe opponent offenses. Box and estimated-possession input samples may differ. No composite score or recalculation. All percentages use the 0–100 scale; PPP has three decimals for display. Charts rank highest values first, not necessarily best values (e.g. low DRtg is preferable), and show sample counts for ratings. Grid default sort is descending NetRtg or eFG%, with organisation ID tie-break. Users can sort DRtg ascending and filter rating GP/coverage. CSV retains original column names and precision and receipt metadata. Source freshness is not checked by these reads.

## Verification

The five views' requested fields were checked against all live schema variants in the supplied dashboard_catalog_audit.json (311 AVAILABLE publications per job at audit time). This validates recorded schema compatibility, not current live availability or source freshness. Dashboard tests run in development container: 137 total, 111 pass, 26 skip (missing Dash, AG Grid, DuckDB, PyArrow); 7/9 new tests ran, 2 skipped. Three Node.js PPP formatter assertions passed. No actual browser or local production dataset verification here.

Apply after 5.4A and its test fix. Stop server, extract patch, run `python -m unittest discover -s tests -p "test_dashboard*.py"` (137 expected, no skips if required dependencies are installed). Start `python -m dashboard`. Open `/competitions/208853` and `/competitions/208943`. Select each new view, click Load / reload table. Verify sample counts, coverage, missing values, numeric filters, DRtg ascending, charts and CSV. Compare estimated and reconstructed results without assuming samples match. Test a competition without a full teams publication: no silent fallback. Browser chart uses highest-first regardless of table sort. All existing charts and exports stay bounded (15 and 1000 rows). Full regression before completing 5.4.
