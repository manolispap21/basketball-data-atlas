# Part 3.1 — Team analytics initial integration

Run from the repository root with its existing environment:

```
python -m unittest discover -s tests -v
python main.py analytics 208853 --teams
```

Optional: `--box-only --csv-only` reads only processed CSVs and writes an isolated diagnostic output. `python -m analytics.pipeline 208853 --teams` is equivalent to the main CLI.

Input: VALID schedule games, per-game processed box_teams.csv and period_scores.csv, partial Parquet snapshot schema 1.0. No raw-data writes or reconstruction. Games lacking valid box pair appear in team_analytics_quality; the competition table only includes teams with at least one valid pair. Box coverage uses completed schedule games; possession source coverage is relative to valid box games. Missing stats are not zeros; aggregate box metrics require complete inputs across the selected games. Team aggregation uses organisation_id within competition, rejects conflicting team IDs. Historical competitions with different schemas or schedule references require explicit testing.

Output: data/analytics/teams/full/parquet/competitions/<competition_id>/ (CSV and Parquet plus manifest). Box-only/CSV-only outputs have separate directories.

All percent columns use 0–100 units. FTr is FTA/FGA; FTM/FGA also provided. TS and estimated possessions use 0.44 (conventional approximation). Rebounds and TO use official box totals; team-only fields are retained separately, not added a second time. AST/FGM is a proxy. Pace is average possessions of both teams per 40 minutes, with verified period duration including OT. Period stats contain score and margin only. Full-game ratings use official points including technical FTs. TOV% uses official turnovers per possession. Competition rates are ratios of sums; no mixing sources, no removing suspect possessions while retaining all points.

Possession source prefixes:
- estimated: conventional box formula, both teams must have positive estimates.
- reconstructed_candidate: complete reconstructed counts, score conservation by side and period incl. technical FT; may have boundary/reference issues. Diagnostic, not certified.
- reconstructed_reference_checked: candidate with valid PBP metadata and no snapshot reference review. Still may have boundary review; not certified.
- reconstructed_strict: STRUCTURAL_PASS, no review possessions, no empty tails, all conservative_candidate flags true. Independent of lineup status. This initial strict policy may have very low coverage; do not rank teams on small subsets.

Expected empty tails are included in candidate counts; without-tail counts are exposed separately for sensitivity, not silently substituted. Reconstructed counts rely on existing snapshot evidence, not proof of true possession boundaries or a complete revalidation of historical team mappings. Team side/official score checks do not prove all historical actor IDs correct. No mass audit or backfill is performed.

Verification in authoring environment: 15 new synthetic tests, EuroBasket 2025 real CSV path (76 games, 152 team-game rows, 24 teams, 608 team-period rows). PyArrow and collectors were not present in the supplied environment; full Parquet path, main CLI with original imports, existing 193 tests and other competitions need local verification. Do not treat this as completion of Part 3.1 until the local full run passes and possession coverage is reviewed.
