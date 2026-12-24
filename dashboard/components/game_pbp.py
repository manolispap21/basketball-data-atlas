"""One-game play-by-play explorer using the shared interactive table."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from ..services.game_pbp import load_pbp
from ..services.queries import QueryBusy, QueryInputError
from ..services.team_profile import value
from .interactive_table import interactive_table, num
from .common import notice

LOG=logging.getLogger(__name__)
HEADERS=('Event #','Period','Clock remaining','Side','Team','Player','Other player','Action','Family','Description',
         'Source score A','Source score B','Running score A','Running score B','Made (source)','Made (effective)',
         'Shot type','Points attempted','Sub direction','Order method','Source period index','Action ID','System','Shot correction')


def panel(row):
    comp,game=row.ids
    def key(n):return {'type':'game-pbp-'+n,'competition':comp,'game':game}
    return html.Section([html.H2('Play-by-play explorer'),
        html.P('Read-only processed event feed, not a verified materialized publication. The default sequence is the processed event index, not clock order. Click column filter icons for period, team, player, action and time filters.',className='muted'),
        html.Button('Load / refresh play-by-play',id=key('reload'),n_clicks=0,type='button',className='button'),
        dcc.Loading(html.Div(id=key('content')),delay_show=180)],className='page-section game-pbp')


def render_pbp(result,comp,game,entities):
    if result['status']=='NOT_AVAILABLE':return notice('Play-by-play unavailable','No local processed PBP CSV for this game.')
    if not result['rows']:return notice('Empty play-by-play','Processed file has a header but no recorded events.')
    cache={}
    def lookup(kind,ids):
        key=(kind,ids)
        if key not in cache:cache[key]=entities.detail(kind,ids)[1]
        return cache[key]
    def team(r):
        org=r['organisation_id']; side=r['team_side']
        if org is None or org<=0:return value(side)
        entry=lookup('teams',(comp,org))
        return dcc.Link(entry.title,href=entry.path) if entry else f'{side or "Team"} · ID {org}'
    def player(r,k):
        pid=r[k];org=r['organisation_id']
        if pid is None or pid<=0:return '—' if pid is None else f'ID {pid}'
        # Secondary player identity is not always on the acting team. Do not infer it.
        entry=lookup('players',(comp,org,pid)) if k=='player_id' and org and org>0 else None
        return dcc.Link(entry.title,href=entry.path) if entry else f'ID {pid}'
    data=[]
    for r in result['rows']:
        def n(k):return num(r[k],value(r[k]))
        data.append([n('event_index'),num(r['period_number'],value(r['period']) if r['period'] else value(r['period_number'])),
            num(r['clock_seconds'],value(r['clock'])),value(r['team_side']),team(r),player(r,'player_id'),player(r,'player2_id'),value(r['action_code']),value(r['action_family']),value(r['description']),
            *[n(k) for k in ('score_a','score_b','running_score_a','running_score_b')],*[value(r[k]) for k in ('made','made_effective','shot_type')],n('points_attempted'),value(r['sub_direction']),value(r['event_order_method']),n('source_period_index'),value(r['action_id']),value(r['statistic_system']),value(r['shot_correction_reason'])])
    return html.Div([html.P(f"{len(data):,} events · PROCESSED_SOURCE · Sequence: {result['sequence']} · Source freshness: NOT_CHECKED · SHA-256: {result['sha256']}",className='muted'),
        *[notice('Event quality note',w) for w in result['warnings']],
        html.P('Clock filters use seconds remaining (e.g. 120 = 2:00); period filters use period number (5 = OT1). Sort Event # ascending to restore chronology. Catalog names are exact-ID metadata, not verified event identities. Other player IDs remain unlinked. Scores may disagree with box scores; missing values are not zero.',className='muted'),
        interactive_table(HEADERS,data,f'game-pbp-{comp}-{game}')])


def register_pbp_callbacks(app,queries,entities):
    def key(n):return {'type':'game-pbp-'+n,'competition':MATCH,'game':MATCH}
    @app.callback(Output(key('content'),'children'),Input(key('reload'),'n_clicks'),State(key('reload'),'id'),prevent_initial_call=True)
    def load(clicks,identity):
        if not clicks:raise PreventUpdate
        try:return render_pbp(load_pbp(queries.data,identity['competition'],identity['game'],wait_seconds=queries.wait_seconds),identity['competition'],identity['game'],entities)
        except (ValueError,QueryBusy) as exc:return notice('Play-by-play unavailable',str(exc))
        except Exception:
            LOG.exception('PBP view failed');return notice('Play-by-play unavailable','Inspect the local server log; reload to retry.')
