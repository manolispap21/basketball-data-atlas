"""Lazy ON/OFF and on-court explorer using shared interactive tables."""
import logging
from dash import MATCH, Input, Output, State, dcc, html
from dash.exceptions import PreventUpdate
from .common import notice
from .interactive_table import interactive_table, dag
from ..services.interactive_tables import num
from ..services.player_impact import (VIEWS, RATE_GROUPS, EXPOSURE, load_impact,
                                      eligible_rating_rows, opponent_position_display)
from ..services.lineup_explorer import METHODS, METHOD_NOTES
from ..services.team_opponents import tactical_display
from ..services.team_profile import value
from ..services.queries import QueryBusy, QueryInputError
from ..charts.player_impact import rating_chart, player_label

LOG=logging.getLogger(__name__)


def key(part,comp,org,player,game):
    return dict(type='player-impact-'+part,competition=comp,organisation=org,player=player,game=game)


def panel(row):
    comp=row.ids[0];game=row.ids[1] if row.kind=='games' else 0
    org=0 if game else row.ids[1];player=row.ids[2] if row.kind=='players' else 0
    def k(part):return key(part,comp,org,player,game)
    views=VIEWS if player else {v:VIEWS[v] for v in ('onoff',*RATE_GROUPS)}
    levels={'game':'Game','period':'Single period'} if game else ({'competition':'Competition totals','game':'Game log'} if player else {'competition':'Competition totals'})
    if dag is None:return notice('Player impact unavailable','Install requirements-dashboard.txt.')
    return html.Details([html.Summary('On/Off & on-court player analytics'),
        html.P('ON and OFF refer to the team while a player is present or absent in a known lineup, not an individual causal effect. Mixed/unknown possessions are not OFF. The observed individual rates use matched event or supported-full possession samples, not time-prorated box totals.',className='muted'),
        html.Div([html.Label(['View',dcc.Dropdown(id=k('view'),value='onoff',options=[dict(label=l,value=v) for v,l in views.items()],clearable=False,className='catalog-select')]),
                  html.Label(['Scope',dcc.Dropdown(id=k('level'),value=next(iter(levels)),options=[dict(label=l,value=v) for v,l in levels.items()],clearable=False,className='catalog-select')]),
                  html.Label(['Possession method (ratings only)',dcc.Dropdown(id=k('method'),value='supported_full',options=[dict(label=l,value=v) for v,l in METHODS.items()],clearable=False,className='catalog-select')]),
                  html.Label(['Period (single period scope only)',dcc.Input(id=k('period'),type='number',min=1,max=100,step=1,value=4,className='grid-input',disabled=True)]),
                  html.Label(['Min ON and OFF minutes (ratings)',dcc.Input(id=k('minutes'),type='number',min=0,max=100000,step=.5,value=0,className='grid-input')]),
                  html.Label(['Min possessions per state & side (ratings)',dcc.Input(id=k('possessions'),type='number',min=0,max=1000000,step=1,value=0,className='grid-input')]),
                  html.Button('Load / refresh player impact',id=k('load'),n_clicks=0,type='button',className='button')],className='catalog-controls lineup-controls'),
        dcc.Loading(html.Div(id=k('content')),delay_show=180),dcc.Store(id=k('chart-data')),html.Div(id=k('chart'))],className='page-section grid-glossary lineup-explorer')


def cell(r,k,d=1,signed=False,percent=False):
    v=r.get(k);return num(v,value(v,decimals=d,signed=signed,percent=percent))


def identity_cells(r,comp,level):
    out=[dcc.Link(player_label(r),href=f"/players/{comp}/{r['organisation_id']}/{r['player_id']}")]
    if level!='competition':out += [dcc.Link(str(r['game_id']),href=f"/games/{comp}/{r['game_id']}"),'W' if r.get('win')==1 else 'L' if r.get('win')==0 else '—']
    if level=='period':out += [cell(r,'period_number',0)]
    return out


