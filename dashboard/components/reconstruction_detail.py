"""Opt-in exact snapshot tables for a single game."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.team_profile import value
from ..services.queries import QueryBusy
from ..services.reconstruction_detail import load, lineup

LOG=logging.getLogger(__name__)


def key(part,comp,game):return dict(type='reconstruction-detail-'+part,competition=comp,game=game)


def panel(row):
    comp,game=row.ids
    def k(p):return key(p,comp,game)
    if dag is None:return notice('Reconstruction detail unavailable','Install requirements-dashboard.txt.')
    return html.Details([html.Summary('Reconstruction details · exact stints & possession links'),html.P('Read-only original competition snapshot. Unknown lineups are not OFF. Times are elapsed game-clock seconds, including overtime. Zero-duration event segments are retained. The selected file hashes are checked; current processed inputs are not revalidated.',className='muted'),html.Button('Load / refresh reconstruction details',id=k('load'),n_clicks=0,type='button',className='button'),dcc.Loading(html.Div(id=k('content')),delay_show=180)],className='page-section grid-glossary lineup-explorer')


def render(result,comp,game,names=None):
    rows=result['rows'];names=names or {}
    out=[html.P(result['message'],className='muted')]
    if not rows:return html.Div(out+[notice('No snapshot rows','No published reconstruction for this game.')])
    m=rows['game_manifest'][0]
    out += [html.P(f"Game status: {m['status']} · Lineups: {m['lineup_status']} · Possessions: {m['possession_status']} · Manifest SHA-256: {result['receipt']}",className='muted')]
    def n(r,k):return num(r.get(k),value(r.get(k)))
    def ls(r,s):
        ids=lineup(r.get('lineup_'+s));return ' · '.join(names.get((s,p),f'ID {p}') for p in ids) if ids else 'UNKNOWN'
    specs=[('stints','Exact five-player stints',['Period','Stint','Start (s)','End (s)','Duration (s)','A lineup','B lineup','PTS A','PTS B','Status A','Status B','First event','Last event'],lambda r:[*[n(r,k) for k in ('period_number','stint_id','start_elapsed','end_elapsed','duration_seconds')],ls(r,'a'),ls(r,'b'),n(r,'points_a'),n(r,'points_b'),r['status_a'],r['status_b'],n(r,'first_event_index'),n(r,'last_event_index')]),('possessions','Possession timing',['Period','Possession','Offense','Start (s)','End (s)','Duration (s)','PTS','Start reason','End reason','Confidence','First event','Last event','Flags'],lambda r:[n(r,'period_number'),n(r,'possession_id'),r['offense_team_side'],*[n(r,k) for k in ('start_elapsed','end_elapsed','duration_seconds','points')],r['start_reason'],r['end_reason'],r['confidence'],n(r,'first_event_index'),n(r,'last_event_index'),r['flags']]),('possession_stints','Possession → stint segments',['Period','Possession','Stint','Offense','Start (s)','End (s)','Duration (s)','A lineup','B lineup','Offense PTS','Linked events','Terminal','Both known','Status A','Status B'],lambda r:[*[n(r,k) for k in ('period_number','possession_id','stint_id')],r['offense_team_side'],*[n(r,k) for k in ('start_elapsed','end_elapsed','duration_seconds')],ls(r,'a'),ls(r,'b'),n(r,'offense_points'),n(r,'linked_events'),str(r['terminal_event_link']),str(r['both_lineups_known']),r['status_a'],r['status_b']])]
    for key_,title,headers,format_row in specs:
        rs=rows[key_];rs=sorted(rs,key=lambda r:(r['period_number'],r.get('possession_id',0),r.get('stint_id',0)))
        out.extend([html.H4(title),interactive_table(headers,[format_row(r) for r in rs],f'snapshot-{comp}-{game}-{key_}') if rs else notice('Not available','No published rows in this table.')])
    return html.Div(out)


def register_snapshot_callbacks(app,queries,entities):
    if dag is None:return
    def k(p):return key(p,MATCH,MATCH)
    @app.callback(Output(k('content'),'children'),Input(k('load'),'n_clicks'),State(k('load'),'id'),prevent_initial_call=True)
    def display(clicks,identity):
        if not clicks:raise PreventUpdate
        comp,game=identity['competition'],identity['game']
        try:
            result=load(queries.data,comp,game);names={}
            # Catalog names are display metadata only; snapshot preserves exact IDs.
            _,row=entities.detail('games',(comp,game))
            if row:
                from ..services.entity_catalog import schedule_organisation_id
                f=dict(row.fields)
                for side in ('a','b'):
                    org=schedule_organisation_id(f.get('team_'+side+'_organisation_id'))
                    if org:
                        _,members,_=entities.team_members(comp,org,'players',complete=True)
                        names.update({(side,m.ids[-1]):f'{m.title} ({m.ids[-1]})' for m in members})
            return render(result,comp,game,names)
        except (ValueError,QueryBusy) as exc:return notice('Snapshot unavailable',str(exc))
        except Exception:
            LOG.exception('Snapshot read failed');return notice('Snapshot unavailable','Inspect local server log and reload.')
