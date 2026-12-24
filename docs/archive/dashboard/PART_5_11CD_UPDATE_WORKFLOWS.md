# Part 5.11C/D — Explicit local updates and execution history

The default dashboard remains read-only. For a trusted local user on loopback only:

```powershell
python -m dashboard --enable-updates
```

Open Data Center → Update workflows & execution history. Select an edition, workflow and (only for a single-game refresh) a completed game ID. Review the scope, confirm and run. The confirmation resets when the selection changes or a launch is requested. There are no scheduled or automatic writes, arbitrary commands, shell interpolation, arbitrary browser paths, all-competition analytics runs or force-all options. Do not expose write-enabled Dash to a shared network.

## Workflow scopes

| Workflow | Operations |
|---|---|
| Update | Refresh FIBA schedule; collect completed games with missing raw/processed files; reconstruct the selected competition; routine materialization; rebuild global catalog |
| Offline update | Reconstruct the selected competition; routine materialization; rebuild global catalog |
| Schedule | Refresh schedule; rebuild catalog |
| Collect | Collect/process missing local games using existing local schedule; rebuild catalog |
| Refresh game | Explicit re-download and process one completed game; reconstruct its competition; routine materialization; rebuild catalog |
| Reprocess | Parse local raw games in the selected completed schedule; no network or subsequent reconstruction/materialization |
| Reconstruct | Rebuild competition-level partial Parquet snapshot; no analytics or catalog refresh |
| Analytics | Routine competition materialization with checkpoint reuse; rebuild global catalog |
| RAPM | Explicit selective single-competition RAPM and dependencies; rebuild global catalog |
| Catalog | Global catalog rebuild only; no fitting or collection |

Collection and processing use the project default `data/` because the existing collectors use fixed config paths. Offline reconstruction/materialization/catalog support `--data-dir`. Only existing configured FIBA collector functions are called. Schedule logs show new completed game IDs when the old schedule was readable. Completed games must have VALID/CLOS status and known scores. Collection skips games for which the raw file and all four processed CSV files already exist; presence is not integrity or raw/processed freshness. Reprocess or explicitly refresh a game when required. Reprocessing without raw input fails and stops later work. Empty processed tables are warned about, not automatically treated as corruption. Collection is bounded at 2,000 completed games per run. Reconstruction is bounded at 2,000 local games and rebuilds the *entire selected competition*, using the existing `allow_partial=True` snapshot output path. Single-game snapshots would not update the competition analytics. Excluded and possession-only games are reported. This is not a new incremental reconstruction algorithm.

Routine materialization calls the existing executor, without force; only changed/pending checkpoints are rebuilt, and failed jobs with unchanged inputs require explicit retry. The workflow fails on blocked/failed/pending/stale/running executor results; UNAVAILABLE produces a warning. A catalog stage only runs if preceding stages complete. The catalog rebuild is global (the existing engine does not publish filtered catalogs), so it can take time. Single-competition RAPM requires the explicit RAPM workflow. Multi-competition RAPM refitting, roster/discovery refresh and source-wide historical refresh are not included. Do not assume a standalone analytics run can detect stale reconstruction inputs; check Freshness & update detection first and rebuild if needed. The catalog freshness field remains NOT_CHECKED.

## Execution and safety

A separate local Python process uses a fixed module entry point and validated run ID, with no shell. A per-dataset OS workflow lock and launch lock prevent overlapping dashboard runs (including across dashboard processes). Per-run owner lock distinguishes active from interrupted execution; startup grace is 120 seconds. Collection/reconstruction hold the existing analytics writer lock for their stage; the existing executor and catalog take their own writer locks. Read queries may be temporarily busy. Locks are released between stages; **do not run external collection/reconstruction/materialization CLI operations while a workflow is active**. The old catalog remains visible until publication. This is not a transaction spanning all stages: completed raw/processed/snapshot/analytics writes are retained even if a later stage fails. No rollback or deletion is performed. Existing checkpoint and snapshot publication semantics remain unchanged.

Status is persisted atomically in `<data-dir>/dashboard_updates/<run-id>/status.json`; combined stdout/stderr in `execution.log`. The Data Center polls every 3 seconds, displays 30 recent runs plus active runs, the last 48 KiB of output, stage-level completion, game-level progress during collection/reprocessing, and up to 20 recent warnings. Full logs stay on disk (no automatic retention cleanup). Polling is not a live intra-fit percentage. Stop requests create `stop.request`; workers check between games or stages, not during the currently executing reconstruction, network request, fit or catalog build. A final-stage stop request may arrive too late. Closing the page or server does not necessarily terminate the worker; restart and inspect history. A crashed worker may display INTERRUPTED; inspect freshness and logs before explicitly retrying. No automatic replay. Worker launch failures and stage failures are persisted. A process killed during a stage can leave partial work, subject to existing publication checks. Do not manually delete locks during an active run.

## Verification

```powershell
python -m unittest discover -s tests -p "test_dashboard*.py"
python -m dashboard --enable-updates
```

First try **Rebuild global catalog only** and verify progress, final status and logs; refresh the catalog view using the existing refresh button. Then inspect a small known competition with Freshness & update detection before authorizing a real data update. Test read-only default with `python -m dashboard`. For a live update use a competition for which you intentionally want changed data. Tests include simulated collection, allowlist/scope, read-only gate, lock conflicts, safe-boundary stop, persistent failures, actual subprocess catalog success/failure in temporary directories, and optional PyArrow/Dash tests. No FIBA network call is needed for the test suite. No existing engine files modified.
