# Part 3.8C — Player similarity and relative cross-competition comparisons

Run after Part 3.8A has published scouting profiles/percentiles. No reconstruction, new dependency or RAPM training required.

```powershell
python -m analytics.player_similarity 208853 196610 --mode role --top 10
python -m analytics.player_similarity 208853 195895 --mode role --top 10
python -m analytics.player_similarity 208853 196610 --mode production --all-compatible
python -m analytics.player_similarity 208927 280920 --mode role --all-compatible --top 5
```

The first two positional arguments are competition and FIBA player IDs. `--competition ID` is repeatable and explicitly adds an already published scouting competition (incompatible or missing data raises an error). `--all-compatible` searches only previously published 3.8A bundles and reports skipped competitions. Both include the target competition. To include a new competition, run `python -m analytics.scouting ID` first. The default comparison is one competition. `--position family` (default), `exact`, or `any` controls the position filter; unknown positions excluded unless `any`. `--min-feature-coverage 1` requires all features instead of the default 0.8. `--top` controls results count. `--data-dir` overrides the data root.

## Method

- Role: estimated USG%, 3PA/FGA, FTA/FGA, estimated AST%, estimated OREB%, estimated DREB%. These are statistical role proxies, not observed play types or movements.
- Production: points, assists, total rebounds, steals, blocks per 40, TS%, TOV%. Not a holistic ability rating. No additional weighting based on estimated skill.
- Use published COMPETITION percentile per feature (not position-normalized percentiles). Both observations must meet 3.8A eligibility, and at least ceil(0.8 * feature count) dimensions must be eligible for both: 5/6 role or 6/7 production. Default position match requires the same declared family and 80% position coverage under the default upstream policy. No reclassification of provider positions.
- Equal-weight root mean squared percentile gap across the fixed dimensions. A missing dimension incurs a fixed 50 percentile-point gap, not an imputed value. Score = 100 - distance, a descriptive index, **not** a probability or calibrated percentage of similarity. Missing penalty, equal weights and thresholds are heuristics, not empirically fitted. Deterministic order: distance ascending, shared feature count descending, competition then player ID ascending.
- Cross-competition candidates require exact match on gender, age category, team type, discipline, official status, zone and competition category; complete cohort metadata and equal 3.8A policies/metric definitions. Season may differ. Even this does not establish equal league quality. Comparisons are of relative within-competition profile, not absolute talent or transfer predictions. No cross-age, cross-gender, club-to-national-team or cross-division mixing by default. Competition-category codes are only a metadata proxy for level.
- One candidate observation per player/competition (the same candidate player may appear in multiple seasons). All observations of the target identity are excluded. FIBA provider IDs only. Query-level search avoids materializing all possible pairs. Same-player longitudinal comparisons are outside this module.
- Excluded rows are counted by reason; source manifests and parameters are recorded. Input publication freshness is not checked against the raw source: rerun 3.8A when underlying data changes. Output results are retrospective, not pregame forecasts.

## Output
`data/analytics/player_similarity/csv/queries/<competition>_<player>_<mode>_<position>_<query_hash>/` contains `similar_players.csv`, `similarity_feature_details.csv` (matched raw values, percentiles and gaps for each feature), `manifest.json`. Manifest published last. Query hash includes competition set, top count and min feature coverage; rerunning the same query replaces its outputs. No source analytics modified.

## Verification
12 new regression tests, plus existing 12 scouting and 10 schedule-strength tests passed locally (pandas 2.2.3). Actual published EuroBasket 2025 and U16 Women Division C queried successfully. Doncic role: 75 eligible candidates, top Deni Avdija (81.874); Giannis role: 60 eligible candidates, top Alperen Sengun (91.863); Koukouri role: 24 eligible candidates. Positions are those of the provider, so some may differ from conventional scouting positions. Incompatible real competition excluded. Cross-compatible multi-competition query verified on synthetic fixtures only; no second compatible full real competition available in this environment. Full project and pandas 3.x execution still need local verification.
