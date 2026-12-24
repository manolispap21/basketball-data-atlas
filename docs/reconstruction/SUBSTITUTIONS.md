# Part 2.1–2.2: substitution audit and normalization

Additive package; no Part 1 changes. From the project root:

```powershell
python -m unittest tests.test_substitutions -v
python -m scripts.audits.substitution_audit
```

Optional: `python -m scripts.audits.substitution_audit --competition 208943 --game 127589 --output data/reconstruction/greece_audit.csv`.

The audit writes `data/reconstruction/substitution_audit.csv`. PASS means that the substitution rows have been normalized with complete ordered source coverage, valid roster membership, and five declared starters per team. It does NOT mean lineups, player minutes, or plus/minus have been validated. SKIP means empty PBP; FAIL/ERROR return a nonzero exit code. The baseline diagnostic stops at the first state conflict per game, rather than inventing a lineup.

`normalize_substitutions(pbp)` accepts one processed game DataFrame in event_index order. Paired records are kept separate. For separate IN/OUT records, the earliest balanced prefix within an uninterrupted same-team/period/clock run is one transition. This is a deterministic normalization convention, not proof of actual substitutions' timing at sub-second resolution. Non-substitution events, other teams and periods interrupt grouping. Unknown directions, unbalanced or ambiguous groups are explicit errors. No sorting by clock, deduplication by action ID, inference or changes to inputs. Game-clock assumptions: standard four 10-minute periods and five-minute overtime.

Each transition includes player IDs, game/competition, team side, period, remaining clock, encoding and ordered source event indices. For future reconstruction use the source indices as event boundaries, not only clock time. Do not treat intermediate states inside a multi-row transition as real lineups.

Tested on supplied snapshot: 102 games, 99 PASS, 3 SKIP; 7,300 substitution source rows -> 5,549 transitions (4,542 paired, 1,007 separate). 10 synthetic unit tests passed. 63 games have no basic replay conflict and 36 do; these are not lineup validation results. No real OT game supplied; OT is tested synthetically only. No official minutes/plus-minus calibration is performed.
