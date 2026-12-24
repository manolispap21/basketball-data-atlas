# Part 2.6a — Possession input normalization

Run `python -m scripts.audits.possession_input_audit` offline, or add
`--competition ID --game ID` for a filtered run. Run
`python -m unittest tests.test_free_throws -v` for the focused tests.

This is an intermediate module, **not a possession counter**. It preserves
all free-throw rows in original event_index order, uses made_effective, and
outputs candidate trips in data/reconstruction/possession_inputs/<competition>/<game>/free_throw_trips.csv.
The game audit checks event conservation and FTA/FTM against box_teams.
The action catalog enumerates observed descriptions by recording system.

Numbering status: EXPLICIT_COMPLETE (all attempts explicitly numbered and
complete), CONTEXT_ONLY (missing or partial numbering; grouping inferred
from same period, clock, shooter and adjacent/administrative events),
INCOMPLETE_OR_CONFLICT (numbering inconsistent with observed group).
Explicit restart or completed numbering splits a group. No grouping across
clock/period changes, different shooters, live events or foul records.

Penalty type: ORDINARY, TECHNICAL, RETAINED, UNKNOWN. These are candidate
classifications from unique compatible preceding opposing foul at the
same clock, not a reconstruction of ball control. RETAINED means a penalty
normally accompanied by retained/awarded possession, not proof of actual
next possession. Technical penalties must not automatically terminate
possession; rules differ across eras. UNKNOWN is deliberately conservative.
Multiple matching fouls, reused foul matches, missing descriptions and
incomplete numbering may require later contextual resolution. A candidate
and-one link requires an ordinary one-shot penalty and preceding same-clock
made FG by the same shooter, with no intervening live action. It is not
ground truth. Source and candidate indices are JSON arrays in CSV cells.

No existing module or data modified. No extra dependencies. The subsequent
possession state machine must handle dead-ball rebounds, missing/ambiguous
penalties, period boundaries, jump balls, turnover/foul duplication and
mid-possession lineup changes. Do not equate FT trips with possessions.

Development snapshot: 106 games, 103 with PBP, 54,433 events, 4,316 FT
rows, 2,326 candidate trips. 103 PASS (conservation/reference), 3 SKIP.
2,085 explicit, 226 context-only, 15 incomplete/conflicting. Penalty labels:
1,996 ordinary, 64 technical, 47 retained, 219 unknown. 239 candidate
and-one links. These are not verified possession classifications.
