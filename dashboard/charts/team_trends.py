"""Team game trends; categorical order preserves multiple games on the same date."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty
from ..services.team_trends import number, rolling
from ..services.grid_queries import TEAM_RATING_SOURCES
from ..services.team_profile import game_outcome


def game_label(row):
    date=str(row.get('game_date_time') or 'Unknown date')[:10]
    opponent=str(row.get('opp_team_name') or 'Unknown opponent')
    return escape(f"{date} · {opponent} · {row.get('game_id','—')} · {game_outcome(row)}")


def trend_chart(rows,method,metric,theme):
    source,_,label=TEAM_RATING_SOURCES[method]
    if metric=='ratings':
        fields=((source+'_ortg','ORtg','#F97316'),(source+'_drtg','DRtg','#38BDF8'),(source+'_net_rating','NetRtg','#94A3B8'))
        title='Ratings by game · '+label; unit='Points per 100 possessions'
    elif metric=='shooting':
        fields=(('fg3_pct','3P%','#F97316'),('opp_fg3_pct','Opp 3P%','#38BDF8'),('ts_pct','TS%','#94A3B8'))
        title='Shooting by game';unit='Percentage points'
    elif metric=='points':
        fields=(('points','Points','#F97316'),('opp_points','Opponent points','#38BDF8'),('point_diff','Point difference','#94A3B8'))
        title='Scoring by game';unit='Points'
    else: raise ValueError('Unknown trend chart')
    f=figure(title,theme);f.update_xaxes(type='category',title='Published games (date / game ID order)',tickangle=-30,automargin=True);f.update_yaxes(title=unit)
    if not rows or not any(number(r.get(k)) for r in rows for k,_,_ in fields): return empty(f)
    x=[game_label(r) for r in rows]
    for k,name,color in fields:
        sample = [[r.get(source+'_possessions'),r.get(source+'_opp_possessions')] for r in rows] if metric=='ratings' else None
        hover='%{x}<br>'+name+': %{y:.1f}'+('<br>Off poss.: %{customdata[0]}<br>Def poss.: %{customdata[1]}' if sample is not None else '')+'<extra></extra>'
        f.add_trace(go.Scatter(x=x,y=[r.get(k) if number(r.get(k)) else None for r in rows],name=name,mode='lines+markers',connectgaps=False,line={'color':color},customdata=sample,hovertemplate=hover))
    if metric=='ratings':
        agg=rolling(rows,method)
        f.add_trace(go.Scatter(x=x,y=[r['net_rating'] if r else None for r in agg],name='NetRtg · trailing 3 games',mode='lines',connectgaps=False,line={'color':'#A78BFA','dash':'dash'},customdata=[r['rating_games'] if r else None for r in agg],hovertemplate='%{x}<br>NetRtg: %{y:.1f}<br>Eligible games: %{customdata}/3<extra></extra>'))
    return f
