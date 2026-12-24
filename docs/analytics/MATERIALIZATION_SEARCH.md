# Part 4.6 — Entity access and on-demand scouting

Read-only API in `analytics.materialization.search`. Uses a short exclusive
`AccessSession`, verified live SQLite pointers and Parquet receipts, not legacy
CSV bundles or paths copied out of the global catalog. No reconstruction,
materialization or statistics recomputation. Similarity is computed on demand
using the existing Part 3 comparison function. Source freshness is NOT_CHECKED:
run the planner separately to establish source currency.

## CLI (from project root)

```powershell
python -m analytics.materialization.search players --text Antetokounmpo
python -m analytics.materialization.search teams --text GRE --competition 208853
python -m analytics.materialization.search competitions --text EuroBasket --limit 10
python -m analytics.materialization.search career --player 195895
python -m analytics.materialization.search similarity --target 208853 --player 195895 --mode role --position any --all-compatible
python -m analytics.materialization.search profile --target 208853 --player 195895 --scope COMPETITION
```

`--data-dir` is a global option before the subcommand. `--coverage` on similarity
prints detailed included/excluded competition metadata. `--json` on profile
prints the full report. `--multi-rapm PATH` explicitly opts into reading a legacy
final RAPM bundle through the original validated reader; it is not automatically
selected and is not materialized here. No files are exported by these commands.

## Python API

```python
from analytics.materialization.search import SearchSession
from analytics.scouting_profile import radar_svg
import pandas as pd

with SearchSession('data').open() as s:
    matches = s.entities('players', 'Antetokounmpo')
    appearances = s.career(195895)
    results, details, coverage = s.similarity(208853, 195895, all_compatible=True)
    report = s.scouting(208853, 195895)
    radar = pd.DataFrame(report['radar'])
    svg = radar_svg(radar[radar.chart.eq('role')], 'Role percentile radar')
```

Entities are competition/team entries, not a single row per career; players use
FIBA player_id and teams use organisation_id, not names or competition team_id.
Career returns available entries, not a chronological reconstruction or combined
career totals. Text matching case-folds and removes accents; no transliteration,
fuzzy identity linking or name-based merging. Limit applies after filtering.
Competition search uses the saved catalog metadata with its timestamp, not live
source metadata; refresh the catalog as needed. Entity search reads each current
box-only competition aggregate (one at a time); it does not depend on the catalog
player index being refreshed. Coverage counts all examined competitions before
filtering; unavailable and invalid publications do not become zero-stat rows.

Scouting reads the receipt's policy, metric definitions and cohort metadata,
validates profile/percentile identity and eligibility, and calls the existing
compare/radar/player_rows functions. All-compatible search includes only strictly
compatible cohorts and policies, reporting skipped competitions; no implicit
cross-sex/age/category comparisons. Results can contain multiple competition
observations of one candidate; the target identity is excluded everywhere.
Optional scouting sections use verified same-competition full analytics only;
no silent fallback to opponents_box or legacy exports. Sections report missing,
empty, unavailable or invalid data distinctly. Competition RAPM remains selective
and may be not materialized. Default radar is COMPETITION; POSITION_FAMILY and
POSITION_EXACT are supported. Similarity within a profile defaults to same-
competition/family; separate similarity query supports wider compatible scopes.

No persistent cache yet; session reuses receipt verification only. Performance
at full dataset scale and dependency/source freshness audit are deferred to 4.7.
The search package does not change the existing engine fingerprint.
