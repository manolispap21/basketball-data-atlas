"""Pair heatmaps, never inferred zeros or diagonal self-pairs."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty, numeric
from ..services.teammates import METRICS, matrix


def pair_heatmap(rows, names, player, method, metric, theme):
    f=figure('Shared-court pairs · '+METRICS[metric],theme)
    x,y,z,samples=matrix(rows,player,method,metric)
    if not any(numeric(v) for r in z for v in r):return empty(f)
    def label(pid): return escape(str(names.get(str(pid),'ID '+str(pid))))+' ('+str(pid)+')'
    options=dict(colorscale='RdBu' if metric in ('net_rating','plus_minus') else 'Viridis',colorbar=dict(title=METRICS[metric]),hoverongaps=False)
    if metric in ('net_rating','plus_minus'): options['zmid']=0
    f.add_trace(go.Heatmap(x=[label(p) for p in x],y=[label(p) for p in y],z=z,customdata=samples,hovertemplate='%{y} / %{x}<br>'+METRICS[metric]+': %{z:.2f}<br>Shared min: %{customdata[0]:.1f}<br>Off / def poss.: %{customdata[1]} / %{customdata[2]}<br>GP: %{customdata[3]}<extra></extra>',**options))
    f.update_layout(height=max(340,min(1500,180+32*len(y))))
    f.update_xaxes(type='category',tickangle=-45); f.update_yaxes(type='category',autorange='reversed')
    return f
