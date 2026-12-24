"""Possession distribution by published bucket; no pooled team percentages."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty
from ..services.possession_explorer import DIMENSIONS

METRICS={'share_pct':'Share (%)','ppp':'Points per possession','floor_pct':'Scoring possessions (%)','seconds_per_possession':'Seconds per possession','turnovers_per100':'Turnovers per 100 possessions'}


def distribution(rows,dimension,metric,theme):
    f=figure(DIMENSIONS[dimension]+' · '+METRICS[metric],theme)
    groups={}
    for r in rows:groups.setdefault((r['organisation_id'],r['direction']),[]).append(r)
    if not groups or len(groups)>4:return empty(f)
    for i,((org,direction),rs) in enumerate(sorted(groups.items())):
        rs=sorted(rs,key=lambda r: int(r['bucket']) if dimension=='POINTS' else r['bucket'])
        name=escape(str(rs[0].get('team_code') or org))+' · '+direction+' · '+str(org)
        f.add_trace(go.Bar(x=[escape(r['bucket']) for r in rs],y=[r[metric] for r in rs],name=name,marker_color=('#f97316','#38bdf8','#a78bfa','#94a3b8')[i],customdata=[[r['possessions'],r['points'],r['represented_games']] for r in rs],hovertemplate='%{x}<br>%{y:.2f}<br>Possessions: %{customdata[0]}<br>Points: %{customdata[1]}<br>Represented GP: %{customdata[2]}<extra>%{fullData.name}</extra>'))
    f.update_layout(barmode='group');f.update_xaxes(type='category');f.update_yaxes(title=METRICS[metric]);return f
