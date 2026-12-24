# Part 5.6A — Player edition profile

The existing player route now contains three views: verified published player competition summary, player game log, and catalog-only career entries. The exact competition/organisation/player triple constrains every analytics query; career navigation uses the exact FIBA player ID, without merging names or aggregating competitions. Career coverage is limited to indexed editions. The catalog does not provide a complete biography or official roster history.

Game rows retain PLAYED/DNP/unknown participation and team result. Non-PLAYED rows do not display reported production as played statistics. Game duration is shown as M:SS from the published seconds. Summary coverage and per-statistic denominators are distinct. Missing values are not zero. Pagination checks publication receipt or catalog timestamp and requests a reload on change. Only 50 rows per request; no new dependencies or engine changes. Existing local CSS is reused.

Next: advanced player edition statistics and per-game trends, verified cross-edition career analytics, then visualizations. Lineup combinations/On-Off remain Part 5.8.
