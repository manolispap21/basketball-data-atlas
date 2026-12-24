"""Chronological player trends using published rates and pooled exposures."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty
from ..services.player_trends import played, rolling, number
from ..services.team_profile import game_outcome


def trend_chart(rows, rate, window, theme):
    f=figure(rate.label+' by played game',theme)
    f.update_xaxes(type='category',title='Played games (date / game ID order)',tickangle=-30)
    f.update_yaxes(title=rate.unit)
    a=played(rows); k=rate.field
    if not a or not any(number(r.get(k)) for r in a): return empty(f)
    x=[escape(f"{str(r.get('game_date_time') or 'Unknown date')[:10]} · {r.get('opp_team_code') or 'Unknown opponent'} · {r['game_id']} · {game_outcome(r)}") for r in a]
    f.add_trace(go.Scatter(x=x,y=[r[k] if number(r.get(k)) else None for r in a],name=rate.label,mode='lines+markers',connectgaps=False,line={'color':'#F97316'},customdata=[[r.get(k+'_denominator'),r.get('seconds_played')] for r in a],hovertemplate='%{x}<br>Value: %{y:.2f}<br>Exposure: %{customdata[0]}<br>Playing seconds: %{customdata[1]}<extra></extra>'))
    agg=rolling(a,k,window)
    f.add_trace(go.Scatter(x=x,y=[r['value'] if r else None for r in agg],name=f'Trailing {window} played games (pooled)',mode='lines',connectgaps=False,line={'color':'#38BDF8','dash':'dash'},customdata=[[r['games'],r['exposure']] if r else [None,None] for r in agg],hovertemplate='%{x}<br>Pooled value: %{y:.2f}<br>Matched GP: %{customdata[0]}<br>Exposure: %{customdata[1]}<extra></extra>'))
    return f
