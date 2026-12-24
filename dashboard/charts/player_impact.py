"""ON/OFF charts use the published per-state ratings, never summed player effects."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty, numeric
from ..services.player_impact import eligible_rating_rows
from ..services.lineup_explorer import METHODS


def player_label(row):
    name=' '.join(str(row[k]) for k in ('first_name','last_name') if row.get(k)) or 'Player'
    return f"{name} ({row['player_id']}) · {row.get('team_code') or row['organisation_id']}"


def rating_chart(rows,method,minutes,possessions,theme,player=False):
    eligible=eligible_rating_rows(rows,method,minutes,possessions)
    f=figure('Team ratings · '+METHODS[method]+' · ON vs OFF',theme)
    p=method+'_'
    if player and len(eligible)==1:
        r=eligible[0]
        if not any(numeric(r.get(s+'_'+p+k)) for s in ('on','off') for k in ('ortg','drtg','net_rating')):return empty(f)
        for state,color in (('on','#f97316'),('off','#38bdf8')):
            sample=[r.get(state+'_minutes'),r.get(state+'_'+p+'off_possessions'),r.get(state+'_'+p+'def_possessions')]
            f.add_trace(go.Bar(name=state.upper(),x=['ORtg','DRtg','NetRtg'],y=[r.get(state+'_'+p+k) for k in ('ortg','drtg','net_rating')],marker_color=color,customdata=[sample]*3,hovertemplate='%{x}: %{y:.1f}<br>Stint MIN: %{customdata[0]:.1f}<br>Off / def poss.: %{customdata[1]} / %{customdata[2]}<extra></extra>'))
        f.update_layout(barmode='group');return f
    clean=[r for r in eligible if numeric(r.get(p+'net_rating_diff'))]
    if not clean:return empty(f)
    clean.sort(key=lambda r:(-r['on_minutes'],r['organisation_id'],r['player_id']))
    clean=clean[:24]  # most ON minutes; table contains every eligible row
    clean.sort(key=lambda r:-r[p+'net_rating_diff'])
    vals=[r[p+'net_rating_diff'] for r in clean]
    f.add_trace(go.Bar(y=[escape(player_label(r)) for r in clean],x=vals,orientation='h',marker_color=['#38bdf8' if v>=0 else '#e87979' for v in vals],customdata=[[r.get(k) for k in ('on_minutes','off_minutes','on_'+p+'net_rating','off_'+p+'net_rating','on_'+p+'off_possessions','on_'+p+'def_possessions','off_'+p+'off_possessions','off_'+p+'def_possessions')] for r in clean],hovertemplate='%{y}<br>ON − OFF NetRtg: %{x:.1f}<br>ON / OFF min: %{customdata[0]:.1f} / %{customdata[1]:.1f}<br>ON / OFF NetRtg: %{customdata[2]:.1f} / %{customdata[3]:.1f}<br>ON off / def poss.: %{customdata[4]} / %{customdata[5]}<br>OFF off / def poss.: %{customdata[6]} / %{customdata[7]}<extra></extra>'))
    f.update_layout(height=max(340,120+29*len(clean)),title_text='ON − OFF Net Rating · up to 24 by ON minutes')
    f.update_yaxes(autorange='reversed');f.update_xaxes(title='Points per 100 possessions · ON minus OFF',zeroline=True)
    return f
