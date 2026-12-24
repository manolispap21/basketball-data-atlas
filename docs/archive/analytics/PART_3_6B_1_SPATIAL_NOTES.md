# Shot spatial analytics — empirical frame v1

This patch extends `--shots`; no raw or reconstruction files are modified.

## Provenance and limitations

- FIBA Official Basketball Rules 2024, art. 2, diagrams 1 and 3:
  https://assets.fiba.basketball/image/upload/documents-corporate-fiba-official-rules-2024-v10a.pdf
  Court width 15 m, half length 14 m, hoop centre 1.575 m from baseline,
  three-point radius 6.75 m, straight lines 6.60 m from centreline, paint
  half-width 2.45 m and depth 5.80 m.
- sportsdataverse game-page parser docs describe transverse native pixel x,
  y increasing from baseline, common basket near (139,25); scale unverified:
  https://py.sportsdataverse.org/docs/fiba_hub/reference/fiba_gamepage
- We observed native x spanning 0–280 in the supplied FIBA OVR/FLS samples.
  The proposed model assumes a 280-unit width and isotropic scaling:
  x=(native_x-140)*15/280, y=native_y*15/280. It is empirically consistent
  with observed 2/3 point labels, **not an authoritative pixel-to-metre map**.
  The orientation of the physical left/right sideline is unverified.
- The alternative sensitivity scenario uses x=(native_x-139)*15/278,
  y=(native_y-25)*15/278+1.575. The absolute difference of distances between
  these two scenarios is NOT an error bound or confidence interval.
- No exact geometry for shots outside the calibrated half court. Raw facts
  are always retained. No assignment of free throws to a shot location.

## Eligibility

For each verified event game, require a consistent OVR or FLS system in the
schedule and facts, a dated 2012+ Basketball game (modern rules), at least
30 located in-half shots and at least five of each shot value, >=95% of
located shots within the half, >=95% exact 2/3-point boundary agreement,
<=3% large conflicts (signed boundary score inconsistent by >0.35 m).
These are conservative engineering heuristics, not statistical guarantees.
Sparse games and unverified systems retain original shot profiles only.
This does not certify coordinate calibration for the full historical dataset.

## Fields and aggregation

`shot_events` adds empirical estimated coordinates in metres (x from court
centreline, y from baseline), horizontal floor distance to hoop, signed
three-line boundary score, alternative-scenario distance difference,
nominal geometry zone, sensitivity-stable zone and distance band, status.
Shot value/made/points and native x/y are never modified. The signed boundary
score is not the true shortest distance to the composite line near the join.
Large mismatches and points outside the half have no estimated coordinates
or distance. Near-three-line shots are flagged; their official shot value
is still used. Distances are estimates of charted locations, not tracking.

Zones: RIM_1_5M (radial analytic convention, not the no-charge arc),
PAINT_NON_RIM, MID_RANGE, CORNER_3, ABOVE_BREAK_3. The corner/arc join is
1.415 m in front of the hoop (sqrt(6.75^2-6.60^2)). Nominal zones are assigned
using recorded shot value; `geometry_zone` is UNKNOWN if the alternate
mapping changes the category or fails the tolerance/bounds check. Distance
bands are likewise sensitivity-filtered. UNKNOWN is a real bucket, so all
attempts/makes/points reconcile to the original totals in each dimension.

`shot_profile_*`: new GEOMETRIC_ZONE and DISTANCE_BAND dimensions; existing
ZONE remains source-declared. Added spatial_fga, distance_sum_m_est,
mean_shot_distance_m_est, spatial_coverage_pct. Means are weighted by located
attempts, not averages of game means. To avoid double counting, filter one
dimension and one population/direction at a time.

`shot_spatial_calibration`: one row per scheduled game, frame eligibility,
reason, counts, agreement and tolerance diagnostics. `shot_analytics_quality`
adds spatial coverage and large-conflict counts by team-game.

## Local validation

96 games from EuroBasket 2025 and U16 Women Division C 2025 passed the
empirical frame gate. Exact boundary agreement: 9604/9614 and 2796/2799
in-half shots; 7 and 1 large conflicts. 9607 and 2798 shots have estimated
distance; stable zone coverage 9268/9626 and 2703/2799. All original field
goal counts and points were conserved in each profile dimension. 119 tests
available in the development bundle passed (12 new). CSV diagnostic path
was exercised; PyArrow not available in the development environment.
Full local suite expected 312 tests. Run `python main.py analytics 208853
--shots` and repeat for 208927 after installing patch.
