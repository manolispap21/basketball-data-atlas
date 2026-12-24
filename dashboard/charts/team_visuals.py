"""Plot verified team profiles without pooling source systems or tactical samples."""
from html import escape
import plotly.graph_objects as go
from .competition import figure, empty, numeric
from ..services.team_visuals import POSITION_METRICS, SHOT_METRICS, TACTICS
from ..services.team_opponents import tactical_display, DIMENSIONS


def safe(v):
    return escape(str(v)) if v is not None and v != '' else '—'


def val(r, k):
    v = r.get(k)
    return v if numeric(v) else None


def finish(f, label, n):
    f.update_layout(barmode='group', height=max(350, 140+36*n))
    f.update_yaxes(autorange='reversed', type='category')
    f.update_xaxes(title=label)
    return f


def position_chart(rows, metric, theme):
    label = POSITION_METRICS[metric]; f = figure('Opponent production by declared position · '+label, theme)
    if not any(val(r, metric) is not None for r in rows): return empty(f)
    # Keep UNKNOWN and missing metric categories visible; never combine levels.
    rows = sorted(rows, key=lambda r: (r.get('position_bucket') == 'UNKNOWN', str(r.get('position_bucket'))))
    f.add_trace(go.Bar(y=[safe(r.get('position_bucket')) for r in rows], x=[val(r, metric) for r in rows], orientation='h', marker_color='#f97316', name=label,
        customdata=[[r.get(k) for k in ('games','opponent_box_games','seconds_played','fg3_attempted','fg2_attempted','ft_attempted')] for r in rows],
        hovertemplate='%{y}<br>'+label+': %{x:.1f}<br>Represented / covered GP: %{customdata[0]} / %{customdata[1]}<br>Player seconds: %{customdata[2]}<br>3PA / 2PA / FTA: %{customdata[3]} / %{customdata[4]} / %{customdata[5]}<extra></extra>'))
    return finish(f,label,len(rows))


def tactical_chart(rows, tactic, sample, theme):
    if sample not in ('event','supported_full_event_checked'): raise ValueError('Unknown tactical sample')
    event = sample == 'event'
    fields = (('plus_minus','Plus/minus','#f97316'),) if event else (('ortg','ORtg','#f97316'),('drtg','DRtg','#38bdf8'),('net_rating','NetRtg','#94a3b8'))
    f = figure(TACTICS[tactic]+(' · Event-based stints' if event else ' · Supported possessions'), theme)
    order = {'YES':0,'NO':1,'MIXED':2,'UNKNOWN':3}
    clean = [tactical_display(r) for r in rows if r.get('tactic')==tactic and r.get('sample')==sample]
    clean.sort(key=lambda r:(order.get(r.get('state'),4),str(r.get('state'))))
    if not any(val(r,k) is not None for r in clean for k,_,_ in fields): return empty(f)
    sample_fields = ('games','minutes','points_for','points_against') if event else ('games','sample_minutes','off_possessions','def_possessions')
    hover = ('<br>GP: %{customdata[0]}<br>Stint MIN: %{customdata[1]:.1f}<br>PTS for / against: %{customdata[2]} / %{customdata[3]}' if event else '<br>GP: %{customdata[0]}<br>Possession sample MIN: %{customdata[1]:.1f}<br>Off / def poss.: %{customdata[2]} / %{customdata[3]}')
    for k,label,color in fields:
        f.add_trace(go.Bar(y=[safe(r.get('state')) for r in clean],x=[val(r,k) for r in clean],orientation='h',name=label,marker_color=color,customdata=[[r.get(k) for k in sample_fields] for r in clean],hovertemplate='%{y}<br>'+label+': %{x:.1f}'+hover+'<extra></extra>'))
    return finish(f,'Points' if event else 'Points per 100 possessions',len(clean))


def shot_chart(off, defense, dimension, metric, theme):
    label=SHOT_METRICS[metric]; f=figure('Team vs opponent shots · '+DIMENSIONS[dimension]+' · '+label,theme)
    # attempt_share is already within direction/system/group. Do not pool ratios.
    def key(r): return tuple(r.get(k) for k in ('statistic_system','bucket','group','state'))
    def category(k): return ' · '.join(safe(x) for x in k[:2])+(' · '+ ' · '.join(safe(x) for x in k[2:]) if any(x not in ('',None) for x in k[2:]) else '')
    maps=[{key(r):r for r in rows} for rows in (off,defense)]
    keys=sorted(set(maps[0])|set(maps[1]),key=lambda k:tuple(str(x) for x in k))
    if not any(val(r,metric) is not None for m in maps for r in m.values()): return empty(f)
    for m,name,color in zip(maps,('Team','Opponent'),('#f97316','#38bdf8')):
        f.add_trace(go.Bar(y=[category(k) for k in keys],x=[val(m.get(k,{}),metric) for k in keys],orientation='h',name=name,marker_color=color,
            customdata=[[m.get(k,{}).get(field) for field in ('represented_games','fga','fgm','spatial_coverage_pct')] for k in keys],
            hovertemplate='%{y}<br>'+label+': %{x:.2f}<br>Represented GP: %{customdata[0]}<br>FGA / FGM: %{customdata[1]} / %{customdata[2]}<br>Spatial coverage %: %{customdata[3]}<extra></extra>'))
    return finish(f,label,len(keys))
