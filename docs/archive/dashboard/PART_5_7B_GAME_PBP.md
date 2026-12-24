# Part 5.7B — Play-by-play explorer

The game page includes an explicitly loaded play-by-play table. Source is the existing
`data/processed/<competition>/<game>/pbp.csv`, not a materialized analytics publication.
It requires no raw download, reconstruction, materialization, new packages or data writes.

## Data contract

- Exact positive competition/game IDs, checked against every row. The file is bounded to
  8 MiB and 2,000 events (overflow is an error, never a partial table).
- A single immutable bytes snapshot is read with before/after file identity checks;
  SHA-256 identifies those bytes, not a verification against a publication manifest.
  The existing query gate and materialization writer lock (if state exists) are respected.
  Collector writes use atomic file replacement but do not acquire that lock. This does
  not guarantee consistency between the independently loaded box score and PBP.
- `event_index` is the canonical processed sequence, validated as contiguous and unique.
  Legacy files without that field use explicitly labelled CSV order. Clock reversals,
  missing/out-of-range clocks and inferred/review order are flagged, not silently fixed.
- Source score and derived running score, source and effective made flags, correction
  reason and original action ID remain separate. No score reconstruction is performed.
- Display names come from exact catalog IDs. The second player may belong to another
  team, so their ID is not linked using an assumed organisation.
- Missing file, header-only file, malformed data and bounds violations are distinguished.
  Source freshness NOT_CHECKED. No claim of verified event completeness.

## UI and verification

Use Load / refresh play-by-play on an existing game page. The shared AG Grid provides
sorting, numeric/text filters, visible columns and pagination over the full loaded game.
Period is numeric (5 = OT1); clock filter is seconds remaining. Sort Event # ascending
to recover the original sequence. No coordinates or scoring charts are included yet.

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` (277 tests expected).
Then run `python -m dashboard`, Ctrl+F5, open a game with PBP and test load, filter by
period/team/player/action/clock, sorting, same-clock sequence, score columns and a game
without PBP. Browser/real dataset testing is local; unit tests use synthetic CSVs.
