"""Shared presentation primitives; preserve missing and zero values."""
from dash import html
from ..design import format_count
from ..glossary import find, tooltip


def metric_card(label, value, *, detail=None):
    return html.Div([html.Div(label, className='metric-label'),
                     html.Strong(format_count(value), className='metric-value'),
                     html.Div(detail, className='metric-detail') if detail else None], className='metric')


def status_badge(label, tone):
    if tone not in ('success', 'warning', 'danger', 'neutral'):
        tone = 'neutral'
    return html.Span([html.Span(className='status-dot', **{'aria-hidden': 'true'}), label],
                     className='status-badge tone-' + tone)


def notice(title, description):
    return html.Div([html.Strong(title), html.P(description)], className='notice')


def term(label, *, text=None):
    """Label with its glossary definition as a keyboard-focusable tooltip; plain text if the term is unknown."""
    entry = find(label)
    shown = text if text is not None else label
    if entry is None:
        return shown
    return html.Abbr(shown, title=tooltip(entry), className='term', tabIndex=0)


def page_header(title, description=None, *, eyebrow=None, actions=None):
    """Consistent page title block: eyebrow, h1, one-line purpose and optional actions."""
    return html.Header([
        html.Div([html.Div(eyebrow, className='eyebrow') if eyebrow else None,
                  html.H1(title),
                  html.P(description, className='page-description') if description else None],
                 className='page-heading'),
        html.Div(actions, className='page-actions') if actions else None], className='page-header')


def section_heading(title, description=None, *, actions=None):
    return html.Div([html.Div([html.H2(title), html.P(description, className='muted') if description else None]),
                     html.Div(actions, className='section-actions') if actions else None], className='section-heading')


def meta_line(*parts):
    """Quiet single-line provenance (snapshot, freshness): visible but not competing with the analysis."""
    return html.P(' · '.join(str(p) for p in parts if p), className='meta', role='status')


def chip(label, value=None, *, tone=None):
    classes = 'chip' + (f' tone-{tone}' if tone else '')
    return html.Span([html.Span(label, className='chip-label') if value is not None else None,
                      html.Span(value if value is not None else label, className='chip-value')], className=classes)


def page_nav(entries, *, label='On this page'):
    """In-page jump links for pages that stack several analytical panels."""
    return html.Nav([html.A(text, href='#' + anchor, className='jump-link') for anchor, text in entries],
                    className='jump-nav', **{'aria-label': label})


def anchored(anchor, content):
    return html.Div(content, id=anchor, className='page-anchor')
