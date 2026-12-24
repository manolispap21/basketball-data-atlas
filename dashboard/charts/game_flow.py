"""Game score step charts and empirical FIBA half-court visualization."""
from html import escape
import math
import plotly.graph_objects as go
from .competition import figure, empty
from ..services.game_flow import located
from analytics.shot_geometry import ARC, CORNER_X, HOOP_Y, JOIN

COLORS=('#f97316','#38bdf8')

def score_chart(events,total,labels,theme,margin=False):
    f=figure('Score margin · '+escape(labels[0])+' minus '+escape(labels[1]) if margin else 'Score progression',theme)
    if not events:return empty(f)
    x=[0]+[r['elapsed_seconds']/60 for r in events]+[total/60]
    a=[0]+[r['score_a_after'] for r in events];b=[0]+[r['score_b_after'] for r in events]
    a.append(a[-1]);b.append(b[-1]);idx=[None]+[r['event_index'] for r in events]+[None]
    for name,y,color in ([('Score margin',[u-v for u,v in zip(a,b)],COLORS[0])] if margin else [(labels[0],a,COLORS[0]),(labels[1],b,COLORS[1])]):
        f.add_trace(go.Scatter(x=x,y=y,name=escape(name),mode='lines',line=dict(shape='hv',color=color,width=2),customdata=idx,hovertemplate='Elapsed: %{x:.2f} min<br>Score / margin: %{y}<br>Event: %{customdata}<extra>%{fullData.name}</extra>'))
    if margin:f.add_hline(y=0,line_dash='dot',line_color='#94a3b8')
    for t in range(600,2401,600):
        if t<total:f.add_vline(x=t/60,line_dash='dot',line_color='#94a3b8')
    for t in range(2700,total,300):f.add_vline(x=t/60,line_dash='dot',line_color='#94a3b8')
    f.update_xaxes(title='Elapsed game minutes',range=[0,total/60]);f.update_yaxes(title='Points' if not margin else 'Point difference')
    return f

def shot_chart(rows,eligible,theme,names=None,team_order=None):
    f=figure('Field-goal locations · empirical half-court (estimated metres)',theme)
    line='#94a3b8' if theme!='light' else '#64748b'
    def rect(x0,y0,x1,y1):f.add_shape(type='rect',x0=x0,y0=y0,x1=x1,y1=y1,line=dict(color=line,width=1))
    def segment(x0,y0,x1,y1):f.add_shape(type='line',x0=x0,y0=y0,x1=x1,y1=y1,line=dict(color=line,width=1))
    rect(-7.5,0,7.5,14);rect(-2.45,0,2.45,5.8)
    f.add_shape(type='circle',x0=-.225,y0=HOOP_Y-.225,x1=.225,y1=HOOP_Y+.225,line=dict(color=line,width=1))
    segment(-.9,1.2,.9,1.2)
    theta=math.acos(CORNER_X/ARC)
    x=[ARC*math.cos(theta+i*(math.pi-2*theta)/100) for i in range(101)]
    y=[HOOP_Y+ARC*math.sin(theta+i*(math.pi-2*theta)/100) for i in range(101)]
    f.add_shape(type='path',path='M '+ ' L '.join(f'{u},{v}' for u,v in zip(x,y)),line=dict(color=line,width=1))
    for s in (-1,1):segment(s*CORNER_X,0,s*CORNER_X,HOOP_Y+JOIN)
    f.add_shape(type='circle',x0=-1.8,y0=4,x1=1.8,y1=7.6,line=dict(color=line,width=1))
    shown=[r for r in rows if located(r,eligible)]
    teams=team_order if team_order is not None else sorted({r['organisation_id'] for r in rows})
    for j,org in enumerate(teams):
        for made in (1,0):
            rs=[r for r in shown if r['organisation_id']==org and r['made']==made]
            if not rs:continue
            label=(names or {}).get(str(org),rs[0].get('team_code') or f'Team {org}')
            f.add_trace(go.Scatter(x=[r['court_x_m_est'] for r in rs],y=[r['court_y_m_est'] for r in rs],mode='markers',name=escape(str(label))+(' · made' if made else ' · missed'),marker=dict(color=COLORS[j%2],symbol='circle' if made else 'x',size=9,opacity=.75),customdata=[[r['event_index'],r['period_number'],r['shot_value'],r['player_id'] if r.get('player_identity_verified') else None,r['geometry_status']] for r in rs],hovertemplate='Event %{customdata[0]} · Period %{customdata[1]}<br>%{customdata[2]}PT · Player ID %{customdata[3]}<br>%{customdata[4]}<extra>%{fullData.name}</extra>'))
    if not shown:empty(f)
    f.update_layout(height=630);f.update_xaxes(range=[-8,8],showgrid=False,zeroline=False,visible=False);f.update_yaxes(range=[14.5,-.5],scaleanchor='x',scaleratio=1,showgrid=False,zeroline=False,visible=False)
    return f
