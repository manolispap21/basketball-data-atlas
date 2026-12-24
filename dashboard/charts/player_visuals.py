"""Shot distributions and published percentile radars; no inferred zeros."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty, numeric
from .palette import palette
from ..services.player_visuals import radar_rows, SCOPES, DIMENSIONS, SHOT_METRICS


def shot_chart(rows,dimension,metric,theme):
    label=SHOT_METRICS[metric]
    f=figure('Player shot profile · '+DIMENSIONS[dimension]+' · '+label,theme)
    if not any(numeric(r.get(metric)) for r in rows):return empty(f)
    rows=sorted(rows,key=lambda r:(str(r['statistic_system']),str(r['bucket']),str(r['state'])))
    f.add_trace(go.Bar(x=[r[metric] if numeric(r.get(metric)) else None for r in rows],y=[escape(str(r['statistic_system']))+' · '+escape(str(r['bucket']))+(' · '+escape(str(r['state'])) if r.get('state') else '') for r in rows],orientation='h',marker_color='#f97316',customdata=[[r.get(k) for k in ('represented_games','fgm','fga','spatial_coverage_pct')] for r in rows],hovertemplate='%{y}<br>'+label+': %{x:.2f}<br>Represented GP: %{customdata[0]}<br>FGM / FGA: %{customdata[1]} / %{customdata[2]}<br>Spatial coverage %: %{customdata[3]}<extra></extra>'))
    f.update_layout(height=max(350, min(1600,140+30*len(rows))));f.update_yaxes(autorange='reversed',type='category');f.update_xaxes(title=label)
    return f


def radar_chart(rows,scope,kind,theme):
    axes=radar_rows(rows,scope,kind)
    f=figure(kind.title()+' percentile profile · '+SCOPES[scope],theme)
    dark=theme!='light';labels=[a['label'] for a in axes]; values=[a['percentile'] for a in axes]
    f.update_layout(polar=dict(bgcolor=palette(theme).surface,radialaxis=dict(range=[0,100],tickvals=[0,25,50,75,100]),angularaxis=dict(categoryorder='array',categoryarray=labels)),showlegend=False,height=460)
    valid=[a for a in axes if a['percentile'] is not None]
    if not valid:return empty(f)
    # Full polygons only; incomplete profiles use markers with no lines or fill.
    full=len(valid)==len(axes); plot=axes+[axes[0]] if full else valid
    f.add_trace(go.Scatterpolar(r=[a['percentile'] for a in plot],theta=[a['label'] for a in plot],mode='lines+markers' if full else 'markers',fill='toself' if full else None,line=dict(color='#f97316'),marker=dict(color='#f97316',size=8),customdata=[[a['value'],a['peer_count'],escape(str(a['peer_group'])),escape(str(a['direction']))] for a in plot],hovertemplate='%{theta}<br>Percentile: %{r:.1f}<br>Raw value: %{customdata[0]}<br>Peers: %{customdata[1]}<br>Group: %{customdata[2]}<br>Direction: %{customdata[3]}<extra></extra>'))
    return f
