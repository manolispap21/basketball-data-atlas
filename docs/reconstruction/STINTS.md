# Part 2.4 — Stints and preliminary player comparison

Run from the repository root:

```
python -m unittest tests.test_substitutions tests.test_lineups tests.test_stints -v
python -m scripts.audits.stint_audit
```

Optional `--competition`, `--game`, `--output` switches. Inputs are the existing per-game processed CSVs. The module calls the lineup engine directly (no dependency on potentially stale lineup CSVs). No network requests or changes to Part 1.

Each period starts with the engine's pre-first-event reference state. A stint closes at a completed substitution or period boundary. Atomic groups apply after their last source event; the closing substitution event belongs to the old stint. Retain zero-duration intervals (some contain scoring); a final empty interval is possible. `first_event_index` / `last_event_index` are inclusive and null for eventless stints. Lineups are sorted tuples of person IDs (serialized by pandas as tuple strings in CSV); null means unresolved, never an empty roster. `plus_minus_a` is A points minus B points; B uses the opposite sign. Score endpoints are cumulative; points are within-stint deltas. Running score is checked against made_effective and period and final box totals.

Clocks are seconds remaining; elapsed seconds are game-wide. Within each period use the running maximum of elapsed time (equivalently running minimum of remaining clock); this is an explicit assumption, not a reconstruction of actual timestamps. Affected events are counted in each stint and reversals in period_clock_audit. Completed periods extend to 0 even if a final marker is missing; the unobserved tail and missing markers are exposed. This implementation assumes completed standard 5-on-5 games, four 10-minute periods and 5-minute overtime; nonstandard/shortened games need additional handling. Overtime only tested synthetically in this dataset.

`player_reconstruction.csv`: known_seconds and known_plus_minus cover resolved side-periods only. Full-game reconstructed values and differences are null if that player's team has any unresolved period, even if the other team is complete. `complete` is coverage, not accuracy; official numbers are never used to fit lineups. A difference is reconstructed minus official. Preliminary comparison includes DNPs; see official_seconds for filtering. `game_audit.csv` statuses COMPLETE/PARTIAL/SKIP/ERROR describe coverage and structural checks, not final validation grades. Official minute precision and official +/- reliability are not yet classified (Part 2.5). Scores and minutes conservation do not prove lineup accuracy.

Outputs: `data/reconstruction/stints/<competition>/<game>/stints.csv`, `game_audit.csv`, `player_reconstruction.csv`, `period_clock_audit.csv`. Filtered runs use separate report names. Stale per-game stints are removed on skip/error. No existing code overwritten by this patch.
