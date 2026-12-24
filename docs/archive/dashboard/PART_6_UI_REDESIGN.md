# Part 6 — UI/UX redesign

Scope: presentation and navigation only. No analytics, query, storage, publication-integrity, locking or update-workflow code was changed. No dependency was added.

## 1. Design direction

* **Identity.** Dark-first "arena" palette with one hardwood-orange accent (`--accent`), a warm-paper light theme, Bahnschrift display face with a system-UI fallback (no web fonts, fully offline).
* **Flat sections instead of nested cards.** Page = header, optional tab bar, then sections separated by whitespace and a single hairline. Stat strips are joined cells, not separate cards.
* **Task-based navigation.** Sidebar groups: *Browse* (Home, Competitions, Teams, Players, Games), *Analyze* (Leaders, Scouting, Compare, Player impact), *Data* (Data Center). Home offers nine "start from a question" journeys.
* **Progressive disclosure.** Entity pages (competition/team/player/game) were one 10–15-section scroll. They are now workspaces with URL-driven tabs (`?tab=`), and the first panel of a tab is opened. `?tab=all` renders the complete original long page. Publication/provenance detail is kept in collapsed "Catalog details".
* **Plain-language help.** A Glossary drawer (header, searchable, Esc to close, `/` focuses search) and dotted-underline `term()` tooltips (hover = title, keyboard focus = visible popover) cover TS%, eFG%, Net Rating, ORtg/DRtg, Pace, Four Factors, On/Off, RAPM, reliability, clutch, etc.
* **Missing is not zero.** Missing values render as an em dash; zero renders as `0`.

## 2. Files

New: `dashboard/entity_tabs.py`, `dashboard/glossary.py`, `dashboard/charts/palette.py`, `dashboard/assets/10-components.css`, `11-data.css`, `bda-ui.js`, `icons/find.svg`, `icons/help.svg`, `tests/test_dashboard_ui_redesign.py`, this document.
Rewritten: `dashboard/assets/00-foundation.css`, `components/shell.py`, `components/common.py`, `components/catalog_browser.py`, `layout.py`.
Edited: `app.py` (passes `?tab=`), `routes.py` (plain-language copy; `/rapm` is titled "Player impact"), `design.py` (nav group names), `services/search_navigation.py` (`tab_from_url`), `components/lineup_explorer.py`, `components/team_profile.py`, `components/player_profile.py`, `charts/competition.py`, `charts/ranking.py`, `charts/player_visuals.py`, `tests/test_dashboard_grid_outputs.py`.
Superseded: the twelve `assets/10-grid.css … 20-lineups.css` files. Their rules were ported into `10-components.css` / `11-data.css`. **They must not stay active**; the patch ZIP ships them as empty placeholders, delete them after applying (section 6).

## 3. Filters

* Multi-player lineup selection no longer needs typed IDs. Team pages already had a roster multi-select; **game pages now offer both teams' rosters** (`Name · CODE (id)`). Competition scope, or a game without roster data, keeps the original ID text input as fallback.
* Catalog filters (family → season → edition cascade) sit in a collapsible panel with an "N active" summary and Reset (clientside count; reset callback unchanged).
* Existing tactical include/exclude, W/L, period, minimum-threshold and comparison multi-selects are unchanged functionally and restyled uniformly.

## 4. Feature preservation map

Every section the original `detail_view` rendered is built by `section_builders()` and is assigned to exactly one tab (checked by `tests/test_dashboard_ui_redesign.py`). All ten routes keep all panels and component ids (an id-by-id diff of the original and modified sources found none removed; one added, `catalog-filter-summary`).


### Competitions (`/competitions/...?tab=`)

| Tab | Contains (original section → now) |
|---|---|
| **Overview** (`overview`) — Teams, results and schedule for this edition. | Competition overview (`competition-overview`) |
| **Statistics** (`statistics`) — Sortable player, team and lineup tables, plus team comparison charts. | Statistics tables (`competition-statistics`); Comparisons & coverage (`competition-comparisons`) |
| **Lineups & possessions** (`lineups`) — Which combinations work and how possessions end. | Lineup combinations (`competition-lineups`); Lineup matchups (`competition-matchups`); Possessions (`competition-possessions`) |
| **Playmaking & clutch** (`situations`) — Assist networks and late-game performance. | Playmaking (`competition-playmaking`); Clutch (`competition-clutch`) |
| **Strength & impact** (`strength`) — Opponent-adjusted statistics and RAPM models. | Opponent context (`competition-strength`); RAPM & APM (`competition-rapm`) |

