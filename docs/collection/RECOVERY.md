# Local recovery tools

The recovery scripts are optional research/maintenance tools, not prerequisites
for installing the dashboard or collecting a new competition. They use
version-sensitive upstream runtime APIs to retry specifically identified
failed downloads in an isolated output directory.

The original local recovery plans are **not distributed in the source-only
release**. If an operator already has the plans, retain them in the ignored
local directory `scripts/recovery/plans/`:

- `recovery_plan.csv` — original failed-game plan
- `recovery_recent_plan.csv` — recent-game subset
- `recovery_routes.csv` — verified route hints

A clean checkout can run the standard collector, reconstruction, analytics,
dashboard and tests without these files. Recovery commands fail with a clear
local-input error if the requested plan or route table is missing.

The plan schema is
`competition_id,game_id,family,team_a_code,team_b_code,team_a_score,team_b_score,error,origin,pilot`.
The route schema is `competition_id,base_url,evidence`. Only rows with
`pilot=1` are selected. Use only locally trusted plans with numeric game and
competition IDs and independently verified route hints. Do not use the tools
to bypass source access controls. Recovery halts on access or rate-limit
responses and writes only to the explicitly selected new output directory.

With your own valid local plan, inspect the supported flags using:

```powershell
python -m scripts.recovery.recover_failed_games --help
python -m scripts.recovery.recover_recent_games --help
```

Never commit or distribute the original plan CSVs as part of the project code.
Keep complete local backups separately from the publication snapshot.
