# Part 3.7B.2 — Multi-competition sparse RAPM

Install SciPy (compatible version resolved by pip), in the existing virtualenv:
`python -m pip install "scipy>=1.13,<2"`. Add the dependency to requirements.txt if absent.

## Extraction

`python -m analytics.rapm_multi extract --inventory PATH --output NEW_DIRECTORY`

Defaults to official 5v5 Senior Men's National Teams, across all regions; no clubs, youth, or women's games. Uses the inventory as selection, checks current snapshot identity and candidate counts, filters by candidate IDs and UTC dates, then calls the 3.7A collector and full reference gates. Includes VALID and CLOS schedules in this new path only. Repeated game IDs across competitions are a hard error, not double-counted. No source reconstruction writes. Per-competition sample files in Parquet; coverage, exclusions and player labels in CSV. Manifest includes SHA256 of each sample and its source schedule and reconstruction manifest. Snapshot and schedule are checked again after extraction. Processed CSV content is not individually hashed; avoid concurrent modifications. Output must be a new directory; extraction is atomic at directory level, not resumable. `--source-csv` and `--competition` are diagnostic options. Competition sample extraction tested against 208853 (75 games, 9161 rows), matching Part 3.7A; production Parquet and 44-competition extraction must be verified locally.

## Temporal experiment

`python -m analytics.rapm_multi fit --sample SAMPLE_DIRECTORY --output NEW_DIRECTORY`

Default validation is [2025-01-01, 2025-11-27); held-out test is [2025-11-27, 2026-12-02). Train windows are 1, 2, 4 calendar years, 4 years with exponential half-life 365.25 days, and all prior data. Each window is anchored to the validation start for tuning and to the holdout start for final fitting. Tune alpha separately for player and team models, with unweighted validation RMSE; select window on validation only. Report every pre-specified model on the identical test sample, not for post-hoc tuning. EuroBasket 2025 fixed alpha 1000 baseline is available only when the holdout starts after the original tournament. Mean baseline uses all historical rows before cutoff. No pregame forecasting claim: test predictions are conditional on the actual observed eligible lineups. Players and teams unseen in a role have a zero prior coefficient; their test rows are included, and known-role coverage is reported. Known-only subsets may differ across models. Sample margin RMSE is on retained possessions only, not the official full game margin.

Sparse CSR with 11 nonzeros per player row, 3 per team row, includes unpenalized intercept and signed defensive features. SciPy LSMR on augmented weighted least squares; raises on nonconvergence. Alpha is for the unnormalized weighted sum of squared errors. Ratings are multiplied by 100. No dense player-by-player Gram matrix. All model inputs and outcomes use only the selected possession facts. Player IDs assumed stable FIBA IDs; no cross-provider merge or proof of historical identity. Global training vocabulary includes test IDs but not their outcomes; test-only coefficients are zero and not published as ratings. Ratings are shrunk and relative to the selected population; team effects, opposition, disconnected pools, time variation and roster selection limit interpretation. These are pre-holdout estimates, not current-as-of-Dec-2026 career ratings. No causal inference. No new bootstrap, component diagnostics, or final refit in this stage; reserved for 3.7C. No post-holdout tuning.

Outputs: temporal_alpha_validation, temporal_test_metrics, temporal_player_ratings, temporal_game_predictions (each offense side), all CSV, plus manifest. Real temporal dry run within EuroBasket and synthetic leakage/solver tests passed. Local code bundle retains older loaders.py (VALID only); two existing CLOS tests fail in that copy, unrelated to this patch. Do not overwrite the user's current loaders.py.
