"""Plot already published values; missing values never become zero."""
from html import escape
import math
import plotly.graph_objects as go
from .palette import palette
from ..services.competition_visuals import FACTORS, METHODS
from ..services.grid_queries import TEAM_RATING_SOURCES


def numeric(v):
    return type(v) in (int,float) and math.isfinite(v)


def name(r):
    return escape(str(r.get('team_name') or 'Unknown team')) + ' · ' + escape(str(r.get('organisation_id','—')))


def figure(title,theme):
    dark = theme != 'light'
    colors = palette(theme)
    fg,bg,grid = colors.text,colors.surface,colors.grid
    f = go.Figure()
    f.update_layout(template='none',title=dict(text=title,x=.01,font=dict(size=15)),paper_bgcolor=bg,plot_bgcolor=bg,font=dict(color=fg,size=12),margin=dict(l=12,r=20,t=55,b=50),height=440,legend=dict(orientation='h'),xaxis=dict(gridcolor=grid,automargin=True),yaxis=dict(gridcolor=grid,automargin=True))
    return f


def empty(f):
    f.add_annotation(text='No eligible numeric values',xref='paper',yref='paper',x=.5,y=.5,showarrow=False)
    return f


def rating_scatter(rows,method,theme):
    source,_,label=TEAM_RATING_SOURCES[method]
    f=figure('Offensive vs defensive rating · '+label,theme)
    clean=[r for r in rows if numeric(r.get(source+'_ortg')) and numeric(r.get(source+'_drtg'))]
    f.update_xaxes(title='DRtg · lower is better',autorange='reversed'); f.update_yaxes(title='ORtg · higher is better')
    if not clean: return empty(f)
    def sample(r):
        return [r.get(source+'_'+k) if r.get(source+'_'+k) is not None else '—' for k in ('games','possessions','opp_possessions','coverage_pct')]
    f.add_trace(go.Scatter(x=[r[source+'_drtg'] for r in clean],y=[r[source+'_ortg'] for r in clean],mode='markers',text=[name(r) for r in clean],customdata=[sample(r) for r in clean],marker=dict(size=11,color='#f97316'),hovertemplate='%{text}<br>DRtg: %{x:.1f}<br>ORtg: %{y:.1f}<br>Rating GP: %{customdata[0]}<br>Off / def possessions: %{customdata[1]} / %{customdata[2]}<br>Rating coverage %: %{customdata[3]}<extra></extra>'))
    return f


def factor_bars(rows,factor,theme):
    label,a,b=FACTORS[factor]; f=figure('Four Factors · '+label,theme)
    clean=[r for r in rows if numeric(r.get(a)) or numeric(r.get(b))]
    if not clean: return empty(f)
    clean.sort(key=lambda r:(not numeric(r.get(a)), -(r[a] if numeric(r.get(a)) else 0),r['organisation_id']))
    samples=[[r.get('games_played'),r.get('estimated_games'),r.get('box_coverage_pct')] for r in clean]
    for field,legend,color in ((a,'Team','#f97316'),(b,'Opponent','#38bdf8')):
        f.add_trace(go.Bar(y=[name(r) for r in clean],x=[r[field] if numeric(r.get(field)) else None for r in clean],orientation='h',name=legend,marker_color=color,customdata=samples,hovertemplate='%{y}<br>%{x:.1f}%<br>Box GP: %{customdata[0]}<br>Estimated TOV GP: %{customdata[1]}<br>Box coverage %: %{customdata[2]}<extra></extra>'))
    f.update_layout(barmode='group',height=max(380,140+38*len(clean)));f.update_yaxes(autorange='reversed');f.update_xaxes(title=label,ticksuffix='%')
    return f


def method_bars(datasets,org,theme):
    f=figure('Team ratings by possession method',theme)
    rows=[]
    for key in METHODS:
        source,_,label=TEAM_RATING_SOURCES[key]
        row=next((r for r in datasets[key]['rows'] if r.get('organisation_id')==org),{})
        rows.append((source,label,row))
    if not any(numeric(r.get(s+'_'+k)) for s,_,r in rows for k in ('ortg','drtg','net_rating')): return empty(f)
    for field,label,color in (('ortg','ORtg','#f97316'),('drtg','DRtg','#38bdf8'),('net_rating','NetRtg','#94a3b8')):
        f.add_trace(go.Bar(x=[label0 for _,label0,_ in rows],y=[r[s+'_'+field] if numeric(r.get(s+'_'+field)) else None for s,_,r in rows],name=label,marker_color=color,customdata=[[r.get(s+'_games'),r.get(s+'_possessions'),r.get(s+'_opp_possessions'),r.get(s+'_coverage_pct')] for s,_,r in rows],hovertemplate='%{x}<br>'+label+': %{y:.1f}<br>Rating GP: %{customdata[0]}<br>Off / def possessions: %{customdata[1]} / %{customdata[2]}<br>Coverage %: %{customdata[3]}<extra></extra>'))
    f.update_layout(barmode='group',height=480);f.update_yaxes(title='Points per 100 possessions');return f
