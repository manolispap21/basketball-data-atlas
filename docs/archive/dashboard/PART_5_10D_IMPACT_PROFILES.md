# Part 5.10D — Combined player impact profiles and comparisons

## Entry points

- Player detail: **Combined player impact profile** → Load impact profile.
- `/compare`: use the existing player search and choose two to four exact player/team/edition entries; expand **Compare player impact** and press **Compare selected player impact**. The traditional comparison remains unchanged.

## Data contracts

The service uses a single bounded, verified AccessSession per action. It reads the edition RAPM summary and ratings (including published uncertainty) once per distinct edition using the existing complete-table reader, with its 2,000-row cap. It validates model exposure totals and coefficients using the existing single-edition validator, and checks uncertainty using the existing reliability validator. It reads exact team/edition/player ON/OFF and on-court production rows, with a two-row duplicate detection limit. Repeated publication receipts within a job/edition must agree. No reconstruction, model fitting, source changes, or new materialization.

The RAPM/APM row has player/edition identity, while the two team-dependent rows retain player/team/edition identity. Model coefficients and bootstrap intervals are not a common ranking across editions or disconnected components. A repeated player/edition across teams intentionally repeats the same RAPM estimate; this is explicitly flagged. No overall score is calculated. Missing publications or player rows are shown separately with coverage and receipt information; missing values are never turned into zeros. An inconsistent result fails closed rather than rendering a partial comparison.

ON/OFF uses the supported-full method; minutes and plus/minus are event/stint based. Individual production uses the published matched supported-full event-checked samples. Ratios and ON/OFF net differences are checked against the source components; observed metric-specific denominators and game counts are available in a details section. RAPM defensive sign differs from conventional defensive rating. The sample universes need not agree across families. Multi-competition estimates remain in the existing RAPM explorer; full model-validation tables remain in the existing RAPM sections. There is no new fitting, ranking, or uncertainty chart.

## Verification

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` and the full `python -m unittest discover -s tests` before committing this milestone. Test a player with all three publications, a missing publication, two players in the same edition and different editions, and (where available) the same player in different teams. Confirm the warning for different models and repeated estimates, and confirm the three separate samples. Stop/restart the server and hard refresh the browser after the patch.
