# Part 4.3 — published analytics storage

This read/maintenance package consumes the Part 4.2C layout, SQLite state and
immutable Parquet receipts without altering the computation engine, registry,
source snapshots or fingerprint inputs. It does not create another copy of the
analytics. Run against the project root and a quiescent local data tree.

```powershell
python -m analytics.materialization.storage inventory
python -m analytics.materialization.storage show --competition 208853 --job scouting
python -m analytics.materialization.storage table --competition 208853 --job players_box --table player_competition_stats --limit 3
python -m analytics.materialization.storage table --competition 4323 --job lineups --table lineup_analytics_quality --allow-unavailable --limit 3
python -m analytics.materialization.storage prune --competition 208853
```

`--data-dir` is a global argument (before the subcommand). Inventory and prune
support repeated `--competition` and `--json`. They do not scan source data or
execute analytics. Inventory authenticates current receipts against the SQLite
pointer and hashes all referenced table files; unreferenced flat versions are
checked against their own receipts, not an authenticated publication history.
`published_rows` counts all verified last-publication rows including quality
rows and results from earlier attempts; it is not a count of distinct players.
`version_bytes` counts regular files directly in version directories, not the
SQLite database, unknown paths, or nested staging contents. The report lists
unknown paths and invalid versions separately. Inventory is read-only and does
not promise a consistent view during concurrent changes.

## API and availability

```python
from analytics.materialization.storage import inventory, publication, read_table
p = publication('data', 208853, 'players_box')
frame, p = read_table('data', 208853, 'players_box', 'player_competition_stats')
```

The job key is part of the table identity: `teams_box` and `teams` are not
interchangeable, nor are the corresponding player/opponent variants. Never
union all versions or blindly combine box/full variants. The authenticated
receipt contains the original source fingerprint, job and competition IDs,
publication status, adapter metadata, table counts, column names and hashes.
The state row additionally identifies the latest attempt. When it differs from
the publication (failed/interrupted refresh), reading defaults to rejection;
`allow_previous=True` (CLI `--allow-previous`) explicitly accesses the previous
publication. `allow_unavailable=True` allows diagnostic-only publications to be
read. Empty tables in COMPLETE bundles remain empty; table-level availability
and sample quality must still be interpreted with the engine diagnostics.
Source freshness is always `NOT_CHECKED` here: use the planner to compare to
current inputs. No stale data are silently refreshed or marked fresh. The API
returns a DataFrame and its publication metadata, not a joined scouting profile.

`read_table` checks all bundle hashes, decodes only the requested table, verifies
its row count, column names and competition identity, and holds the existing
exclusive writer lock for its duration. It refuses to run during materialization.
Metadata/path access via `publication` is read-only; callers must not hold paths
across offline pruning. A future query/catalog layer must respect that rule.

## Version retention

No automatic deletion. `prune` without `--apply` only previews. The default
retains the current SQLite-referenced version and the newest one additional
self-consistent unreferenced version per job. `--keep-previous N` changes that
number (including zero). A candidate is not guaranteed to have ever been
published; an interrupted publication can leave an orphan. Unknown, invalid,
staging and linked paths, all SQLite pointers, and versions of jobs lacking a
verified current matching publication are protected. Prune uses receipt creation
time, not folder modification time. The tool does not automatically roll back
or adopt orphan versions. SQLite does not provide a complete attempt history.

Only after backing up and stopping external readers, an operator may explicitly
apply a scoped prune plan:

```powershell
python -m analytics.materialization.storage prune --competition 208853 --keep-previous 1 --apply
```

Apply takes the executor's exclusive lock, recomputes the plan, refuses scoped
inventory errors/unknown root paths, and verifies each candidate again before
removal. It does not delete SQLite records, change current pointers, or touch
legacy analytics/reconstruction. Deletions are irreversible without backup and
not transactional as a group. Do not use apply during collection, dashboard
queries, or concurrent external access. Staging and corrupt directories require
separate explicit maintenance; do not remove them blindly.

## Tests

```powershell
python -m unittest discover -s tests -p test_materialization_storage.py -v
```

Test fixtures share the executor test codec fallback when PyArrow is absent;
production reads use Parquet only. The new reader is a nested package so that
Part 4.2C's existing top-level code hashing does not invalidate current results.
