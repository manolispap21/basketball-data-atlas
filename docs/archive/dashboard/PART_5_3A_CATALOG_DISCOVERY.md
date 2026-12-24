# Part 5.3A — Catalog discovery and entry navigation

Read-only metadata discovery over `data/materialized/catalog/global_catalog.json`.
The published snapshot is not a live publication check. The dashboard retains a
projected index of only the four entity lists, sorted by normalized name and ID.
The raw JSON is transiently parsed on the first read or after file replacement;
no Parquet analytics are loaded. The signature (device, inode, size, mtime,
ctime) invalidates the index. This is not a cryptographic freshness check.
The current snapshot is consulted for each search/page; a replacement can
change the result count and ordering. Use Refresh catalog after updates.

Search: case-insensitive, accent-insensitive, AND of up to 12 terms (160 chars),
substring matching text and exact numeric ID or numeric text token. No fuzzy
matching or transliteration. Global results are grouped by entity type and
then alphabetically. The browser receives a maximum of 25 entries per request.
The list counts are entry counts, not unique career entities. Stable routes:
`/competitions/<competition_id>`, `/teams/<competition_id>/<organisation_id>`,
`/players/<competition_id>/<organisation_id>/<player_id>`,
`/games/<competition_id>/<game_id>`. All IDs are catalog keys, never inferred
from names. Game listings use indexed team codes. Details are metadata only;
competition details also expose the verified existing stats preview prefilled
with the selected competition. Rich profiles, filters, career navigation,
lineup name resolution and header search are subsequent milestones.

Invalid or duplicate identity / unknown competition reference fails closed.
No external assets, no dependencies, no new writes to dataset or registry.
The existing status summary service remains separate; initial JSON parsing
may happen twice on Home. Real laptop timings and memory are pending.

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` and
`python -m scripts.audits.benchmark_dashboard_catalog`. Verify Home search,
entity directories and detail routes with a real catalog and without one.
