"""Presentation metadata, not statistical computation. Percent values are 0–100.

Definitions are scoped to the currently exposed materialized tables. New tables
must register their own semantics when the same field name means something else.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class MetricDisplay:
    name: str
    definition: str
    unit: str
    formatter: str
    width: int = 105

    @property
    def tooltip(self):
        return f'{self.name} — {self.definition} Unit: {self.unit}.'


def metric(name, definition, unit='per game', formatter='bdaDecimal', width=105):
    return MetricDisplay(name, definition, unit, formatter, width)


COMMON = {
    'first_name': metric('First name', 'Player name as published', 'text', 'bdaText', 140),
    'last_name': metric('Last name', 'Player name as published', 'text', 'bdaText', 155),
    'team_name': metric('Team', 'Team name in this competition', 'text', 'bdaText', 225),
    'fg3_pct': metric('Three-point percentage', '100 × three-point field goals made / attempted; pooled over eligible data', 'percent (0–100 scale)', 'bdaPercent'),
    'ts_pct': metric('True shooting percentage', '100 × PTS / [2 × (FGA + 0.44 × FTA)]; pooled over matched inputs, using the box-score free-throw approximation', 'percent (0–100 scale)', 'bdaPercent'),
    'organisation_id': metric('Organisation ID', 'FIBA organisation identifier', 'identifier', 'bdaText'),
    'player_id': metric('Player ID', 'FIBA player identifier', 'identifier', 'bdaText'),
    'size': metric('Combination size', 'Number of players in the combination', 'players', 'bdaInteger'),
}
COUNTS = {'points_per_game': ('Points', 'points scored'), 'opp_points_per_game': ('Opponent points', 'opponent points scored'),
          'reb_total_per_game': ('Total rebounds', 'total rebounds'), 'assists_per_game': ('Assists', 'assists'),
          'steals_per_game': ('Steals', 'steals'), 'blocks_per_game': ('Blocks', 'blocks')}


def per_game(field, scope):
    name, stat = COUNTS[field]
    sample = 'played games with a reported value for this statistic' if scope == 'players' else 'eligible team games with a reported value for this statistic'
    return metric(name + ' per game', f'Total {stat} divided by the number of {sample}. The denominator can differ from GP', 'per game')


SCOPED = {
    'players': {
        'games_played': metric('Games played', 'Games classified as PLAYED; excludes DNP and unknown participation', 'games', 'bdaInteger', 90),
        'minutes_per_game': metric('Minutes per game', 'Reported eligible playing seconds divided by 60 and by played games with known seconds', 'decimal minutes'),
    },
    'teams': {
        'games_played': metric('Games played', 'Games with eligible team box scores', 'games', 'bdaInteger', 90),
        'wins': metric('Wins', 'Wins in eligible team games', 'games', 'bdaInteger', 85),
        'losses': metric('Losses', 'Losses in eligible team games', 'games', 'bdaInteger', 85),
        'box_coverage_pct': metric('Box-score coverage', '100 × eligible team games / scheduled completed games; not possession coverage', 'percent (0–100 scale)', 'bdaPercent', 150),
    },
    'lineups': {
        'players': metric('Player IDs', 'Canonical player identifiers in this combination', 'identifiers', 'bdaText', 300),
        'games': metric('Lineup games', 'Distinct games with recorded lineup rows; not necessarily games with eligible full possessions', 'games', 'bdaInteger', 90),
        'minutes': metric('Lineup minutes', 'Known lineup seconds / 60', 'decimal minutes'),
        'seconds': metric('Lineup seconds', 'Known lineup time in seconds', 'seconds', 'bdaInteger'),
        'plus_minus': metric('Lineup plus/minus', 'Points for minus points against during known lineup segments; not a possession rating', 'points', 'bdaSignedInteger'),
        'full_off_possessions': metric('Full offensive possessions', 'Offensive possessions assigned to players present throughout the possession in eligible games; includes candidate empty tails', 'possessions', 'bdaInteger', 145),
        'full_def_possessions': metric('Full defensive possessions', 'Defensive possessions assigned to players present throughout the possession in eligible games; includes candidate empty tails', 'possessions', 'bdaInteger', 145),
        'full_ortg': metric('Full offensive rating', '100 × full-method offensive points / full-method offensive possessions', 'points per 100 possessions', 'bdaDecimal', 115),
        'full_drtg': metric('Full defensive rating', '100 × full-method defensive points allowed / full-method defensive possessions', 'points per 100 possessions', 'bdaDecimal', 115),
        'full_net_rating': metric('Full net rating', 'Full offensive rating minus full defensive rating; may use different offensive and defensive sample sizes', 'points per 100 possessions', 'bdaSignedDecimal', 125),
        'partial_lineup_games': metric('Partial lineup games', 'Games contributing to this combination whose lineup status is PARTIAL', 'games', 'bdaInteger', 135),
    },
}


def metric_display(dataset, field):
    if field in SCOPED[dataset]:
        return SCOPED[dataset][field]
    if dataset in ('players', 'teams') and field in COUNTS:
        return per_game(field, dataset)
    return COMMON[field]  # fail loudly on an unregistered metric


TABLE_NOTES = {
    'players': 'GP excludes DNP and unknown participation. Per-game denominators can vary by statistic. Shooting percentages use pooled inputs.',
    'teams': 'Team statistics use eligible box scores. Box coverage measures scheduled completed games represented, not possession coverage.',
    'lineups': 'Ratings use the full-possession method, not supported-full. Known lineup minutes, games and full possession samples are distinct. Small samples and partial lineup games limit interpretation.',
}


# Do not import grid_queries here (it imports coverage_message from this module).
_SOURCE_DISPLAY = {
    'team_estimated': ('estimated', 'Estimated possessions: FGA − ORB + TOV + 0.44 × FTA; both sides must have positive estimates.'),
    'team_candidate': ('reconstructed_candidate', 'Candidate counts pass the structural/score consistency gates in the engine; may include review possessions and expected empty tails. Exploratory, not certified.'),
    'team_reference': ('reconstructed_reference_checked', 'Candidate counts restricted to VALID source play-by-play without reference-review flags; boundary reviews and empty tails may remain.'),
    'team_strict': ('reconstructed_strict', 'Reference-checked games restricted to STRUCTURAL_PASS, conservative candidates, no review possessions and no empty tails. Not a guarantee of ground truth.'),
}

_BOX_SAMPLE = {
    'games_played': SCOPED['teams']['games_played'],
    'box_coverage_pct': SCOPED['teams']['box_coverage_pct'],
}

def _source_metrics(source, method):
    def m(name, definition, unit, formatter='bdaDecimal', width=110):
        return metric(name, definition + ' ' + method, unit, formatter, width)
    percent = 'percent (0–100 scale; rates may exceed 100)'
    rating = 'points per 100 possessions'
    return {source+'_'+k: v for k,v in {
        'games': m('Rating sample games','Eligible box games with positive counts on both sides.', 'games','bdaInteger'),
        'coverage_pct': m('Rating sample coverage','100 × rating sample games / eligible box games, not scheduled games.',percent,'bdaPercent',150),
        'ortg': m('Offensive rating','100 × points scored / offensive possessions, pooled over matched games.',rating),
        'drtg': m('Defensive rating','100 × opponent points / opponent possessions, pooled over matched games; lower is better.',rating),
        'net_rating': m('Net rating','Offensive rating minus defensive rating.',rating,'bdaSignedDecimal'),
        'pace': m('Pace','40 × average of the two sides’ pooled possession totals / total game minutes; timed eligible games only.', 'possessions per 40 minutes'),
        'pace_games': m('Pace sample games','Rating sample games with known positive game duration.', 'games','bdaInteger'),
        'possessions': m('Offensive possessions','Pooled team possession count across matched eligible games.', 'possessions','bdaDecimal' if source=='estimated' else 'bdaInteger',125),
        'opp_possessions': m('Defensive possessions','Pooled opponent possession count across matched eligible games.', 'possessions','bdaDecimal' if source=='estimated' else 'bdaInteger',125),
        'ppp': m('Points per possession','Points scored / offensive possessions.', 'points per possession','bdaThreeDecimals'),
        'opponent_ppp': m('Opponent points per possession','Opponent points / opponent possessions.', 'points per possession','bdaThreeDecimals'),
        'tov_pct': m('Turnover rate','100 × team turnovers / offensive possessions in matched games (box turnovers, not a play-by-play turnover count).',percent,'bdaPercent'),
        'opponent_tov_pct': m('Opponent turnover rate','100 × opponent turnovers / opponent possessions in matched games.',percent,'bdaPercent',135),
    }.items()}

for dataset,(source,method) in _SOURCE_DISPLAY.items():
    SCOPED[dataset] = {**_BOX_SAMPLE, **_source_metrics(source,method)}
    TABLE_NOTES[dataset] = method+' Ratings use matched games; coverage is relative to eligible box GP. Pace may use fewer games. No fallback to other possession methods; missing rates remain undefined. Compare teams with sample size and coverage in mind.'

_FACTORS = {
    'efg_pct': ('Effective field goal percentage','100 × (FGM + 0.5 × 3PM) / FGA'),
    'oreb_pct': ('Offensive rebound percentage','100 × ORB / (ORB + opponent DRB)'),
    'ft_made_rate_pct': ('Free throws made rate','100 × FTM / FGA (not FTA/FGA)'),
    'ft_attempt_rate_pct': ('Free throw attempt rate','100 × FTA / FGA (not FTM/FGA)'),
    'fg2_pct': ('Two-point percentage','100 × 2PM / 2PA'),
    'fg3_pct': ('Three-point percentage','100 × 3PM / 3PA'),
    'ft_pct': ('Free throw percentage','100 × FTM / FTA'),
    'ts_pct': ('True shooting percentage','100 × PTS / [2 × (FGA + 0.44 × FTA)]'),
    'three_point_attempt_rate_pct': ('Three-point attempt rate','100 × 3PA / FGA'),
}
SCOPED['team_factors'] = {**_BOX_SAMPLE}
for field,(name,formula) in _FACTORS.items():
    for prefix in ('','opp_'):
        side='Opponent ' if prefix else ''
        SCOPED['team_factors'][prefix+field]=metric(side+name,formula+'; pooled box inputs for '+('the opposing side of each game' if prefix else 'the team')+'. Missing inputs can leave the metric undefined.', 'percent (0–100 scale; some rates may exceed 100)', 'bdaPercent',135 if prefix else 110)
SCOPED['team_factors']['dreb_pct']=metric('Defensive rebound percentage','100 × DRB / (DRB + opponent ORB); pooled box inputs','percent (0–100 scale)','bdaPercent')
for field in ('estimated_games','estimated_coverage_pct','estimated_tov_pct','estimated_opponent_tov_pct'):
    SCOPED['team_factors'][field]=SCOPED['team_estimated'][field]
TABLE_NOTES['team_factors']='Four Factors convention: eFG%, TOV per estimated possession, ORB%, and FTM/FGA. TOV% uses the matched estimated-possession sample; other factors use pooled box inputs, which may cover different games. Opponent columns describe opposing offenses. Lower opponent eFG%, ORB% and FTM/FGA and higher opponent TOV% are generally favorable. No composite score or automatic substitution.'


# Advanced player presentation: matched inputs are pooled by the engine.
from .player_display import PLAYER_VIEWS, PLAYER_NOTES

for dataset, (_, job, rates, default) in PLAYER_VIEWS.items():
    scope = dict(SCOPED['players'])
    scope['position'] = metric('Position','Last non-missing published position in this player/team competition entry','text','bdaText',110)
    scope['points_per_game'] = per_game('points_per_game','players')
    scope['team_player_box_coverage_pct'] = metric('Team player-box coverage','100 × eligible team player-box games / scheduled completed team games; not individual metric coverage','percent (0–100 scale)','bdaPercent',160)
    for field,name in [('fg_attempted_per_game','Field goal attempts'),('fg3_attempted_per_game','Three-point attempts'),('ft_attempted_per_game','Free throw attempts')]:
        scope[field] = metric(name+' per game','Total attempts / played games with known attempt counts','per game')
    for r in rates:
        scope[r.field] = metric(r.name,r.formula+'; pooled matched numerator and denominator. Zero denominator is undefined.',r.unit,r.formatter,120)
        scope[r.field+'_games'] = metric(r.name+' sample games','Played games with a valid matched numerator and denominator (may include zero numerator and zero exposure); not necessarily positive-exposure games','games','bdaInteger',125)
        scope[r.field+'_denominator'] = metric(r.name+' pooled exposure','Sum of matched denominators used by this rate: '+r.denominator,r.denominator,'bdaDecimal',145)
    SCOPED[dataset] = scope
    TABLE_NOTES[dataset] = PLAYER_NOTES[dataset]+' Sample GP and exposure columns are specific to each metric; valid zero-exposure games may count in sample GP. Missing rates are not zero. Filter by exposure before interpreting rankings.'


def coverage_message(summary, freshness, coverage=()):
    """Explain status without treating availability as a freshness/quality guarantee."""
    labels = {'AVAILABLE': 'Published rows available', 'EMPTY': 'Published table empty',
              'DIAGNOSTIC': 'Diagnostic data available', 'NOT_MATERIALIZED': 'Not materialized',
              'UNAVAILABLE': 'Analytics unavailable', 'BLOCKED': 'Materialization blocked',
              'INVALID_PUBLICATION': 'Invalid publication', 'PREVIOUS_ONLY': 'Previous publication only',
              'ERROR': 'Materialization error', 'FAILED': 'Materialization failed'}
    text = '; '.join(f'{labels.get(k, k)} ({k}: {v})' for k,v in sorted(summary.items())) or 'No coverage information'
    if any(item.get('missing_columns') for item in coverage):
        text += '. Some requested columns are absent from one or more publications'
    if freshness == 'NOT_CHECKED':
        text += '. Source freshness: NOT_CHECKED (not compared with current inputs)'
    else:
        text += f'. Source freshness: {freshness}'
    return text + '.'
