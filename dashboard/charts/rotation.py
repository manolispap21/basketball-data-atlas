"""Timeline of observed player spells, not inferred substitution or OFF data."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty
from ..services.rotation import unknown_intervals


def label(r):
    name=' '.join(str(r[k]) for k in ('first_name','last_name') if r.get(k)) or 'Player'
    return f"{name} ({r['player_id']}) · {r.get('team_code') or r['organisation_id']}"


def timeline(rows,spells,duration,theme):
    f=figure('Observed player rotation · elapsed game minutes',theme)
    if not rows or not duration:return empty(f)
    rows=sorted(rows,key=lambda r:(r['organisation_id'],r.get('starter')!=1,-r['seconds'],r['player_id']))
    labels={(r['organisation_id'],r['player_id']):escape(label(r)) for r in rows}
    orgs=sorted({r['organisation_id'] for r in rows})
    unknown_legend=True
    for i,org in enumerate(orgs):
        gaps=unknown_intervals(spells,org,duration)
        ys=[labels[r['organisation_id'],r['player_id']] for r in rows if r['organisation_id']==org]
        if gaps:
            f.add_trace(go.Bar(name='Unknown lineup time',showlegend=unknown_legend,orientation='h',y=[y for y in ys for _ in gaps],base=[a/60 for _ in ys for a,b in gaps],x=[(b-a)/60 for _ in ys for a,b in gaps],marker_color='#94a3b8',opacity=.28,hovertemplate='%{y}<br>Unknown lineup interval<extra></extra>'))
            unknown_legend=False
        ss=[s for s in spells if s['organisation_id']==org and s['seconds']>0]
        if not ss:continue
        f.add_trace(go.Bar(name=escape(str(next(r.get('team_code') or org for r in rows if r['organisation_id']==org))),orientation='h',y=[labels[s['organisation_id'],s['player_id']] for s in ss],base=[s['start_elapsed']/60 for s in ss],x=[s['seconds']/60 for s in ss],marker_color=('#f97316','#38bdf8')[i%2],customdata=[[s['period_number'],s['start_elapsed'],s['end_elapsed'],s['plus_minus'],s['start_reason'],s['end_reason']] for s in ss],hovertemplate='%{y}<br>Period %{customdata[0]}<br>Elapsed seconds: %{customdata[1]}–%{customdata[2]}<br>+/-: %{customdata[3]}<br>%{customdata[4]} → %{customdata[5]}<extra></extra>'))
    for sec in list(range(600,2401,600))+list(range(2700,int(duration),300)):
        if sec<duration:f.add_vline(x=sec/60,line_dash='dot',line_color='#94a3b8',opacity=.5)
    f.update_layout(barmode='overlay',height=max(370,130+27*len(rows)))
    f.update_xaxes(range=[0,duration/60],title='Elapsed game minutes')
    f.update_yaxes(categoryorder='array',categoryarray=list(labels.values()),autorange='reversed',automargin=True)
    return f
