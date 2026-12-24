"""Directed assist matrix for observed credit links; absent edges are not zero."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty
from ..services.playmaking import label

METRICS={'assists':'Linked assists','points_created':'Linked points created'}


def matrix(rows,metric,theme):
    f=figure('Passer → receiver · '+METRICS[metric],theme)
    if not rows:return empty(f)
    if len({r['organisation_id'] for r in rows})!=1:raise ValueError('One team per assist matrix.')
    names={}
    for r in rows:
        for role in ('passer','receiver'):names[r[role+'_id']]=label(r,role)
    ids=sorted(names,key=lambda p:(names[p],p))
    if len(ids)>32:
        f.add_annotation(text='More than 32 linked players; use the complete table.',xref='paper',yref='paper',x=.5,y=.5,showarrow=False);return f
    edges={(r['passer_id'],r['receiver_id']):r for r in rows}
    z=[[edges[a,b][metric] if (a,b) in edges else None for b in ids] for a in ids]
    custom=[[[edges[a,b]['assists'],edges[a,b]['points_created'],edges[a,b].get('games',1)] if (a,b) in edges else [None,None,None] for b in ids] for a in ids]
    labels=[escape(names[i]) for i in ids]
    f.add_trace(go.Heatmap(x=labels,y=labels,z=z,customdata=custom,colorscale='Blues',zmin=0,hoverongaps=False,colorbar=dict(title=METRICS[metric]),hovertemplate='Passer: %{y}<br>Receiver: %{x}<br>Linked assists: %{customdata[0]}<br>Linked points: %{customdata[1]}<br>Games with edge: %{customdata[2]}<extra></extra>'))
    f.update_xaxes(title='Receiver',tickangle=-45,type='category');f.update_yaxes(title='Passer',autorange='reversed',type='category');f.update_layout(height=max(420,240+25*len(ids)))
    return f
