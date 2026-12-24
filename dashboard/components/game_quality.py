"""Independent Game Center cross-check panel."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice, status_badge
from .competition_overview import table
from ..services.game_quality import audit

LOG=logging.getLogger(__name__)


def panel(row):
    comp,game=row.ids
    def key(n):return {'type':'game-quality-'+n,'competition':comp,'game':game}
    return html.Section([html.H2('Game data quality & reconciliation'),html.P('On-demand independent cross-check. Reads current published facts in one session, then the processed PBP separately. It does not certify source freshness or the versions already displayed above.',className='muted'),html.Button('Run / refresh game quality checks',id=key('run'),n_clicks=0,type='button',className='button'),dcc.Loading(html.Div(id=key('content')),delay_show=180)],className='page-section game-quality')


def render(result):
    checks=result['checks']; tones={'MATCH':'success','MISMATCH':'warning','NOT_CHECKED':'neutral'}
    counts=' · '.join(f'{s}: {sum(r["status"]==s for r in checks)}' for s in tones)
    return html.Div([html.P(result['checked_utc']+' · '+counts,className='muted',role='status'),
        *[notice(k+' unavailable',v) for k,v in result['errors'].items()],
        html.P('Agreement does not prove completeness; discrepancies are diagnostic, not automatic corrections. NOT_CHECKED means a required source or comparable identity is absent.',className='muted'),
        table(('Check','Box reference','Observed','Status','Note'),[[r['check'],r['reference'],r['observed'],status_badge(r['status'],tones[r['status']]),r['note']] for r in checks]),
        html.Details([html.Summary('Source receipts & coverage'),table(('Source','Rows read','Availability / provenance','SHA-256'),[[r['source'],r['rows'],r['message'],html.Code(r['receipt'] or '—',className='game-quality-receipt')] for r in result['sources']])])])


def register_game_quality_callbacks(app,service):
    def key(n):return {'type':'game-quality-'+n,'competition':MATCH,'game':MATCH}
    @app.callback(Output(key('content'),'children'),Input(key('run'),'n_clicks'),State(key('run'),'id'),prevent_initial_call=True)
    def run(clicks,identity):
        if not clicks:raise PreventUpdate
        try:return render(audit(service,identity['competition'],identity['game']))
        except Exception:
            LOG.exception('Game quality check failed');return notice('Game quality checks unavailable','Inspect local server log; retry.')