### Teams (`/teams/...?tab=`)

| Tab | Contains (original section → now) |
|---|---|
| **Overview** (`overview`) — Record, scoring and the game log. | Profile & game log (`team-summary`) |
| **Performance** (`performance`) — Advanced statistics, trends and team comparisons. | Advanced statistics & trends (`team-trends`); Team comparisons (`team-comparisons`) |
| **Opponents & tactics** (`opponents`) — Opposition, tactical splits and schedule strength. | Opponent & tactical analysis (`team-opponents`); Tactical splits (`team-tactical`); Schedule strength (`team-strength`) |
| **Lineups** (`lineups`) — Player combinations, matchups and teammates. | Lineup combinations (`team-lineups`) |
| **Impact & rotation** (`rotation`) — On/Off effects, rotations, starters and closers. | On/Off & on-court (`team-impact`); Rotations (`team-rotation`) |
| **Possessions & clutch** (`situations`) — How possessions play out, playmaking and clutch time. | Possessions (`team-possessions`); Playmaking (`team-playmaking`); Clutch (`team-clutch`) |
| **Data & coverage** (`data`) — What is published for this competition. | Data coverage (`team-coverage`) |

### Players (`/players/...?tab=`)

| Tab | Contains (original section → now) |
|---|---|
| **Overview** (`overview`) — Season averages and the game log. | Profile & game log (`player-summary`) |
| **Performance** (`performance`) — Advanced statistics, trends and shot or percentile charts. | Advanced statistics & trends (`player-trends`); Player visualizations (`player-visuals`) |
| **Career** (`career`) — Every indexed edition, development and similar players. | Career analytics & development (`player-career`); Player similarity (`player-similarity`) |
| **Impact** (`impact`) — On/Off, RAPM and combined impact with reliability. | On/Off & on-court (`player-impact`); RAPM & APM (`player-rapm`); Combined impact (`player-combined-impact`) |
| **Teammates & minutes** (`teammates`) — Who they play with and how minutes are used. | Teammates (`player-teammates`); Rotations (`player-rotation`) |
| **Situations** (`situations`) — Playmaking, clutch, wins versus losses and opponent-adjusted shooting. | Playmaking (`player-playmaking`); Clutch (`player-clutch`); W/L splits (`player-tactical`); Opponent-adjusted shooting (`player-strength`) |
| **Data & coverage** (`data`) — What is published for this competition. | Data coverage (`player-coverage`) |

### Games (`/games/...?tab=`)

| Tab | Contains (original section → now) |
|---|---|
| **Box score** (`box`) — Final score, periods and both teams’ box scores. | Box scores (`game-box`) |
| **Game flow & shots** (`flow`) — Score progression, shot locations and play-by-play. | Game flow & shots (`game-flow`); Play-by-play (`game-pbp`) |
| **Lineups & rotation** (`lineups`) — Lineups, On/Off effects and substitutions. | Lineup combinations (`game-lineups`); On/Off & on-court (`game-impact`); Rotations (`game-rotation`) |
| **Possessions & clutch** (`situations`) — Possession outcomes, playmaking and clutch time. | Possessions (`game-possessions`); Playmaking (`game-playmaking`); Clutch (`game-clutch`) |
| **Opponent context** (`context`) — Strength of the opposition in this game. | Opponent context (`game-strength`) |
| **Data quality** (`quality`) — Reconstruction checks and published-data diagnostics. | Quality checks (`game-quality`); Reconstruction details (`game-snapshot`) |

### Top-level pages

