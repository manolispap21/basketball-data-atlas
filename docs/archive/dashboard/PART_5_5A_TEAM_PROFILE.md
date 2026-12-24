# Part 5.5A — Team profile, indexed roster and game log

Team pages use `/teams/<competition_id>/<organisation_id>` and expose five bounded views:

- Team summary: verified `teams_box/team_competition_stats` (record, scoring, shooting, rebounds, assists, steals, blocks, turnovers, box coverage).
- Player statistics: verified `players_box/player_competition_stats` (participation, starts, per-game statistics and shooting rates).
- Game log: verified `teams_box/team_game_stats`, one team perspective, both schedule sides, newest first.
- Indexed players: exact team edition membership from the global catalog; not an official roster.
- Schedule: exact organisation IDs on either schedule side, ascending date. Games with missing/inconsistent IDs may be omitted. No code/name fallback.

Reads use the existing bounded QueryService (50-row pages), preserving publication checks and original statistical denominators. Page transitions compare the verified receipt SHA-256 or catalog timestamp as appropriate. Independently loaded views need not share one snapshot; reload after updates. No recomputation, engine modifications, or network access. No cross-season aggregation or new dependency. Team/player/game links retain existing route identities. No official roster file ingestion in this milestone; catalog players derive from box entities. Advanced splits and trends follow in 5.5B onward.

Validation: use `python -m unittest discover -s tests -p "test_dashboard*.py"`. Verify team overview, roster, game log and schedule on EuroBasket 2025 and European WC qualifiers; verify a team on side B is shown from its own perspective, check missing data and links. Source reconstruction from supplied 5.0 archive plus patches through 5.4D; user-local edits are not included. Audit columns checked against dashboard_catalog_audit.json. Browser and real dataset validation remain local tasks.
