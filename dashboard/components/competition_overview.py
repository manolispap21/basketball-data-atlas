"""Competition overview with explicit metadata vs verified publication sources."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from ..services.competition_overview import VIEWS, overview_page, display
from ..services.queries import QueryBusy, QueryInputError
from .common import metric_card, notice
from .interactive_table import interactive_table, num
from ..services.interactive_tables import CompleteRead

LOG = logging.getLogger(__name__)
LABELS = {'teams':'Team records (box)', 'results':'Game results (box)',
          'schedule':'Schedule (catalog)', 'directory':'Team directory (catalog)'}


def panel(row):
    comp = row.ids[0]
    fields = dict(row.fields)
    def key(name): return {'type':'competition-overview-'+name,'competition':comp}
    def count(k):
        v = fields.get(k,'')
        return int(v) if v.isascii() and v.isdecimal() else None
    return html.Section([
        html.H2('Competition overview'),
        html.Div([metric_card('Scheduled games',count('scheduled_games')),
                  metric_card('Completed games (schedule)',count('completed_games'))], className='competition-metrics'),
        html.P('Counts are from the catalog schedule (VALID/CLOS); completed does not imply a verified box score.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id=key('view'),value='teams',clearable=False,
            options=[{'label':LABELS[v],'value':v} for v in VIEWS],className='catalog-select')]),
            html.Button('Reload view',id=key('reload'),n_clicks=0,type='button',className='button')],className='competition-controls'),
        dcc.Loading(html.Div(id=key('content')),delay_show=180)],
        className='page-section competition-overview')


def table(headers, rows):
    return html.Div(html.Table([html.Thead(html.Tr([html.Th(h,scope='col') for h in headers])),
        html.Tbody([html.Tr([html.Td(c) for c in r]) for r in rows])],className='competition-table'),className='competition-table-scroll')


def positive_id(value):
    if type(value) is int and value > 0:
        return value
    if type(value) is float and value.is_integer() and value > 0:
        return int(value)
    return None


def team_link(comp, org, name):
    # IDs come from JSON-serialized verified rows. Never link an unknown ID.
    org = positive_id(org)
    return dcc.Link(name,href=f'/teams/{comp}/{org}') if org is not None else name


def game_link(comp, value):
    game = positive_id(value)
    return dcc.Link(str(game),href=f'/games/{comp}/{game}') if game is not None else display(value)


def render_box(comp,view,page,message):
    note = ('Records over eligible published box-score games only, sorted by win percentage then total point differential. '
            'Not official standings or FIBA tie-break order. Box coverage is relative to scheduled completed games.' if view=='teams' else
            'One row per eligible game (schedule side A vs B), newest first. Missing games are not assigned a score; use Schedule for the catalog list.')
    body = [html.P(note,className='muted'),html.P(message,className='muted',role='status')]
    if not page.rows:
        return html.Div(body+[notice('No published rows','Inspect the coverage status above; this does not imply zero games.')])
    if view == 'teams':
        headers=('Team','GP','W','L','W%','PF','PA','+/-','Box coverage')
        rows = [[team_link(comp,r.get('organisation_id'),r.get('team_name') or r.get('team_code') or 'Unknown team'),
                *[num(r.get(k),display(r.get(k),percent=k in ('win_pct','box_coverage_pct'))) for k in ('games_played','wins','losses','win_pct','points','opp_points','point_diff','box_coverage_pct')]] for r in page.rows]
    else:
        headers=('Date / time','Round','Side A','Score','Side B','Game')
        rows = [[display(r.get('game_date_time')),display(r.get('round_name')),
                 team_link(comp,r.get('organisation_id'),r.get('team_name') or r.get('team_code') or 'Unknown team'),
                 num(r.get('points'),f"{display(r.get('points'))} – {display(r.get('opp_points'))}"),
                 team_link(comp,r.get('opp_organisation_id'),r.get('opp_team_name') or r.get('opp_team_code') or 'Unknown team'),
                 game_link(comp,r.get('game_id'))] for r in page.rows]
    return html.Div(body+[interactive_table(headers,rows,'competition-overview-'+view)])


def render_members(status,view,entries):
    message = f'Catalog snapshot: {status.created_utc or "—"} · Source freshness: {status.freshness or "—"} · Live publication verification: NOT_PERFORMED.'
    if status.created_utc is None:
        return notice('Catalog unavailable',status.message)
    if view == 'directory':
        headers = ('Team','Code','Organisation ID')
        rows = [[dcc.Link(r.title,href=r.path),display(dict(r.fields).get('team_code')),str(r.ids[-1])] for r in entries]
    else:
        headers = ('Date','Game','Schedule status','Box status','PbP status')
        rows = [[display(f.get('date')),dcc.Link(r.title,href=r.path),display(f.get('status_code')),
                 display(f.get('game_statistics_status_code')),display(f.get('game_play_by_play_status_code'))]
                for r in entries for f in (dict(r.fields),)]
    return html.Div([html.P(message,className='muted',role='status'),
        html.P('Catalog metadata may include future games, unprocessed games and incomplete team directories. Source status codes do not certify local publications.',className='muted'),
        interactive_table(headers,rows,'competition-overview-'+view) if rows else notice('No indexed entries','No matching entries in the catalog snapshot.')])


def register_competition_callbacks(app,queries,entities):
    def key(name): return {'type':'competition-overview-'+name,'competition':MATCH}
    @app.callback(Output(key('content'),'children'),Input(key('view'),'value'),Input(key('reload'),'n_clicks'),State(key('view'),'id'))
    def load(view,_reload,identity):
        comp=identity['competition']
        try:
            if view in ('schedule','directory'):
                status,rows,_=entities.competition_members(comp,'games' if view=='schedule' else 'teams',complete=True)
                return render_members(status,view,rows)
            page,token,message=overview_page(CompleteRead(queries),comp,view)
            return render_box(comp,view,page,message)
        except (QueryInputError,QueryBusy) as exc: return notice('View unavailable',str(exc))
        except Exception:
            LOG.exception('Competition overview failed');return notice('View unavailable','Inspect the local server log; reload to retry.')
