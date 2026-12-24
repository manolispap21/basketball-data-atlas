# Part 3.7B.1 — RAPM cohort inventory

Run from the project root: `python -m analytics.rapm_inventory`.
Default output: `~/Downloads/FIBA_rapm_inventory.csv`. Override using `--output`.
No external data retrieval, reconstruction, changes to prior analytics, or fitting.
Uses published schedules, manifests and four small existing quality tables per competition. It checks the presence of the other snapshot tables without reading their content.

`candidate_games` is a preliminary count (not a final fit count). It intersects completed valid-PBP schedule games, READY/REVIEW reconstruction rows with stints and possessions, matching published lineup/possession game status, non-reference-review possession games, and both team-side lineup reference gates. `candidate_possessions_upper` includes all reconstructed possessions in those candidates, not just supported, full-ten, event-checked possessions. The complete Part 3.7A sample gates still apply when collecting training rows. No new historical audit is performed.

Cohort metadata is taken directly from schedules. Mixed nonempty metadata values are reported and not silently collapsed; missing gender/age/type/discipline prevents automatic cohort assignment. Dates use the UTC schedule date, falling back to local date when available (counted separately). Missing snapshots and unreadable/mismatched tables are reported. Do not equate missing metadata with an eligible cohort.

Tested in CSV diagnostic mode on 208853 (75 candidate games, 11,121 upper-bound possessions), 208927 (20, 3,682) and 4323 (no local snapshot in test input). Final eligible facts in the existing Part 3.7A fits were 9,161 and 3,032. Actual Parquet run remains to be verified locally. Six new tests. The inventory is a selection aid for multi-competition training; it does not implement the sparse model itself.
