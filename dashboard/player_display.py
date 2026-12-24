"""UI contracts for published player rates. No computations or engine imports.

Each rate exposes its own matched-game count and pooled denominator because
neither overall GP nor total minutes guarantees eligibility for every metric.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class PlayerRate:
    field: str
    label: str
    name: str
    formula: str
    denominator: str
    unit: str = 'percent (0–100 scale; some rates may exceed 100)'
    formatter: str = 'bdaPercent'


R = PlayerRate
SHOOTING = (
    R('fg_pct','FG%','Field goal percentage','100 × FGM / FGA','field goal attempts'),
    R('fg2_pct','2P%','Two-point percentage','100 × 2PM / 2PA','two-point attempts'),
    R('fg3_pct','3P%','Three-point percentage','100 × 3PM / 3PA','three-point attempts'),
    R('ft_pct','FT%','Free throw percentage','100 × FTM / FTA','free throw attempts'),
    R('efg_pct','eFG%','Effective field goal percentage','100 × (FGM + 0.5 × 3PM) / FGA','field goal attempts'),
    R('ts_pct','TS%','True shooting percentage','100 × PTS / [2 × (FGA + 0.44 × FTA)]','2 × (FGA + 0.44 × FTA), not a shot count'),
    R('three_point_attempt_rate_pct','3PA/FGA %','Three-point attempt rate','100 × 3PA / FGA','field goal attempts'),
    R('ft_attempt_rate_pct','FTA/FGA %','Free throw attempt rate','100 × FTA / FGA','field goal attempts'),
)
ROLE = (
    R('estimated_usg_pct','Est. USG%','Estimated usage percentage','100 × (FGA + 0.44 × FTA + TOV) / [s × (team FGA + 0.44 × team FTA + team TOV)]','minute-scaled team usage opportunities'),
    R('estimated_ast_pct','Est. AST%','Estimated assist percentage','100 × AST / (s × team FGM − player FGM)','minute-scaled teammate made field goals'),
    R('estimated_oreb_pct','Est. ORB%','Estimated offensive rebound percentage','100 × ORB / [s × (team ORB + opponent DRB)]','minute-scaled offensive rebound opportunities'),
    R('estimated_dreb_pct','Est. DRB%','Estimated defensive rebound percentage','100 × DRB / [s × (team DRB + opponent ORB)]','minute-scaled defensive rebound opportunities'),
    R('estimated_treb_pct','Est. TRB%','Estimated total rebound percentage','100 × REB / [s × (team REB + opponent REB)]','minute-scaled total rebound opportunities'),
    R('estimated_stl_pct_estimated','Est. STL%','Estimated steal percentage (box possessions)','100 × STL / (s × opponent estimated possessions)','minute-scaled opponent estimated possessions'),
    R('estimated_blk_pct','Est. BLK%','Estimated block percentage','100 × BLK / [s × (opponent FGA − opponent 3PA)]','minute-scaled opponent two-point attempts'),
    R('tov_pct','TOV%','Player turnover percentage','100 × TOV / (FGA + 0.44 × FTA + TOV)','player usage opportunities'),
    R('assist_turnover_ratio','AST/TOV','Assist to turnover ratio','AST / TOV','turnovers','assists per turnover','bdaDecimal'),
)
COUNTING = (
    ('points','PTS','Points'),('reb_total','REB','Total rebounds'),('reb_offensive','ORB','Offensive rebounds'),
    ('reb_defensive','DRB','Defensive rebounds'),('assists','AST','Assists'),('steals','STL','Steals'),
    ('blocks','BLK','Blocks'),('turnovers','TOV','Turnovers'),('fouls','PF','Fouls'),('plus_minus','+/-','Plus/minus'),
)
PER40 = tuple(R(k+'_per40', label+'/40', name+' per 40', name+' / (eligible playing seconds / 2400)',
                'eligible playing seconds / 2400', 'per 40 minutes', 'bdaSignedDecimal' if k=='plus_minus' else 'bdaDecimal')
              for k,label,name in COUNTING)
PLAYER_POSSESSION_SOURCES = {
    'player_per100_estimated': ('estimated','players_box','Estimated (box)'),
    'player_per100_candidate': ('reconstructed_candidate','players','Reconstructed candidate'),
    'player_per100_reference': ('reconstructed_reference_checked','players','Reconstructed reference-checked'),
    'player_per100_strict': ('reconstructed_strict','players','Reconstructed strict'),
}
PLAYER_VIEWS = {
    'player_shooting': ('Player shooting & efficiency','players_box',SHOOTING,'ts_pct'),
    'player_role': ('Player role & estimated opportunity rates','players_box',ROLE,'estimated_usg_pct'),
    'player_per40': ('Player production per 40 minutes','players_box',PER40,'points_per40'),
}
for dataset,(source,job,label) in PLAYER_POSSESSION_SOURCES.items():
    rates = tuple(R(source+'_'+k+'_per100_estimated', label2+'/100', name+' per 100 (estimated player exposure)',
                    '100 × '+name+' / [s × (team + opponent possessions) / 2]',
                    'minute-scaled mean of team and opponent possessions', 'per 100 estimated player possessions',
                    'bdaSignedDecimal' if k=='plus_minus' else 'bdaDecimal') for k,label2,name in COUNTING)
    rates += (R(source+'_stl_pct_estimated','Est. STL%','Estimated steal percentage',
                '100 × STL / (s × opponent possessions)','minute-scaled opponent possessions'),)
    PLAYER_VIEWS[dataset]=('Player per 100 · '+label,job,rates,source+'_points_per100_estimated')

PLAYER_NOTES = {
    'player_shooting': 'Pooled shooting inputs; TS uses the 0.44 free-throw approximation. Attempts and matched games vary by metric. A zero denominator leaves the rate undefined.',
    'player_role': 'Est. rates use s = eligible player seconds / team game seconds. They are minute-scaled box-score proxies, not observed on-court opportunities. Time or team-reference failures can suppress estimates. Player TOV% uses usage opportunities, not team possession counts.',
    'player_per40': 'Per-40 rates use validated player time and matched box counts. They do not predict production over a full game.',
}
for dataset,(source,job,label) in PLAYER_POSSESSION_SOURCES.items():
    PLAYER_NOTES[dataset] = label+' team possessions; s = eligible player seconds / team game seconds. Player exposure is estimated by minute share, even when team possessions are reconstructed. Not observed on-court possession counts. No fallback to other methods.'
