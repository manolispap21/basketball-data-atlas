# Part 3.8D — Unified scouting profiles

## Scope and usage

Run after Part 3.8A for a competition. Optional published analytics from earlier
parts are read, never rebuilt. There is no raw-data or reconstruction modification.

```powershell
python -m analytics.scouting_profile 208853 196610
python -m analytics.scouting_profile 208853 195895 --scope POSITION_FAMILY --multi-rapm "data/analytics/rapm_multi/senior_men_nt_final"
python -m analytics.scouting_profile 208927 280920 --scope POSITION_EXACT
```

`--scope` selects COMPETITION (default), POSITION_FAMILY or POSITION_EXACT for
the two radar charts. Similarity remains the 3.8C competition-wide percentile
method with the family filter; it is not silently changed by radar scope.
`--top` controls each similarity list (default 10). `--data-dir` overrides the
normal config data root. A later run for the same player, competition and scope
replaces the preceding report (even if other options change).

Output: `data/analytics/scouting_profiles/players/<competition>/<player>/<scope>/`.
Open `scouting_profile.html` in a browser. The report is self-contained and
needs no network, server, matplotlib or new packages. It includes a compact
summary, role/production radar charts, source availability, expandable source
tables and the complete 3.8A profile. `scouting_profile.json` preserves the full
source rows, policies, metadata and source manifest hashes. `radar_percentiles.csv`
contains the selected axes, values, denominators of peer rank (peer count),
eligibility and percentiles. Two standalone SVGs can be reused by a later UI.
The output manifest is written last and records file SHA-256 digests.

## Source contracts

The mandatory source is the 3.8A scouting publication. Optional sources are the
3.8B strength publication and existing lineup, on/off, on-court, rotation,
clutch, shots, playmaking, assist network, opponent shooting/coexistence,
foul exposure and competition RAPM publications. The multi-competition final
RAPM path is explicit and must have matching gender, age, team type, discipline
and official status. Its model windows/as-of date remain distinct from the
competition date. The player identity is matched by FIBA player ID, not name.
Multi-team and multiple sample rows are preserved rather than averaged.
Opponent coexistence does NOT identify direct defensive assignments.

Optional engines prefer the published full/parquet directory, reading the CSV
copies declared in its manifest. If absent, the full/csv directory is checked.
A diagnostic reconstruction source is refused by default. `--allow-diagnostic`
is only for testing and explicitly marks those sources as diagnostic. No
automatic fallback from a malformed publication occurs. Missing publications
or no rows for the player are reported distinctly. Available means rows exist,
not that every metric within them is eligible. Individual source statuses,
exposure and missing values are retained. Source manifest identities, row counts
and known competition keys are checked; existing upstream manifest formats do
not provide comprehensive source table hashes, so this is not a full freshness
or integrity audit. Regenerate upstream analytics after underlying data changes.

The radar charts are percentiles, not a player grade: role axes describe
statistical tendencies; production axes combine several output metrics. Low TOV%
is oriented so a higher percentile means lower turnover rate. Unknown/ineligible
axes are null, labelled N/A, and the polygon is not closed when any axis is missing.
No imputation. A legitimate zero percentile remains a plotted zero. The report
does not compute an overall score, translate across competition levels, or
claim predictive player value. Similarity within this report is local to the
competition; use `analytics.player_similarity --all-compatible` for the separate
cross-competition search. No all-pairs materialization.

## Tests

9 new tests: full and incomplete radar, duplicate axes, identity selectors,
missing/diagnostic publication behavior, row count checks, RAPM cohort gate,
position-scoped HTML/JSON publication and ineligible player report. The synthetic
fixture imports the existing `test_player_similarity` fixture via unittest
discovery. Real CSV checks: EuroBasket 2025 Doncic and Antetokounmpo; U16 Women
Division C Koukouri with all available optional diagnostic analytics (recomputed
from the existing snapshot only for local integration testing); four final RAPM
rows matched for Antetokounmpo from the supplied final RAPM archive, and rejected
for the incompatible U16 cohort. Production path on Windows and pandas 3.x
still requires local user verification. No source Parquet was read in this
container's integration checks.
