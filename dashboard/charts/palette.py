"""Chart colours: one source of truth shared by every Plotly figure.

Plotly figures embed their colours on the server, so these values mirror the
CSS custom properties in ``assets/00-foundation.css``. A test compares the two,
which keeps tables, controls and charts visually consistent in both themes.
This module has no third-party imports.
"""
from collections import namedtuple

Palette = namedtuple('Palette', 'surface text muted grid positive negative')

DARK = Palette(surface='#10151d', text='#edf1f6', muted='#9aa7b9', grid='#263040',
               positive='#ff8a3d', negative='#ff8f9f')
LIGHT = Palette(surface='#ffffff', text='#151a22', muted='#566174', grid='#e3dfd6',
                positive='#c2410c', negative='#b42335')
# Categorical series colours, chosen to stay distinguishable on both surfaces.
SERIES = ('#f97316', '#38bdf8', '#a78bfa', '#94a3b8')


def palette(theme):
    """Unknown or missing themes fall back to dark, like the app shell."""
    return LIGHT if theme == 'light' else DARK
