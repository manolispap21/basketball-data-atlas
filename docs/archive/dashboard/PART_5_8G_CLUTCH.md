# Part 5.8G — Clutch analytics

Read-only, lazy `Clutch analytics` section on competition/team/player/game details.
No collection, reconstruction, publication or engine changes. Uses rotation job's
five clutch fact tables plus game quality diagnostics, through the existing
verified AccessSession, bounded to 2,000 rows per table (no silent truncation).

## Views and definitions

- Competition: team and player on-court comparison and individual shooting.
- Team: those views, five-player lineups and team/player/shooting game logs.
- Player: exact player ID on-court and shooting summaries and game logs.
- Game: team/player/lineup/shooting views, team period breakdown and quality.
- Sort/filter complete bounded results with AG Grid. Game logs have W/L and
  game links; no separately pooled W/L rate. Plotly event plus/minus bars use
  up to 24 rows by observed seconds in team/game scopes.

The existing engine defines clutch as the last five minutes of Q4 or any OT,
with score margin <=5. Time and scoring use the pre-event score (scoring events
that move the margin outside the window are included if the pre-score qualifies).
Possession ratings use supported non-empty possessions beginning in the window
and the score before the first linked event. The team/lineup/player event sample
is not necessarily the possession sample. Lineup possession attribution requires
the entire known five; player attribution requires presence throughout. Unknown
and mixed lineup rows are not included in the five-player view; never sum
player rows to get team totals. Shooting uses independently reference-checked
player shot events. TS% uses the engine's 0.44 approximation. Empty denominators
stay null; absent rows are not zeros and don't prove no clutch opportunity.

GP represented is the number of games with a row for that group, not all games
played or eligible. Newer competition publications include event sample GP,
possession eligible GP and possession sample GP; these are read separately and
joined by the exact group identity. In the audit, 18 older publications lack
these optional fields. The specific AccessError for unknown optional columns is
handled without losing the verified base table; other read errors propagate.
Game quality reads diagnostic eligibility/reason, not a proof of clutch exposure.

## QA

Run `python -m unittest discover -s tests -p "test_dashboard*.py"` and launch
`python -m dashboard`. Refresh the browser (Ctrl+F5), open a team/game/player,
expand Clutch analytics and load a view. Check totals, W/L game logs, OT periods,
shooting attempts and rate nulls, game eligibility, older schemas and unavailable
competitions. The tests verify engine parity, bounds, identities, missing fields,
rate components, publication receipt consistency, and chart data. No local real
FIBA data or Dash/AG Grid browser execution was available in the patch environment.