def render(comp,org,player,game,view,level,method,rows):
    ident=['Player']+(['Game','W/L'] if level!='competition' else [])+(['Period'] if level=='period' else [])
    table_id=f'player-impact-{comp}-{org}-{player}-{game}-{view}-{level}-{method}'
    if view=='onoff':
        p=method+'_'; fields=[]
        if level=='competition':fields.extend([('GP','games',0),('Both rating GP',p+'both_rating_games',0),('ON GP','on_games',0),('OFF GP','off_games',0),('Both time GP','both_time_games',0),('Poss. eligible GP','possession_eligible_games',0),('Team completed GP','team_scheduled_completed_games',0)])
        for state in ('on','off'):
            label=state.upper();fields.extend([(label+' MIN',state+'_minutes',1),(label+' +/-',state+'_plus_minus',0),(label+' +/- /40',state+'_plus_minus_per40',1)])
            fields.extend((label+' '+h,state+'_'+p+k,d) for h,k,d in [('Off poss.','off_possessions',0),('Def poss.','def_possessions',0),('Sample PTS','off_points',0),('Sample opp PTS','def_points',0),('ORtg','ortg',1),('DRtg','drtg',1),('NetRtg','net_rating',1)])
        fields.extend([('ON−OFF NetRtg',p+'net_rating_diff',1),('ON−OFF ORtg',p+'ortg_diff',1),('ON−OFF DRtg',p+'drtg_diff',1),('ON−OFF +/- /40','plus_minus_per40_diff',1),('Known time %','known_time_pct',1),('Unknown seconds','unknown_seconds',0),('Off classified %',p+'off_classified_pct',1),('Def classified %',p+'def_classified_pct',1)])
        fields.extend((s.upper()+' '+d+' poss.',s+'_'+p+d+'_possessions',0) for s in ('mixed','unknown') for d in ('off','def'))
        if level!='competition':fields.extend([('Poss. eligible','possession_eligible',None),('Lineup status','lineup_status',None),('Participation conflict','participation_conflict',None)])
        data=[identity_cells(r,comp,level)+[r.get(k) if d is None else cell(r,k,d,signed=('plus_minus' in k or 'net_rating' in k or k.endswith('_diff')),percent=k.endswith('_pct')) for _,k,d in fields] for r in rows]
        visible=ident+['GP','ON MIN','OFF MIN','ON +/-','OFF +/-','ON NetRtg','OFF NetRtg','ON−OFF NetRtg','Both rating GP','Known time %']
        note=METHOD_NOTES[method]+' Stint MIN and +/- are separate from possession-sample points. ON−OFF is ON minus OFF, including DRtg (negative defensive difference is favorable). The competition universe includes games with positive participation evidence; OFF does not include all DNP games. Mixed/unknown possession counts and classified coverage remain available under Visible columns.'
        return html.Div([html.P(note,className='muted'),interactive_table(ident+[h for h,_,_ in fields],data,table_id,visible_headers=visible)])
    if view in RATE_GROUPS:
        metrics=RATE_GROUPS[view]
        fields=([('GP','games',0)] if level=='competition' else [])+[(h,k,d) for h,k,d in [('Observed seconds','on_seconds',0),('Reported seconds','reported_seconds',0),('Known team time %','team_known_time_pct',1),('Supported off poss.','supported_off_possessions',0),('Supported def poss.','supported_def_possessions',0),('Eligible team off poss.','eligible_off_possessions',0),('Eligible team def poss.','eligible_def_possessions',0)]]
        if level=='competition':fields.append(('Poss. eligible GP','possession_eligible_games',0))
        visible=ident+['GP','Observed seconds','Supported off poss.','Supported def poss.']+list(metrics.values())
        for k,h in metrics.items():
            fields.extend([(h,k,1),(h+' numerator',k+'_numerator',2),(h+' denominator',k+'_denominator',2)])
            if level=='competition':fields.extend([(h+' sample GP',k+'_games',0),(h+' positive exposure GP',k+'_positive_exposure_games',0)])
        data=[identity_cells(r,comp,level)+[cell(r,k,d,percent=k.endswith('_pct') and 'stl_pct' not in k) for _,k,d in fields] for r in rows]
        note='Event role rates use observed court opportunities; usage is a proxy, FG assist % uses linked assists to teammate field goals. Supported-full rates use matched events from whole supported possessions only; production / 100 uses the mean of offensive and defensive possession exposure, except STL / 100 def poss. and usage proxy. Rate-specific numerator, denominator and sample GP (totals only) are available in Visible columns. Missing values are not zero.'
        return html.Div([html.P(note,className='muted'),interactive_table(ident+[h for h,_,_ in fields],data,table_id,visible_headers=visible)])
    if view.startswith('shot_'):
        event=view=='shot_event';fields=[('GP','games',0)]+([('Stint MIN','minutes',1),('+/-','plus_minus',0)] if event else [('Sample MIN','sample_minutes',1),('Off poss.','off_possessions',0),('Def poss.','def_possessions',0),('ORtg','ortg',1),('DRtg','drtg',1),('NetRtg','net_rating',1)])
        for prefix,label in (('off_','Team'),('def_','Opponent')):
            fields.extend((label+' '+h,prefix+k,d) for h,k,d in [('2PM','fg2_made',0),('2PA','fg2_attempted',0),('2P%','fg2_pct',1),('3PM','fg3_made',0),('3PA','fg3_attempted',0),('3P%','fg3_pct',1),('FTM','ft_made',0),('FTA','ft_attempted',0),('FT%','ft_pct',1)])
        data=[[r['state']]+[cell(tactical_display(r),k,d,percent=k.endswith('_pct')) for _,k,d in fields] for r in rows]
        visible=['State','GP','Stint MIN','Sample MIN','Off poss.','Def poss.','Team 2P%','Team 3P%','Team FT%','Opponent 2P%','Opponent 3P%','Opponent FT%']
        return html.Div([html.P('Event-checked shooting sample, separate from the ON/OFF rating publication. UNKNOWN and MIXED are not OFF. Shooting counts and denominators are available under Visible columns.',className='muted'),interactive_table(['State']+[h for h,_,_ in fields],data,table_id,visible_headers=visible)])
    fields=[('GP','games',0),('Opponent player MIN','opponent_player_minutes',1),('PTS','points',0),('PTS / 40 opp player MIN','points_per40',1),('2PM','fg2_made',0),('2PA','fg2_attempted',0),('2P%','fg2_pct',1),('3PM','fg3_made',0),('3PA','fg3_attempted',0),('3P%','fg3_pct',1),('FTM','ft_made',0),('FTA','ft_attempted',0),('FT%','ft_pct',1),('ORB','oreb',0),('DRB','dreb',0),('TOV','turnovers',0)]
    data=[[r['position_bucket'],r['state']]+[cell(opponent_position_display(r),k,d,percent=k.endswith('_pct')) for _,k,d in fields] for r in rows]
    return html.Div([html.P('Opponent production by declared position during coexistence or absence. Opponent player minutes sum across players in the bucket, not game or stint minutes. This does not identify a direct defender or prove causality.',className='muted'),interactive_table(['Position','State']+[h for h,_,_ in fields],data,table_id)])


