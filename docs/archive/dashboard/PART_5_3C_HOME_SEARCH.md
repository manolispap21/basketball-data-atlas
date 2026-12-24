# Part 5.3C — Home, header search, cascading catalog facets

## Scope

- Persistent header search on all routes, using the existing global catalog browser. Enter or Search navigates to `/?q=...`; query is encoded, bounded, and used to prefill the Home search field. Uses Dash Location `refresh='callback-nav'`. No external navigation or services.
- Home shortcuts cover all nine other main routes; planned tools explicitly labeled. Current catalog summary retained; no fake data or live-verified claims.
- All nine competition metadata facets cascade symmetrically: for each facet use the conjunction of all other selected facets. The facet itself is excluded so a valid selection can be changed directly. An incompatible/stale selected value is kept visible for clearing rather than silently removed. Reset filters clears the nine facets, not the text query or entity type.
- This is metadata cascading, not entity-result/text-conditioned facets. Options can therefore exist for a competition that has no indexed player/game matching the text. An exact edition constrains season; clear the edition before switching seasons.
- No change to derived competition family grouping. It remains conservative and incomplete; authoritative IDs are not supplied by the catalog. A later real-catalog audit and explicit reviewed mapping can resolve historical aliases without merging edition IDs. The 5.3B fix is required before this patch.
- Existing query service, charts, exports, publication locking and engine unchanged. No new dependencies, no new data files. First catalog load and memory use still require further performance evaluation.

## Verification

`python -m unittest discover -s tests -p "test_dashboard*.py"` — 117 expected, including 10 new tests (8 pure Python, 2 Dash HTTP). Existing three HTTP tests updated for the URL search input. The foundation asset response test closes the response as previously recommended.

Manual browser QA: search from Leaders and a detail page; verify Home is prefilled and results appear; try unicode and back/forward. Select gender and age, observe other facets; select a family with multiple editions, check seasons, then select a season and inspect edition choices. Clear edition before switching seasons; reset filters. Repeat on Players and Games; ensure existing grid and exports still work. Both themes, narrow viewport. Use a known correctly grouped family for the cascading test, not one with unresolved aliases.

Limitations: no browser or Dash/AG Grid execution in patch author environment. Same URL submission does not guarantee a fresh rerender if the current URL is unchanged. No live search suggestions; search submitted explicitly. No new measurements on real dataset. Test synthetic family fixtures do not verify real FIBA family mapping.
