"""Shared basketball metrics. Percentages are on a 0–100 scale."""
import math


def finite(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def ratio(n, d, scale=1):
    return scale * float(n) / float(d) if finite(n) and finite(d) and d > 0 else math.nan


def estimate_possessions(fga, oreb, turnovers, fta):
    if not all(finite(x) for x in (fga, oreb, turnovers, fta)):
        return math.nan
    value = fga - oreb + turnovers + .44 * fta
    return value if value > 0 else math.nan


def box_metrics(s, opp):
    def g(k): return s.get(k, math.nan)
    def o(k): return opp.get(k, math.nan)
    fga, fta, pts = g('fg_attempted'), g('ft_attempted'), g('points')
    out = {k + '_pct': ratio(g(k+'_made'), g(k+'_attempted'), 100)
           for k in ('fg','fg2','fg3','ft')}
    out.update(efg_pct=ratio(g('fg_made')+.5*g('fg3_made'),fga,100),
               ts_pct=ratio(pts,2*(fga+.44*fta),100),
               three_point_attempt_rate_pct=ratio(g('fg3_attempted'),fga,100),
               ft_attempt_rate_pct=ratio(fta,fga,100),
               ft_made_rate_pct=ratio(g('ft_made'),fga,100),
               oreb_pct=ratio(g('reb_offensive'),g('reb_offensive')+o('reb_defensive'),100),
               dreb_pct=ratio(g('reb_defensive'),g('reb_defensive')+o('reb_offensive'),100),
               treb_pct=ratio(g('reb_total'),g('reb_total')+o('reb_total'),100),
               assist_turnover_ratio=ratio(g('assists'),g('turnovers')),
               assisted_fg_proxy_pct=ratio(g('assists'),g('fg_made'),100),
               points_from_2_pct=ratio(2*g('fg2_made'),pts,100),
               points_from_3_pct=ratio(3*g('fg3_made'),pts,100),
               points_from_ft_pct=ratio(g('ft_made'),pts,100))
    return out


def possession_metrics(points, opp_points, turnovers, opp_turnovers, poss, opp_poss, minutes):
    ortg=ratio(points,poss,100); drtg=ratio(opp_points,opp_poss,100)
    return dict(ortg=ortg, drtg=drtg, net_rating=ortg-drtg,
                ppp=ratio(points,poss), opponent_ppp=ratio(opp_points,opp_poss),
                tov_pct=ratio(turnovers,poss,100), opponent_tov_pct=ratio(opp_turnovers,opp_poss,100),
                pace=ratio((poss+opp_poss)/2,minutes,40))
