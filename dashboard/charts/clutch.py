"""Event plus/minus comparison; no inference from possession ratings."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty


def comparison(rows,view,theme):
    f=figure('Clutch event plus/minus · up to 24 rows by observed minutes',theme)
    if not rows:return empty(f)
    rows=sorted(rows,key=lambda r:(-r['seconds'],r['organisation_id'],str(r.get('group')),r.get('period_number',0)))[:24]
    def label(r):
        name=str(r.get('display_name') or r.get('team_code') or r['organisation_id'])
        if r.get('kind')=='player':name+=f" · {r['group']}"
        name+=f" · {r['organisation_id']}"
        if view=='periods':name+=f" · {'Q4' if r['period_number']==4 else 'OT'+str(r['period_number']-4)}"
        return escape(name)
    f.add_trace(go.Bar(orientation='h',x=[r['plus_minus'] for r in rows],y=[label(r) for r in rows],marker_color=['#f97316' if r['plus_minus']>=0 else '#38bdf8' for r in rows],customdata=[[r['minutes'],r['points_for'],r['points_against'],r['off_possessions'],r['def_possessions']] for r in rows],hovertemplate='%{y}<br>+/-: %{x:+d}<br>Observed MIN: %{customdata[0]:.1f}<br>Event score: %{customdata[1]}–%{customdata[2]}<br>Off / def possession sample: %{customdata[3]} / %{customdata[4]}<extra></extra>'))
    f.update_yaxes(autorange='reversed');f.update_xaxes(title='Event plus/minus',zeroline=True)
    f.update_layout(height=max(340,140+27*len(rows)))
    return f
