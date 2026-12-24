# Part 3.8A — Player comparisons and shooting benchmarks

Run from the project root (no reconstruction, no network):

```powershell
python -m analytics.scouting 208853
python -m analytics.scouting 208927
```

The CLI uses the current validated processed box scores and `build_player_tables(..., box_only=True)`;
there is no dependence on RAPM, reconstruction or an already published player analytics snapshot.
It checks the completed VALID/CLOS schedule against the two quality records per game, and requires
Basketball discipline metadata. No other analytics tables are changed. CSV output only in this stage.

## Output

`data/analytics/scouting/csv/competitions/<competition_id>/`:
- `scouting_player_profiles.csv`: one player per competition, raw selected rates, matched numerators,
  denominators and game coverage, eligibility reasons, metadata, relative shooting and TSA.
- `scouting_player_percentiles.csv`: one player/metric/scope row, with peer count, direction,
  interpretation, value, percentile and status (missing or ineligible ranks are blank).
- `scouting_shooting_benchmarks.csv`: pooled TS/eFG reference and sample coverage.
- `manifest.json`: schema, scope, timestamp, policy, minimum metric denominators, output row counts.
  Tables staged first, manifest published last. A missing manifest is not a valid published result.

## Comparison population

One player/competition (not one player-team row); players changing teams are pooled using the original
matched game components, with all played organisation IDs and the worst participating team-side coverage
recorded. `organisation_id` is blank for multiple teams. DNP and unknown participation are excluded
from rate totals by the existing player engine. No name-based joins or position inference.

Default filters: 3 played games, 60 reported minutes, >=80% coverage of minutes observations, player
box team sides across the competition, player box games for represented teams, and each metric's matched
games. Per40 additionally requires >=60 matched minutes; the underlying engine uses verified minute
references for these components. Estimated opportunity rates require >=80% verified minutes games.
Shooting thresholds: TS >=30 equivalent attempts (FGA + .44 FTA), eFG >=25 FGA, 2P >=20 2PA,
3P >=15 3PA, FT >=15 FTA. The other metric thresholds are in the manifest. These defaults are
heuristics, not statistical guarantees. CLI overrides: `--min-games`, `--min-minutes`,
`--min-coverage` (fraction), `--min-peers` (at least 2). Attempt thresholds fixed for this version.

Peer scopes: competition, broad position family G/F/C, exact reported position code
(PG/SG/G/SF/PF/F/C). Exact code G or F is not inferred to mean PG/SG or SF/PF. Family requires
consistent mapped observed positions; conflicting or unmapped positions do not receive position ranks.
At least 80% of played games must have a mapped position at the default threshold. Missing position
never prevents a competition-wide rank. Minimum peer pool: 10 including the player. Ties use average
rank; percentile = 100 * (average rank - 0.5) / peer count. Lower turnover rates rank higher; high
volume/role percentiles describe style, not necessarily quality. No universal composite player score.
Gender, age, season, discipline, zone and type are labels; no cross-competition pooling in this stage.

## Relative shooting

The reference includes **all** available played player observations with matched shooting components,
not just the ranking-eligible players; it includes the subject's own observations. Aggregate ratios
use summed numerators/denominators, never an unweighted mean of player percentages. Benchmark withheld
if team-side or paired shooting player-game coverage is below policy, or exposure is zero. It is an
observed-player-box benchmark, not an imputed complete competition total.

- Relative TS / eFG = player percentage minus competition percentage, in percentage points.
- True Shooting Added (points) = matched points - (competition TS / 100) * 2*(FGA + .44*FTA),
  using the player's matched TS denominator, not unmatched box totals.
- Relative results and TSA withheld if the corresponding player metric or benchmark is ineligible.

The underlying estimated usage, assist, rebound and block rates are still box opportunity proxies,
not observed on-court rates. Later stages integrate actual on-court, on/off and RAPM results explicitly
with their own availability, opponent context and similarity. No positional adjustment or strength of
opponent is implied by these competition percentiles.

### Compatibility hotfix

Count mapped positions directly from non-null observations (empty played-game sets return zero),
independent of pandas string reduction behavior. Construct derived columns in batches to avoid
DataFrame fragmentation. No metric, gate, schema, or output path changes. Added regression tests
for empty/nullable position arrays and a DNP-only player, including a fragmentation warning check.
