# Part 5.11A — Dataset inventory, coverage and quality

Open `/data`, choose a view, competition edition (or all), and analytics job (or all), then **Load inventory**. Existing local catalog summary and Refresh catalog remain unchanged. Refresh rereads the published catalog; it does not rebuild it.

| View | Scope |
| --- | --- |
| Competition coverage | all or one edition; all jobs |
| Job coverage | all or one edition; optional job |
| Table coverage | all or one edition; optional job |
| Publication details | one edition; optional job |
| Table details | one edition; optional job |
| Quality indicators | one edition and one job |
| Schedule availability | all or one edition; all jobs |
| Recorded catalog errors | optional edition/job |
| Multi-competition RAPM inventory | global, all jobs |

Only `materialized/catalog/global_catalog.json` is read by the new service. Existing entity catalog supplies edition labels. The metadata snapshot is parsed on explicit request (serialized among inventory requests, 3-second queue timeout); no persistent full report cache. File size limit 256 MiB is an input bound, not a memory guarantee. Detect replacement/change during reading; reject invalid summary/scope or malformed selected data. Complete rendered views have a 2,000-row cap; refine scope if exceeded, never silently truncate. Numeric counts/percentages use numeric grid filters. No new dependencies, source reads, live publication checks, reconstruction, fitting or writes. Catalog publication uses atomic replacement; this view does not acquire the writer lock because it reads the single metadata snapshot and never follows receipt or file paths.

## Semantics
- Catalog created timestamp and source freshness shown for every result. Live verification is NOT_PERFORMED. Prior verification at catalog construction does not establish current integrity or freshness.
- Jobs and tables are distinct grains. A complete job may have empty tables. Available fact rows exclude diagnostics, previous-only and unavailable rows; do not sum across table families as unique events. Indexed row metadata may describe previous/unavailable publications.
- `PREVIOUS_ONLY` describes publication/attempt mismatch at catalog generation. `MANIFEST_ONLY` does not verify reconstruction files. Missing counts remain blank; zero indexed entity entries are not evidence of no real players.
- Quality counts are distributions per individual indicator and its own table grain. Validate partition sums; display null separately. Never sum across indicators as games.
- Schedule completion uses VALID/CLOS as in catalog producer. Source-advertised statistics/PBP status is not a local download check. No local processed-game counts inferred from it.
- Cohort counts can overlap. Errors view contains recorded errors only, not current live errors.

## Verification
`python -m unittest discover -s tests -p "test_dashboard*.py"`

Expected 514 dashboard tests after 5.10D. In the patch environment: 445 passed, 69 dependency skips; 11 of 12 new tests executed. Dash UI integration test and actual catalog/browser check remain for local installation. No real global catalog was available in the patch environment, only the previous catalog audit; tests use synthetic metadata matching the producer contract.

Manual: open Data Center, load all editions, choose a competition (e.g. EuroBasket 2025), inspect job/table details, select `lineups` and quality indicators, inspect schedule availability, reset scope to all and inspect cohorts. Verify missing catalog and no rows are not presented as verified zeros. Try a broad view exceeding the row cap and narrow scope. Test theme and column filters. Freshness/source reconciliation and update execution belong to later 5.11 stages.
