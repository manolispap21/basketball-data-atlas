"""Player rate components. Minute-scaled opportunities are estimates, not on-court counts."""
import math
from .metrics import ratio, finite
from .team_stats import SOURCES

NAN=math.nan
COUNTS=tuple('points fg_made fg_attempted fg2_made fg2_attempted fg3_made fg3_attempted ft_made ft_attempted reb_offensive reb_defensive reb_total assists steals blocks blocks_received turnovers fouls fouls_drawn'.split())
TOTALS=COUNTS+('efficiency','plus_minus','game_score','seconds_played')
PER_RATE=COUNTS+('plus_minus',)


def game_score(p):
    g=lambda k:p.get(k,NAN)
    return (g('points')+.4*g('fg_made')-.7*g('fg_attempted')-.4*(g('ft_attempted')-g('ft_made'))+.7*g('reb_offensive')+.3*g('reb_defensive')+g('steals')+.7*g('assists')+.7*g('blocks')-.4*g('fouls')-g('turnovers'))


def components(p,t):
    """Return numerator/denominator pairs; only matched positive exposures aggregate."""
    g=lambda k:p.get(k,NAN)
    a=lambda k:t.get(k,NAN)
    share=ratio(g('seconds_played'),a('game_minutes')*60)
    if not finite(share) or not 0<share<=1:share=NAN
    used=g('fg_attempted')+.44*g('ft_attempted')+g('turnovers')
    out={k+'_pct':(g(k+'_made'),g(k+'_attempted')) for k in ('fg','fg2','fg3','ft')}
    out.update(efg_pct=(g('fg_made')+.5*g('fg3_made'),g('fg_attempted')),
        ts_pct=(g('points'),2*(g('fg_attempted')+.44*g('ft_attempted'))),
        three_point_attempt_rate_pct=(g('fg3_attempted'),g('fg_attempted')),
        ft_attempt_rate_pct=(g('ft_attempted'),g('fg_attempted')),
        tov_pct=(g('turnovers'),used),
        estimated_usg_pct=(used,share*(a('fg_attempted')+.44*a('ft_attempted')+a('turnovers'))),
        estimated_ast_pct=(g('assists'),share*a('fg_made')-g('fg_made')),
        estimated_oreb_pct=(g('reb_offensive'),share*(a('reb_offensive')+a('opp_reb_defensive'))),
        estimated_dreb_pct=(g('reb_defensive'),share*(a('reb_defensive')+a('opp_reb_offensive'))),
        estimated_treb_pct=(g('reb_total'),share*(a('reb_total')+a('opp_reb_total'))),
        estimated_blk_pct=(g('blocks'),share*(a('opp_fg_attempted')-a('opp_fg3_attempted'))),
        assist_turnover_ratio=(g('assists'),g('turnovers')))
    for k in PER_RATE:out[k+'_per40']=(g(k),g('seconds_played')/2400)
    for source in SOURCES:
        off=share*a(source+'_possessions'); deff=share*a(source+'_opp_possessions')
        out[source+'_stl_pct_estimated']=(g('steals'),deff)
        for k in PER_RATE:
            # Consistent pace-based denominator for all counting stats.
            out[source+'_'+k+'_per100_estimated']=(g(k),(off+deff)/2)
    return out


def scale(name):return 100 if name.endswith(('_pct','_pct_estimated','_per100_estimated')) else 1


def add_rates(row,pairs):
    for name,(n,d) in pairs.items():
        row[name]=ratio(n,d,scale(name))
        # Zero opportunities with zero events are valid in pooled ratios (e.g. no FTA).
        valid=finite(n) and finite(d) and (d>0 or (d==0 and n==0))
        row[name+'_numerator']=n if valid else NAN
        row[name+'_denominator']=d if valid else NAN
    return row