def register_impact_callbacks(app,queries):
    if dag is None:return
    def k(part):return key(part,MATCH,MATCH,MATCH,MATCH)
    @app.callback(Output(k('level'),'options'),Output(k('level'),'value'),Output(k('method'),'disabled'),Output(k('minutes'),'disabled'),Output(k('possessions'),'disabled'),Input(k('view'),'value'),State(k('level'),'value'),State(k('load'),'id'))
    def controls(view,level,identity):
        if identity['game']:
            levels={'game':'Game','period':'Single period'} if view=='onoff' else {'game':'Game'}
        elif identity['player'] and (view=='onoff' or view in RATE_GROUPS):
            levels={'competition':'Competition totals','game':'Game log'}
        else:levels={'competition':'Competition totals'}
        disabled=view!='onoff'
        return [dict(label=l,value=v) for v,l in levels.items()],level if level in levels else next(iter(levels)),disabled,disabled,disabled
    @app.callback(Output(k('period'),'disabled'),Input(k('level'),'value'))
    def period_enabled(level):return level!='period'
    @app.callback(Output(k('content'),'children'),Output(k('chart-data'),'data'),Input(k('load'),'n_clicks'),State(k('load'),'id'),State(k('view'),'value'),State(k('level'),'value'),State(k('method'),'value'),State(k('period'),'value'),State(k('minutes'),'value'),State(k('possessions'),'value'),prevent_initial_call=True)
    def load(clicks,identity,view,level,method,period,minutes,possessions):
        if not clicks:raise PreventUpdate
        comp,org,player,game=(identity[n] for n in ('competition','organisation','player','game'))
        try:
            rows,msg,receipt=load_impact(queries,comp,org,player,game,view,level,method,period if level=='period' else None)
            if view=='onoff':rows=eligible_rating_rows(rows,method,minutes,possessions)
            label=f'{VIEWS[view]} · {level}'+(f' · {METHODS[method]} · min {minutes} min ON/OFF and {possessions} possessions per state/side' if view=='onoff' else '')
            if not rows:return html.Div([html.P(msg,className='muted'),notice('No matching verified data',label)]),None
            result=html.Div([html.P(label,role='status'),html.P(msg,className='muted'),render(comp,org,player,game,view,level,method,rows)])
            chart=dict(competition=comp,organisation=org,player=player,game=game,method=method,rows=rows,minutes=minutes,possessions=possessions) if view=='onoff' and level=='competition' else None
            return result,chart
        except (ValueError,QueryBusy) as exc:return notice('Player impact unavailable',str(exc)),None
        except Exception:
            LOG.exception('Player impact load failed');return notice('Player impact unavailable','Inspect the local server log and reload.'),None
    @app.callback(Output(k('chart'),'children'),Input(k('chart-data'),'data'),Input('theme-choice','value'),State(k('load'),'id'))
    def chart(data,theme,identity):
        if not data or any(data.get(n)!=identity[n] for n in ('competition','organisation','player','game')):return None
        try:return dcc.Graph(figure=rating_chart(data['rows'],data['method'],data['minutes'],data['possessions'],theme,bool(data['player'])),config={'displaylogo':False,'responsive':True,'toImageButtonOptions':{'format':'png','filename':'bda-on-off','scale':2}})
        except (ValueError,KeyError,TypeError) as exc:return notice('ON/OFF chart unavailable',str(exc))