| Route | Page title | Purpose |
|---|---|---|
| `/` | Home | Search players, teams, competitions and games, or pick a place to start. |
| `/competitions` | Competitions | Find a tournament or league season, then explore its teams, games and leaders. |
| `/teams` | Teams | Open a team to see how it performs and why. |
| `/players` | Players | Look up a player’s statistics, game log, career and impact. |
| `/games` | Games | Box scores, play-by-play, game flow, lineups and possessions. |
| `/leaders` | Leaders | Who leads a competition in any statistic. |
| `/scouting` | Scouting | Discover players by criteria, find similar players and check schedule strength. |
| `/compare` | Compare | Put two to four players or teams side by side. |
| `/rapm` | Player impact | RAPM: who helps their team win, with uncertainty and reliability checks. |
| `/data` | Data Center | Check what data is available and how fresh it is; manage updates. |


## 5. Architecture decisions

* Tab state lives in the URL, so Back, bookmarks and shared links work; no new store/callback. `render_page(..., tab=None)` keeps the old signature working; without a tab `detail_view` renders everything (old behaviour, used by tests).
* Only the active tab's panels are built on a detail page, which reduces work on open. Analytics stay click-to-load (`prevent_initial_call`); opening a panel never runs a query.
* Chart colours come from one module (`charts/palette.py`) and a test keeps it equal to the CSS tokens.
* Tabs use `html.Li` + `aria-current` (same pattern as the sidebar). Dropdown theming targets the react-select markup used by the pinned `dash==3.4.0`; Dash 4 changes dropdown markup and would need selector updates.

## 6. Install, run, verify (Windows PowerShell 5.1)

```powershell
# 1. Extract the patch ZIP over the repository root (same relative paths), then remove the superseded CSS:
Remove-Item dashboard\assets\10-grid.css, dashboard\assets\11-metrics.css, dashboard\assets\12-outputs.css, dashboard\assets\13-catalog.css, dashboard\assets\14-home.css, dashboard\assets\15-competition-visuals.css, dashboard\assets\15-competition.css, dashboard\assets\16-team-profile.css, dashboard\assets\17-team-visuals.css, dashboard\assets\18-interactive-tables.css, dashboard\assets\19-game-profile.css, dashboard\assets\20-lineups.css
# 2. Run the dashboard tests (existing + new)
python -m unittest discover -s tests -p "test_dashboard*.py"
# 3. Full suite
python -m unittest discover -s tests -p "test_*.py"
# 4. Start the app as before (see README), then hard-refresh the browser (Ctrl+F5) so the new CSS loads.
```

## 7. Test results (what was actually executed)

Executed in the build sandbox, which has **no Dash, Plotly, dash_ag_grid, DuckDB or PyArrow**:

* Baseline of your original source: 987 tests ran; 1 failure (materialization/engine hash test, unrelated to the dashboard), 15 import errors (Plotly missing), 74 skipped (Dash missing).
* After the redesign: 1,025 ran; the same 1 failure and 15 errors; 38 new tests added (23 pure-Python ran and passed; 15 component-tree tests skipped because Dash is absent). No previously passing test changed outcome.
* **Simulated, not real Dash:** a throwaway stand-in for Dash's component objects (kept outside the repo) was used to (a) run the 15 skipped new tests: all 38 passed; (b) run your whole suite on original vs modified code: identical outcomes; (c) re-create the page-content assertions of the HTTP tests (Home, Data Center, route labels, breadcrumbs, panel ids): 31/31 on both; (d) render every route and detail tab to HTML and screenshot it in headless Chromium (desktop and mobile, dark and light, no horizontal overflow, no console errors); (e) exercise the glossary/search JavaScript in a real browser. These prove layout, CSS and the Python component logic, **not** Dash's runtime, callback flow, AG Grid, Plotly charts or the real dataset.
* **Not verified anywhere:** the live app under real Dash 3.4.0, dropdown appearance with Dash's own CSS, real AG Grid and Plotly rendering, behaviour with the 169M-record dataset, the full 1,087-test suite. Please run section 6, steps 2–3, on your machine.

## 8. Known limitations

* Every Dash-dependent test (existing and new) must be run on your machine; any failure there is most likely a props/markup difference my stand-in could not catch.
* Plotly charts use the shared palette but their layout was not visually checked.
* AG Grid tables inherit the new theme variables; density and column widths were not checked with real data.
* Glossary wording follows the repo's own formula documentation; check it against your methodology notes.
