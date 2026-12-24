# Part 2.8 — Integration and batch reconstruction

## Entry points

Run from the root:

```powershell
python main.py reconstruct                    # all local games
python main.py reconstruct 208853             # one competition
python main.py reconstruct 208943 --game 127589 # one game, isolated scope
python main.py reconstruct --csv-only         # diagnostic CSV, no PyArrow
```

The same interface is accessible with `python -m reconstruction.pipeline`. It consumes the four Part 1 CSV tables in original `event_index` order. The raw payload, when present, is independently checked for matching competition/game IDs and supplies game metadata. The pipeline does not access the network, mutate source data, delete older diagnostic files or call the individual audit CLIs. It uses existing engines and independent validation functions directly, and reuses the already computed lineup/stint results for validation. No reconstruction rule is changed in this integration step.

A competition snapshot covers **local games only**, including raw-only game folders (which block publication until processed). It is not a statement of schedule completeness. A single-game command has its own output directory and cannot replace a competition snapshot. `--csv-only` writes into a separate `csv` directory. The old Part 1 `processing.export_parquet` remains a separate command.

## Tables and joins

Every table starts with `competition_id`, `game_id`. Within a game use the following additional key(s) to join; do not assume event, player, stint, period, or possession indices identify a game globally. `substitutions` and `issues` may have several records at a clock or event. Never use `action_id` as a unique key.

| Table | Grain / additional keys |
|---|---|
| game_manifest | One row per selected game |
| substitutions | One normalized substitution transition, ordered source event indices |
| lineup_periods | `period_number`, `team_side` |
| event_lineups | `event_index` |
| stints | `stint_id` |
| period_clock_audit | `period_number` |
| player_reconstruction | `team_side`, `player_id` |
| free_throw_trips | `trip_id` |
| possessions | `possession_id` |
| event_possessions | `event_index` |
| issues | Diagnostic issue occurrences, optional event and possession IDs |
| possession_stints | `possession_id`, `stint_id` |
| event_stints | `event_index` |
| possession_coverage | `possession_id` |
| lineup_game_quality | Game-level lineup validation |
| lineup_team_quality | `team_side` |
| lineup_player_quality | `team_side`, `player_id` |
| unresolved_periods | `period_number`, `team_side` |
| possession_game_quality | Game-level possession validation |
| possession_team_quality | `team_side` |
| possession_period_quality | `period_number` |
| possession_quality | `possession_id` |

`game_manifest` retains the separate lineup and possession statuses even for skipped games. `possession_quality` and `possession_coverage` can be joined on the complete possession key. Technical points have their own point-allocation category and must not be double-counted as ordinary possession points. All IDs and integer counts have nullable `Int64` type, fractional measurements `Float64`, flags nullable `boolean`, and labels `string`. Player-ID sequences, lineups, candidate foul lists and event-index sequences are JSON arrays encoded as nullable strings (not Python tuple repr): `[123,456,789,101,102]`. A missing lineup is null, not an empty array or zero. Decode with `json.loads` only after checking null. In the lineup-period table `initial` denotes the pre-first-event reference state, not necessarily the actual opening lineup after boundary substitutions. CSV is intended for diagnostics; it does not preserve nullable dtypes or the distinction between empty strings and nulls by itself. Use Parquet for analytics.

## Publication

Paths:

- `data/analytics/reconstruction/parquet/competitions/<competition_id>/`
- `data/analytics/reconstruction/parquet/games/<competition_id>/<game_id>/`
- `data/analytics/reconstruction/csv/...` (diagnostic mode)

Each target contains 22 tables (including zero-row tables with fixed column schemas), `manifest.json`, `last_attempt.csv`, and `last_attempt.json`. The manifest includes pipeline/schema version, UTC creation time, explicit selected games, scope, status counts, per-table row count, byte size, dtype schema, SHA-256 hash, and file name. The game manifest records the SHA-256 of a deterministic JSON mapping of the hashes of the four source CSVs and raw file if present; this is a byte-level input fingerprint, not a hash of the analytical code. Inputs are hashed before and after read to detect changes during loading.

Publication stages files in a temporary directory, verifies exact pandas round-trip for every Parquet table, then invalidates the previous manifest immediately before replacing data files, and writes the new manifest last. If any game has blocking FAIL or ERROR, no new snapshot is published for that competition; other competitions continue, and the CLI returns nonzero. A previous successful snapshot may remain; consult `last_attempt.json` (`PUBLISHED`, `FAILED`, or `RUNNING`) and `last_attempt.csv` to distinguish it from the latest attempt. If interrupted during publication the manifest may be missing; never use files without a valid matching manifest. Run one writer per target and do not edit inputs during a batch. This is not a transactional database or a concurrent writer implementation. The batch currently accumulates one competition in memory; very large competitions may require a partitioned writer in a later version.

## Status meanings

- `READY`: lineup verified against usable minutes and plus/minus references, and possession validation has `STRUCTURAL_PASS`. This does not certify every actual possession or lineup.
- `REVIEW`: valid export with at least one underlying quality warning, partial reconstruction, or reference caveat. See both separate statuses and quality tables; never treat unknown players as zero-impact players.
- `SKIP`: PBP table exists but has no events; game and quality rows only.
- `FAIL`: a validator rejected the reconstruction.
- `ERROR`: source, structure, computation or schema failure.

The last two statuses block publication; they appear in attempt diagnostics rather than valid published game manifests. Exporting a `REVIEW` game does not silently convert its unresolved intervals to known ones. The possession schema retains direct flags, period context and reference-level warnings, and the lineup schema retains OT inference methods. For Part 3, define and document denominators, treatment of empty-tail possessions and technical points, and quality exclusions. Different exclusion rules can cause selection bias; compare sensitivity rather than discarding flagged data blindly.

## Development reference counts

On the supplied 106-game sample: 3 SKIP, 102 REVIEW, 1 READY; 54,433 event rows, 6,183 stints, 16,109 candidate possessions, 18,278 possession–stint segments. The two component validation distributions remain unchanged: 78 VERIFIED_EXACT, 16 VERIFIED_TOLERANCE, 8 PARTIAL, 1 REVIEW_REFERENCE, 3 SKIP for lineups; 2 STRUCTURAL_PASS, 96 REVIEW, 5 REVIEW_REFERENCE, 3 SKIP for possessions. Counts are regression targets for this exact sample, not constants in the code.

The CSV integration and tests were executed in a Python environment with pandas 2.2.3 and no PyArrow. PyArrow-enabled round-trip tests and actual Parquet publication must be confirmed before tagging v0.2.0. No new holdout or manual video annotation has been performed.
