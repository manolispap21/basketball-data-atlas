# Part 5.2A — Bounded analytics query service

`dashboard.services.queries` is independent of Dash. It calls the existing
competition-scoped `AccessSession.query` only; no materialization or fingerprint
changes. The application shell does not yet invoke it. AG Grid arrives in 5.2B.

```python
from dashboard.services.queries import PageQuery, QueryService
q = PageQuery('players_box', 'player_competition_stats', (208853,),
              ('player_id', 'organisation_id', 'points_per_game'),
              (('points_per_game', 'desc'), ('organisation_id', 'asc'), ('player_id', 'asc')),
              filters=(('games_played', '>=', 3),))
p = QueryService('data').page(q)
print(p.summary, p.has_more)
```

Explicit scopes, projections, stable ordering (caller must supply a unique
composite tie-breaker for the table), 1–200 rows plus one lookahead row,
1–32 competitions, max 64 output columns, max eight pages per batch. These
are initial interactive safety limits, not engine limits. `has_more` is not a
filtered total. Offset pagination across requests is not snapshot-pinned;
if publications change, restart pagination; a later UI must check receipts
and reset on changes. Preserve all coverage rows and missing columns; do not
interpret unavailable publications or nulls as zeros. Strict coverage remains
opt-in via `require_all`. A batch holds the existing exclusive OS writer lock
for its entire read; no network or data updates should be done during it.
The process-wide mutex serializes even different dataset roots; a five-second
queue timeout is distinct from SQL execution time, which has no timeout here.
A conflicting external reader or writer is reported as busy, not retried blindly.
No state database is created for missing datasets; the engine's lock file is
normal for installed datasets. Raw API/schema errors propagate to the caller.

The existing session reuses SHA verification within a batch. Across requests
we deliberately verify again, rather than trust a cached result after potential
publication changes/corruption. No persistent or cross-request results cache
has been added; benchmark before considering additional caching. Source
freshness remains NOT_CHECKED. JSON serialization is for display, not lossless
archival export; null/NaN/NaT become JSON null, and numeric precision follows
pandas JSON serialization. Browser integer range and type-specific display
will be addressed at the UI boundary in 5.2B/C.

Run from the root:

```
python -m unittest discover -s tests -p test_dashboard_queries.py -v
python -m scripts.audits.benchmark_dashboard_queries --competition 208853 --repeats 3
```

The report contains timings, row counts, has_more and coverage summaries only
(no actual player rows). First observed timings are not guaranteed cold disk
cache. Grouped/independent results are sequential, not randomized; OS caching
may influence their comparison. The query time combines verification, footer
checks and SQL; no isolated hash timing is claimed. Session opening includes
loading the existing state records. No RAM measurements or actual laptop
performance claims are made yet. Output defaults to the ignored reports folder.
