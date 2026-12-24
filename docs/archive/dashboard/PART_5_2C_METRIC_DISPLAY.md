# Part 5.2C — Metric definitions and presentation

This patch targets the Part 5.2B grid preview. No engine, dataset, query schema,
locking, receipt checking or dependency changes. Raw rowData stays numeric or
null; sorting and filtering continue to operate on original values via PageQuery.

`dashboard.metric_display` registers explicit table-scoped definitions for all
columns in the three current grid specifications. Unknown metrics fail rather
than inventing semantics. Later analytics pages should register their definitions
alongside their table contracts; the current dictionary is not a comprehensive
registry of every engine statistic.

The local `dashAgGridFunctions.js` asset registers named formatters using the
supported AG Grid namespace. No CDN or Enterprise features. One decimal place
for rates and decimal minutes, integers for counts, signs for plus/minus and net
rating, percent suffix without multiplying (the engine already uses 0–100).
Missing/undefined values display as an em dash; they cannot be distinguished by
cause unless the engine exposes that cause. Table coverage is separate. Values
rounded to zero are display values, not necessarily exact zeros; filters retain
full precision. Column tooltips show definitions and raw cell tooltips expose
unrounded values where present. Long team names can still need column resizing.

A table-specific note and expandable glossary explain samples and units. The
full lineup method includes candidate empty tails, unlike supported_full; GP and
minutes are not proxies for eligible possession exposure. Availability and
source freshness are separately labeled; AVAILABLE does not guarantee complete
coverage or that source inputs have not changed. No new sample thresholds or
statistical recomputations are introduced.

Tests: `python -m unittest discover -s tests -p "test_dashboard*.py"`.
Expected count after 5.2C: 66. In the authoring environment 52 pass, 14 skip due
to missing Dash/AG Grid and/or DuckDB/PyArrow. Eight of ten new tests pass, two
require Dash and AG Grid. Twelve direct formatter assertions executed in Node.js
passed; actual Dash integration and browser visuals must be checked locally.
Node.js is not an application dependency.

Browser checks: load competition 208943 and the three tables; inspect MIN, TS%,
3P%, counts, signed values, nulls; hover column and long team names; open glossary;
check numeric filter TS% >= 55 (not 0.55), sorting and pagination. Compare with
previous data values. Verify both themes. Reload after updates.
