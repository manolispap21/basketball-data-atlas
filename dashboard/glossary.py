"""Plain-language definitions for statistics used across the dashboard.

Presentation metadata only: no data access and no Dash dependency. Definitions
follow the methodology already implemented by the analytics engine and the
column tooltips in ``metric_display``; they explain what a term means, not how
to rank players with it. Percent values use the same 0–100 scale as the tables.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Term:
    key: str
    label: str
    summary: str
    detail: str
    group: str
    aliases: tuple = ()


GROUPS = ('Scoring & shooting', 'Box score', 'Team ratings', 'Lineups & impact', 'Reading the data')

TERMS = (
    Term('ts_pct', 'TS%', 'True shooting percentage',
         '100 × PTS / [2 × (FGA + 0.44 × FTA)]. Scoring efficiency that credits threes and free throws, '
         'using the standard box-score free-throw approximation.', GROUPS[0], ('True shooting', 'TS')),
    Term('efg_pct', 'eFG%', 'Effective field-goal percentage',
         '100 × (FGM + 0.5 × 3PM) / FGA. Field-goal percentage that gives a made three its extra value.',
         GROUPS[0], ('Effective field goal',)),
    Term('fg_pct', 'FG%', 'Field-goal percentage', '100 × field goals made / attempted (twos and threes).', GROUPS[0]),
    Term('fg2_pct', '2P%', 'Two-point percentage', '100 × two-point field goals made / attempted.', GROUPS[0]),
    Term('fg3_pct', '3P%', 'Three-point percentage', '100 × three-point field goals made / attempted.', GROUPS[0]),
    Term('ft_pct', 'FT%', 'Free-throw percentage', '100 × free throws made / attempted.', GROUPS[0]),
    Term('shot_chart', 'Shot chart', 'Where shots were taken',
         'Locations are estimated positions on a half court, in metres, derived from play-by-play data. '
         'Treat them as approximate rather than surveyed coordinates.', GROUPS[0]),

    Term('per_game', 'Per game', 'Average per game played',
         'Total divided by the games with a reported value for that statistic. The denominator can be smaller than '
         'games played when a statistic is missing for some games.', GROUPS[1], ('PTS/G', 'REB/G', 'AST/G')),
    Term('reb', 'REB', 'Rebounds', 'Offensive plus defensive rebounds (ORB, DRB).', GROUPS[1], ('ORB', 'DRB')),
    Term('ast', 'AST', 'Assists', 'Passes that lead directly to a made field goal.', GROUPS[1]),
    Term('tov', 'TOV', 'Turnovers', 'Possessions a player or team loses without a shot attempt.', GROUPS[1]),
    Term('plus_minus', '+/-', 'Plus/minus',
         'Points scored minus points allowed by the team while the player is on the court. It reflects the team and '
         'the teammates around the player, not the player alone.', GROUPS[1], ('Plus/minus',)),
    Term('eff', 'EFF', 'Efficiency',
         'The box-score efficiency value published for each game. Useful as a quick summary, but it weighs all '
         'events equally and ignores playing time.', GROUPS[1], ('Efficiency',)),
    Term('game_score', 'Game score', 'Single-game box-score summary',
         'PTS + 0.4·FGM − 0.7·FGA − 0.4·(FTA − FTM) + 0.7·ORB + 0.3·DRB + STL + 0.7·AST + 0.7·BLK − 0.4·PF − TOV.',
         GROUPS[1]),
    Term('dnp', 'DNP', 'Did not play',
         'A listed player who did not enter the game. DNP and unknown participation are kept separate and are '
         'never treated as zero statistics.', GROUPS[1], ('Unknown participation',)),

    Term('ortg', 'ORtg', 'Offensive rating',
         '100 × points scored / offensive possessions, pooled over the matched games.', GROUPS[2],
         ('Offensive rating',)),
    Term('drtg', 'DRtg', 'Defensive rating',
         '100 × opponent points / opponent possessions. Lower is better.', GROUPS[2], ('Defensive rating',)),
    Term('net_rating', 'Net Rating', 'Points per 100 possessions, for minus against',
         'Offensive rating minus defensive rating. Positive means the team outscores opponents per possession.',
         GROUPS[2], ('NetRtg', 'Net rating')),
    Term('pace', 'Pace', 'Possessions per 40 minutes',
         '40 × the average of both sides’ possessions / game minutes, over timed eligible games.', GROUPS[2]),
    Term('four_factors', 'Four Factors', 'What wins games',
         'Shooting (eFG%), turnovers (TOV per possession), rebounding (ORB%) and getting to the line (FTM/FGA).',
         GROUPS[2]),
    Term('sos', 'Schedule strength', 'Quality of opposition faced',
         'Compares results with the strength of opponents so teams and players from different schedules can be '
         'read fairly. Values from different competitions remain descriptive, not a strength ranking.', GROUPS[2],
         ('Opponent-adjusted',)),

    Term('on_off', 'On/Off', 'Team results with a player on versus off the court',
         'Compares the team’s ratings while the player is on court with the ratings while the player sits. It '
         'is descriptive: teammates, opponents and minutes all influence it.', GROUPS[3], ('ON/OFF', 'On-court')),
    Term('lineup', 'Lineup combination', 'A group of two to five players on court together',
         'Pairs, trios, quads and fives are ranked by minutes and possession ratings. Combinations overlap, so '
         'their rows should never be added together.', GROUPS[3], ('Lineups',)),
    Term('stint', 'Stint', 'An uninterrupted spell on court',
         'The time between two substitutions for a given set of players. Rotations show stints over the game.',
         GROUPS[3], ('Rotations', 'Starters', 'Closers')),
    Term('possession', 'Possession methods', 'How possessions are credited to players',
         'Full: all selected players were on court for the whole possession. Supported full: the same, excluding '
         'candidate empty tails. Terminal: the players were on court when the possession ended.', GROUPS[3],
         ('Supported full', 'Terminal')),
    Term('clutch', 'Clutch', 'Close games late',
         'The last five minutes of the fourth quarter or any overtime, with the score margin at most five points.',
         GROUPS[3]),
    Term('rapm', 'RAPM', 'Regularized adjusted plus-minus',
         'A regularized regression estimate of a player’s impact per 100 possessions after accounting for '
         'teammates and opponents. Regularization pulls uncertain estimates toward zero. Always read it with its '
         'sample size and uncertainty.', GROUPS[3], ('APM', 'Adjusted plus-minus')),
    Term('uncertainty', 'Model reliability', 'How much to trust a rating',
         'Bootstrap bounds show how much a rating moves when games are resampled; leave-one-game-out shifts show '
         'how much one game changes it. Wide bounds mean the estimate is not reliable.', GROUPS[3],
         ('Bootstrap', 'LOGO')),

    Term('missing', '—', 'Missing value',
         'A dash means the value is missing or undefined. A zero means a recorded zero. They are never mixed.',
         GROUPS[4], ('Missing data',)),
    Term('catalog', 'Catalog snapshot', 'The list of known competitions, teams, players and games',
         'A published index of what exists locally. It describes available entries, not verified statistics.',
         GROUPS[4], ('Snapshot',)),
    Term('freshness', 'Freshness', 'How recent the local data is',
         'Source freshness compares the local snapshot with the last check. The dashboard works offline and does '
         'not contact FIBA unless an update workflow is started explicitly.', GROUPS[4]),
)

_BY_LABEL = {}
for _term in TERMS:
    for _name in (_term.label, _term.summary, *_term.aliases):
        _BY_LABEL.setdefault(_name.casefold(), _term)


def find(label):
    """Return the Term for a label or alias, or None. Matching ignores case."""
    if not isinstance(label, str):
        return None
    return _BY_LABEL.get(label.strip().casefold())


def tooltip(term):
    return f'{term.summary}. {term.detail}'


def grouped():
    """Terms in display order, grouped for the glossary drawer."""
    return tuple((group, tuple(t for t in TERMS if t.group == group)) for group in GROUPS)
