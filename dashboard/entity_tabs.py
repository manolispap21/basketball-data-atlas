"""Workspace tabs for competition, team, player and game pages.

Pure metadata (no Dash, no data access). Every analytical section that used to
be part of one long page is assigned to exactly one tab, so nothing becomes
unreachable; ``?tab=all`` still renders the complete long page. Section keys
are the anchors used by the page builder in ``components/catalog_browser.py``.
"""
from dataclasses import dataclass

ALL = 'all'


@dataclass(frozen=True)
class Tab:
    key: str
    label: str
    blurb: str
    sections: tuple


ENTITY_TABS = {
    'competitions': (
        Tab('overview', 'Overview', 'Teams, results and schedule for this edition.', ('competition-overview',)),
        Tab('statistics', 'Statistics', 'Sortable player, team and lineup tables, plus team comparison charts.',
            ('competition-statistics', 'competition-comparisons')),
        Tab('lineups', 'Lineups & possessions', 'Which combinations work and how possessions end.',
            ('competition-lineups', 'competition-matchups', 'competition-possessions')),
        Tab('situations', 'Playmaking & clutch', 'Assist networks and late-game performance.',
            ('competition-playmaking', 'competition-clutch')),
        Tab('strength', 'Strength & impact', 'Opponent-adjusted statistics and RAPM models.',
            ('competition-strength', 'competition-rapm')),
    ),
    'teams': (
        Tab('overview', 'Overview', 'Record, scoring and the game log.', ('team-summary',)),
        Tab('performance', 'Performance', 'Advanced statistics, trends and team comparisons.',
            ('team-trends', 'team-comparisons')),
        Tab('opponents', 'Opponents & tactics', 'Opposition, tactical splits and schedule strength.',
            ('team-opponents', 'team-tactical', 'team-strength')),
        Tab('lineups', 'Lineups', 'Player combinations, matchups and teammates.', ('team-lineups',)),
        Tab('rotation', 'Impact & rotation', 'On/Off effects, rotations, starters and closers.',
            ('team-impact', 'team-rotation')),
        Tab('situations', 'Possessions & clutch', 'How possessions play out, playmaking and clutch time.',
            ('team-possessions', 'team-playmaking', 'team-clutch')),
        Tab('data', 'Data & coverage', 'What is published for this competition.', ('team-coverage',)),
    ),
    'players': (
        Tab('overview', 'Overview', 'Season averages and the game log.', ('player-summary',)),
        Tab('performance', 'Performance', 'Advanced statistics, trends and shot or percentile charts.',
            ('player-trends', 'player-visuals')),
        Tab('career', 'Career', 'Every indexed edition, development and similar players.',
            ('player-career', 'player-similarity')),
        Tab('impact', 'Impact', 'On/Off, RAPM and combined impact with reliability.',
            ('player-impact', 'player-rapm', 'player-combined-impact')),
        Tab('teammates', 'Teammates & minutes', 'Who they play with and how minutes are used.',
            ('player-teammates', 'player-rotation')),
        Tab('situations', 'Situations', 'Playmaking, clutch, wins versus losses and opponent-adjusted shooting.',
            ('player-playmaking', 'player-clutch', 'player-tactical', 'player-strength')),
        Tab('data', 'Data & coverage', 'What is published for this competition.', ('player-coverage',)),
    ),
    'games': (
        Tab('box', 'Box score', 'Final score, periods and both teams’ box scores.', ('game-box',)),
        Tab('flow', 'Game flow & shots', 'Score progression, shot locations and play-by-play.',
            ('game-flow', 'game-pbp')),
        Tab('lineups', 'Lineups & rotation', 'Lineups, On/Off effects and substitutions.',
            ('game-lineups', 'game-impact', 'game-rotation')),
        Tab('situations', 'Possessions & clutch', 'Possession outcomes, playmaking and clutch time.',
            ('game-possessions', 'game-playmaking', 'game-clutch')),
        Tab('context', 'Opponent context', 'Strength of the opposition in this game.', ('game-strength',)),
        Tab('quality', 'Data quality', 'Reconstruction checks and published-data diagnostics.',
            ('game-quality', 'game-snapshot')),
    ),
}


def tabs_for(kind):
    return ENTITY_TABS.get(kind, ())


def default_tab(kind):
    tabs = tabs_for(kind)
    return tabs[0].key if tabs else None


def resolve_tab(kind, value):
    """Valid tab key, ``ALL`` or the default. Unknown values never raise."""
    if value == ALL:
        return ALL
    keys = {t.key for t in tabs_for(kind)}
    return value if value in keys else default_tab(kind)


def sections_for(kind, tab):
    """Section keys shown for a resolved tab; ``ALL`` yields every section in tab order."""
    if tab == ALL:
        return tuple(s for t in tabs_for(kind) for s in t.sections)
    return next((t.sections for t in tabs_for(kind) if t.key == tab), ())


def all_section_keys(kind):
    return sections_for(kind, ALL)
