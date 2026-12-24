"""Edition-level comparisons, without interpolation across competition cohorts."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty, numeric
from ..services.player_career import metrics, season_key


def career_chart(rows,view,metric,min_games,theme):
    spec=next((m for m in metrics(view) if m[0]==metric),None)
    if spec is None or type(min_games) is not int or not 0<=min_games<=200:
        raise ValueError('Invalid career chart selection.')
    field,label,gp,exposure=spec
    f=figure(label+' by competition edition',theme)
    f.update_xaxes(type='category',title='Season / edition / team (season-label order)',tickangle=-30)
    f.update_yaxes(title=label)
    ordered=sorted(rows,key=season_key)
    def name(r): return escape(f"{r['season']} · {r['competition']} · {r['team']} ({r['competition_id']}/{r['organisation_id']})")
    f.update_xaxes(categoryorder='array',categoryarray=[name(r) for r in ordered])
    groups={}
    for r in ordered:
        if numeric(r.get(field)) and numeric(r.get(gp)) and r[gp]>=min_games:
            groups.setdefault((r['gender'],r['age'],r['type']),[]).append(r)
    if not groups:return empty(f)
    for key,rs in groups.items():
        f.add_trace(go.Scatter(x=[name(r) for r in rs],y=[r[field] for r in rs],name=escape(' · '.join(key)),mode='markers',marker=dict(size=10),customdata=[[r.get(gp),r.get(exposure) if exposure else 'Not applicable',r.get('games_played')] for r in rs],hovertemplate='%{x}<br>Value: %{y:.2f}<br>Matched GP: %{customdata[0]}<br>Exposure: %{customdata[1]}<br>Box played GP: %{customdata[2]}<extra></extra>'))
    return f
