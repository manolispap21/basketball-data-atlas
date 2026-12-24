# Part 5.6A.1 — Unified interactive profile tables

## Scope

Reuse AG Grid Community for bounded, complete edition-level views: competition overview (records, results, directory, schedule), team players, games, indexed roster and schedule, player game log and career entries, opponent position/player/tactical/shot views, advanced team game log and competition-wide coverage. Keep the small summary and W/L metric tables as HTML. Existing competition analytics infinite grids remain unchanged; the catalog search retains its existing server pagination. No analytics formulas, publications, dependencies or source data changes.

## Data and rendering contract

`QueryService.complete` collects 200-row blocks in one existing coordinated AccessSession, with an explicit 2,000-row cap and stable published ordering. It refuses overflow and changes of publication receipt rather than displaying a partial rank. Unavailable publications do not expose rows. Existing per-view identity validation still applies to the complete result. Catalog membership uses one metadata snapshot with the same cap; metadata remains unverified against live publications. The existing advanced-team trend service keeps its 200-game cap. No cross-request caching. Queries for the large competition analytics grids remain infinite/server-side.

The common `interactive_table` sends only the bounded selected table to the browser. AG Grid's client-side row model sorts/filters the entire result before pagination. Raw numeric values are independent of their formatted display; missing numeric values remain null. Player MIN filters are in decimal minutes, while the display retains mm:ss. Composite score/made-attempted columns sort/filter by team points or makes respectively. IDs are text labels, not numeric metrics. Date/time strings use the published representation. Names, links and labels use React text nodes; only exact local profile paths become anchors. These links perform ordinary local navigation, not a new external request. Visible column checklist is local to the current view; it is not a permanent preference. Text column filters provide search, not a global catalog query. Sorting/filters in one table do not update other tables or charts.

## Verification

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` (expected 224 tests with all dashboard dependencies installed). New tests cover complete multi-page reads, one session, overflow, receipt consistency, unavailable data, raw values, UI configuration, local links, DNP/minutes and column control callback. Browser QA still required: reload with Ctrl+F5, sort numeric columns both directions, filter a decimal and null/zero, sort a >50-row opponent-player or competition-results table, hide/show columns, follow profile links, and switch theme. Check old infinite grids still work. No full engine regression needed until the next milestone; this patch changes dashboard-only query orchestration, not the underlying access engine.
