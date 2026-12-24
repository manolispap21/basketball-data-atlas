"""Compare published competition-relative percentiles, without imputing gaps."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty
from ..services.scouting_discovery import METRICS


def comparison(details, target, candidate, theme='dark'):
    f=figure('Similarity · competition-relative percentiles',theme)
    if not details:return empty(f)
    labels=[METRICS[r['metric']].label if r['metric'] in METRICS else r['metric'] for r in details]
    for field,name,color in [('target_percentile',target,'#f97316'),('candidate_percentile',candidate,'#38bdf8')]:
        f.add_trace(go.Bar(name=escape(str(name)),x=[r.get(field) for r in details],y=labels,orientation='h',marker_color=color,hovertemplate='%{y}<br>Percentile: %{x:.1f}<extra></extra>'))
    f.update_layout(barmode='group',height=400)
    f.update_xaxes(range=[0,100],title='Percentile (0–100)');f.update_yaxes(autorange='reversed')
    return f
