"""Ranking chart of bounded, already materialized rows; no metric recomputation."""
from html import escape
import math
import plotly.graph_objects as go
from .palette import palette
from ..metric_display import metric_display
from ..services.grid_outputs import numeric_fields, CHART_LIMIT
from ..services.grid_queries import SPECS, TEAM_RATING_SOURCES
from ..player_display import PLAYER_VIEWS


def _label(dataset, row):
    if dataset == 'players' or dataset in PLAYER_VIEWS:
        name = ' '.join(str(row.get(k) or '') for k in ('first_name', 'last_name')).strip()
        return f'{name or row.get("player_id", "Unknown player")} · {row.get("team_name") or "Unknown team"}'
    if dataset == 'lineups':
        return f'{row.get("team_name") or "Unknown team"} · {row.get("lineup_names") or row.get("players") or "Unknown IDs"}'
    return str(row.get('team_name') or row.get('organisation_id') or 'Unknown team')


def ranking_figure(dataset, metric, rows, theme='dark', competition=None):
    meta = metric_display(dataset, metric)
    if metric not in numeric_fields(dataset):
        raise ValueError('Numeric metric required')
    colors = palette(theme)
    fg, muted, grid = colors.text, colors.muted, colors.grid
    positive, negative = colors.positive, colors.negative
    clean = [r for r in rows[:CHART_LIMIT] if type(r.get(metric)) in (int,float) and math.isfinite(r[metric])]
    values = [r[metric] for r in clean]
    labels = [escape(_label(dataset,r)) for r in clean]
    ticks = labels
    if dataset == 'lineups':
        ticks = []
        for r,label in zip(clean,labels):
            names = r.get('lineup_names')
            if names:
                parts = names.split(' · ')
                ticks.append(escape(str(r.get('team_name') or 'Unknown team')) + '<br>' + '<br>'.join(escape(' · '.join(parts[i:i+2])) for i in range(0,len(parts),2)))
            else:
                ticks.append(label)
    ids = list(range(len(clean)))
    sample = ('games' if dataset == 'lineups' else 'games_played')
    hover = [f'{label}<br>GP: {escape(str(r.get(sample) if r.get(sample) is not None else "—"))}' for label,r in zip(labels,clean)]
    if dataset == 'lineups':
        hover = [h + '<br>Full off/def poss.: ' + escape(str(r.get('full_off_possessions'))) + ' / ' + escape(str(r.get('full_def_possessions'))) + '<br>Partial games: ' + escape(str(r.get('partial_lineup_games'))) for h,r in zip(hover,clean)]
    if dataset in TEAM_RATING_SOURCES:
        source = TEAM_RATING_SOURCES[dataset][0]
        def show(r, field):
            value = r.get(source+'_'+field)
            return '—' if value is None else escape(str(value))
        hover = [h + '<br>Rating GP: ' + show(r,'games') + '<br>Pace GP: ' + show(r,'pace_games') + '<br>Off/def poss.: ' + show(r,'possessions') + ' / ' + show(r,'opp_possessions') + '<br>Rating coverage %: ' + show(r,'coverage_pct') for h,r in zip(hover,clean)]
    elif dataset == 'team_factors':
        hover = [h + '<br>Estimated TOV sample GP: ' + escape(str(r.get('estimated_games') if r.get('estimated_games') is not None else '—')) for h,r in zip(hover,clean)]
    if dataset in PLAYER_VIEWS and metric in {r.field for r in PLAYER_VIEWS[dataset][2]}:
        def show_sample(row, field):
            value = row.get(field)
            return '—' if value is None else escape(str(value))
        hover = [h + '<br>Metric sample GP: ' + show_sample(r,metric+'_games') + '<br>Pooled exposure: ' + show_sample(r,metric+'_denominator') for h,r in zip(hover,clean)]
    fmt = '.0f' if meta.formatter in ('bdaInteger','bdaSignedInteger') else '.3f' if meta.formatter == 'bdaThreeDecimals' else '.1f'
    suffix = '%' if meta.formatter == 'bdaPercent' else ''
    fig = go.Figure(go.Bar(x=values,y=ids,orientation='h',marker_color=[negative if v<0 else positive for v in values],customdata=hover,
                           hovertemplate='%{customdata}<br>'+escape(meta.name)+': %{x:'+fmt+'}'+suffix+'<extra></extra>'))
    bg = colors.surface
    title = f'{SPECS[dataset].label} · {meta.name}' + (f' · Competition {competition}' if type(competition) is int else '')
    fig.update_layout(template='none',title=dict(text=title,x=.01,font=dict(size=14)),paper_bgcolor=bg,plot_bgcolor=bg,font=dict(color=fg,family='system-ui, sans-serif',size=12),
                      margin=dict(l=12,r=22,t=55,b=55),height=max(290, 130+(74 if dataset=='lineups' else 34)*len(clean)),showlegend=False,
                      xaxis=dict(title=meta.name, ticksuffix=suffix,gridcolor=grid,zerolinecolor=muted,rangemode='tozero'),
                      yaxis=dict(tickmode='array',tickvals=ids,ticktext=ticks,autorange='reversed',automargin=True,showgrid=False))
    if not clean:
        fig.add_annotation(text='No matching numeric values',xref='paper',yref='paper',x=.5,y=.5,showarrow=False,font=dict(color=muted))
    return fig
