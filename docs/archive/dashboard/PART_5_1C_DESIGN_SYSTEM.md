# Part 5.1C — Design system and application shell

Builds on 5.1A and 5.1B. No changes to the analytics engine, registry, materialization, catalog-status service, CLI or dependencies.

## Design decisions

- English labels; dark default, light alternative. The browser stores only the theme preference via Dash component persistence. The theme callback runs in the browser, does not query data, and defaults safely to dark for an unexpected value. CSS variables on `.app` govern the theme; future table/chart components must explicitly consume the same palette.
- Desktop sidebar; at widths up to 900px navigation becomes a horizontally scrollable row. All ten routes remain reachable. Current section indicated visually and with `aria-current`. Breadcrumbs, skip link, focus styles, semantic landmarks, reduced-motion support. Icons are simple locally authored SVG shapes and decorative (no external fonts/CDNs).
- Shared cards, notices, catalog status badges, button styles, and headings. A green catalog badge means a published metadata snapshot is available, not that live publications are verified. Preserve exact catalog messages, counts, and verification/freshness caveats. Missing counts use an em dash; zero is a number.
- Home shortcuts navigate to the existing pages; no fake search field or fabricated analytics. Page content remains explicitly under development until its assigned milestone. No new dataset reads outside the existing Home/Data Center metadata callbacks. Refresh still means reload catalog metadata, not data collection/materialization.
- No new Python or browser dependencies; uses the already installed Dash 3.4.0 and modern browser CSS. Not a complete accessibility certification or performance benchmark.

## Run and verify

```powershell
python -m unittest discover -s tests -p test_dashboard_design.py -v
python -m unittest discover -s tests -p test_dashboard_foundation.py -v
python -m dashboard
```

Open http://127.0.0.1:8050/. Check all navigation links, back/forward, direct URL `/players/`, unknown route `/does-not-exist`, Home and Data Center metadata, refresh, theme persistence after reload and across navigation, and keyboard focus. Test narrow viewport (e.g. 390px), horizontal navigation and no page-wide horizontal overflow. Test both themes. Then stop the server with Ctrl+C and run `python -m dashboard --data-dir ".\data\__dashboard_empty_test__"` (nonexistent alternate directory); verify warning and em dashes, not zeros. Stop the server again.

Before milestone commit, run `python -m unittest discover -s tests` and `git status --short`. Expected additional design tests: 9 (5 dependency-independent, 4 requiring Dash). Total expected tests 577 including four preexisting Windows skips, provided earlier counts match. Review files explicitly before staging. Do not stage reports or real data.

The full application/browser verification requires a working Dash environment. Static CSS checks and Python model tests do not establish that the real browser callbacks work.
