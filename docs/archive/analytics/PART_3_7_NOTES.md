# Part 3.7 — Possession-level split APM / RAPM

## Run
`python main.py analytics 208853 --rapm` (also 208927). NumPy and pandas are sufficient for modeling; existing PyArrow export is unchanged. For modest matrices, setting OPENBLAS_NUM_THREADS=1 and MKL_NUM_THREADS=1 before launching Python can reduce excessive BLAS thread overhead. No reconstruction changes or new downloads.

## Sample and quality
- Each row is one SUPPORTED non-tail offensive possession with all ten players known and unchanged across all possession segments (including zero-duration event segments). All linked events must belong to those segments. Both offense directions must be represented per game.
- Reuses lineup structural and reference gates on both sides, PBP/event identity and scoring validation, plus possession event ledger reconciliation. Unknown/mixed lineups and reference-review games excluded. Technical points not allocated to the possession are not modeled. No garbage-time or other context adjustment is applied. Model results describe this sample, not all game points.
- `rapm_quality` reports candidate/supported/model counts and exclusion reasons per completed scheduled game. `rapm_possession_sample` is the audit trail. At least five eligible games required; no publication otherwise. Players with no model exposure are absent; absent role coefficients are NaN. No zero imputation for unsupported published player ratings.

## Model
- y = offensive points per possession; X has two columns per player, +1 for each offensive player in the offensive block and -1 for each defensive player in the defensive block. Prediction = intercept + sum(offense coefficients) - sum(defense coefficients).
- APM = minimum-norm centered ordinary least squares (unregularized split possession APM, not a separate classical stint-differential APM). Rank deficiency is reported explicitly; individual OLS effects are not uniquely identified. The unpenalized intercept is fitted on training data only.
- RAPM = minimize sum of squared residuals + alpha * sum of squared player coefficients; same split design and unpenalized intercept. Offensive and defensive coefficients multiplied by 100. Positive defensive RAPM means fewer points allowed. Net = offensive + defensive RAPM. Relative to the model's zero-centered coefficients; not a causal or absolute player valuation.
- Per-game sufficient statistics avoid a dense possession-by-player matrix. Dense coefficient-space linear algebra remains a scalability limitation for extremely large competitions.
- One competition per fit. Co-occurrence graph components are reported; comparisons across disconnected components are unsupported. Collinearity and team/schedule confounding remain even with connectivity.

## Validation and uncertainty
- Alpha grid 1, 10, 30, 100, 300, 1000, 3000, 10000; five deterministic shuffled game-group folds; minimum pooled validation MSE, ties favor larger alpha. Full-data alpha refit. Endpoint flag if grid boundary selected.
- Separate nested five-fold grouped CV (four inner folds for alpha selection), compares unregularized APM, RAPM, train-only mean baseline and team-only split Ridge baseline (team alpha tuned in inner folds). All models evaluated on the same held-out possessions; outer test game IDs stored. Unseen training player roles contribute zero to prediction and are counted. These are held-out games from the same competition, not chronological future or external competition validation.
- 100 whole-game bootstrap resamples with fixed selected alpha (seed 2026 + 100); 2.5/97.5 percentiles reported only when both roles represented in at least 80% of draws and at least 20 draws. These are conditional empirical stability intervals, not guaranteed 95% confidence intervals for unbiased true player effect. Shrinkage, alpha-selection and reconstruction uncertainty are not fully represented.
- Leave-one-game-out full-data refits with fixed alpha; maximum absolute shift per role and net, using only fits where both roles observed. Report valid counts. `ADEQUATE_EXPOSURE_HEURISTIC` requires >=100 possessions in each role and >=5 games, not statistical significance.
- Full model summary includes rank, columns, components, selected alpha, baseline comparisons and pooled nested CV RMSE (points per possession). `rapm_alpha_cv` holds full-sample tuning folds, not unbiased evaluation. `rapm_nested_cv` holds outer evaluation results. All outputs CSV/Parquet through existing pipeline.

## Verified on CSV snapshots
- EuroBasket 2025: 75/76 games, 9,161 modeled possessions of 10,849 supported, 285 players, alpha 1000. Mean/APM/RAPM/team-only RMSE 1.187581 / 1.310216 / 1.186038 / 1.185788. 203 players pass exposure heuristic.
- U16 Women Div C: 20/20 games, 3,032 modeled possessions of 3,452 supported, 94 players, alpha 300. Mean/APM/RAPM/team-only RMSE 0.988732 / 1.075761 / 0.983588 / 0.970082. 70 players pass exposure heuristic.
- RAPM beats OLS and mean baseline in both samples but not team-only baseline. Short tournament player rankings should be treated as exploratory; more independent games and lineup variation needed. Do not rank players on APM alone.
- 14 new unit tests; 174 locally available analytics tests passed. Actual Parquet path requires local confirmation. Full repository expected 367 tests.
