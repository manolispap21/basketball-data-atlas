"""Field-goal profiles with provider-native and empirical spatial coordinates."""
from pathlib import Path
import math
import re
import json
from collections import Counter
import pandas as pd
from .loaders import schedule_games, read_game_table
from .quality import integer, validate_box, validate_periods
from .lineup_stats import load_lineup_snapshot, game_data, label, require
from .opponent_stats import EVENT_TABLES, load_events, validate_events, SIDES, OTHER
from .player_stats import clean_player
from .shot_geometry import GEOMETRY_FIELDS, assess_frame, annotate_shot

ZONES = ('under the basket','inside paint','inside left wing','inside right wing',
         'inside center','inside left','inside right','outside left wing',
         'outside right wing','outside center','outside left','outside right','back court')
ZONE_RE = re.compile(r'^([23])ptsfg\s+('+'|'.join(map(re.escape,ZONES))+r')(?=,|\s+(?:made|missed)\b|$)',re.I)
FACT = ['competition_id','game_id','event_index','period_number','elapsed_seconds','clock_seconds',
        'organisation_id','opponent_organisation_id','team_code','opponent_team_code','win',
        'player_id','player_identity_verified','shot_value','made','points','source_zone','shot_style',
        'statistic_system','shot_x','shot_y','location_available','off_lineup','def_lineup','description']+GEOMETRY_FIELDS
KEY = ['competition_id','game_id','organisation_id','team_code','direction','kind','group','state','statistic_system','dimension','bucket']

def source_zone(description, value):
    m=ZONE_RE.match(str(description).strip())
    if not m or int(m.group(1))!=value:return 'UNKNOWN'
    zone=m.group(2).lower()
    if (value==2 and zone.startswith('outside')) or (value==3 and (zone.startswith('inside') or zone=='under the basket')):return 'UNKNOWN'
    return zone.upper().replace(' ','_')

def shot_style(description):
    text=str(description).lower().replace('‐','-')
    for name,pattern in [('DUNK',r'\bdunk'),('TIP_IN',r'\btip[ -]?in'),('LAYUP',r'\blay[ -]?up'),('HOOK',r'\bhook'),('FLOATER',r'\bfloat(?:er|ing)\b'),('JUMP_SHOT',r'\bjump shot')]:
        if re.search(pattern,text):return name
    return 'UNKNOWN'

def location(flag,x,y):
    try:
        x,y=float(x),float(y)
        if str(flag).lower() in ('true','1','1.0') and math.isfinite(x) and math.isfinite(y) and min(x,y)>=0 and (x!=0 or y!=0):return True,x,y
    except (ValueError,TypeError):pass
    return False,None,None

def shot_facts(comp,game,teams,pbp,records,flags,quality):
    raw=pbp.set_index('event_index');eligible={x['team_side']:x['stint_eligible'] for x in quality};out=[]
    for r,s,pid,ls,v in records:
        if r.action_code not in ('P2','P3'):continue
        o=OTHER[s];p=raw.loc[r.event_index];value=int(r.points_attempted);ok,x,y=location(p.get('has_location'),p.get('shot_x'),p.get('shot_y'))
        actor_ok=bool(flags[s]['player_shooting_ok'] and pid is not None)
        out.append(dict(competition_id=comp,game_id=game,event_index=int(r.event_index),period_number=int(r.period_number),elapsed_seconds=int(r.elapsed_seconds),clock_seconds=int(r.clock_seconds),organisation_id=int(teams[s]['organisation_id']),opponent_organisation_id=int(teams[o]['organisation_id']),team_code=teams[s].get('team_code'),opponent_team_code=teams[o].get('team_code'),win=int(teams[s]['points']>teams[o]['points']),player_id=pid if actor_ok else None,player_identity_verified=actor_ok,shot_value=value,made=int(v['points']>0),points=v['points'],source_zone=source_zone(p.get('description'),value),shot_style=shot_style(p.get('description')),statistic_system=str(p.get('statistic_system','UNKNOWN')),shot_x=x,shot_y=y,location_available=ok,off_lineup=label(ls[s]) if eligible[s] and ls[s] else None,def_lineup=label(ls[o]) if eligible[o] and ls[o] else None,description=p.get('description')))
    return out

def profile_rows(facts,active):
    store={}
    for r in facts:
        comp,game=r['competition_id'],r['game_id']
        for direction,org,code,lu in [('OFF',r['organisation_id'],r['team_code'],r['off_lineup']),('DEF',r['opponent_organisation_id'],r['opponent_team_code'],r['def_lineup'])]:
            groups=[('TEAM','','')]
            if direction=='OFF' and r['player_identity_verified']:groups.append(('SHOOTER',str(r['player_id']),''))
            groups.append(('LINEUP',lu or 'UNKNOWN',''))
            players=set(json.loads(lu)) if lu else None
            for pid in active.get(org,()):groups.append(('ONOFF',str(pid),'UNKNOWN' if players is None else 'ON' if pid in players else 'OFF'))
            for kind,group,state in groups:
                base=(comp,game,org,code,direction,kind,group,state,r['statistic_system'])
                for dimension,bucket in [('ZONE',r['source_zone']),('STYLE',r['shot_style']),('VALUE',str(r['shot_value'])),('GEOMETRIC_ZONE',r.get('geometry_zone','UNKNOWN')),('DISTANCE_BAND',r.get('distance_band','UNKNOWN'))]:
                    key=base+(dimension,bucket)
                    v=store.setdefault(key,[0,0,0,0,0,0.0]);v[0]+=1;v[1]+=r['made'];v[2]+=r['points'];v[3]+=int(r['location_available'])
                    distance=r.get('shot_distance_m_est')
                    if distance is not None and math.isfinite(distance):v[4]+=1;v[5]+=distance
    return [k+tuple(v) for k,v in store.items()]

def profiles(rows):
    vals=['fga','fgm','points','located_fga','spatial_fga','distance_sum_m_est'];raw=pd.DataFrame(rows,columns=KEY+vals)
    out={}
    for level,keys in [('game',KEY),('competition',[k for k in KEY if k!='game_id'])]:
        g=raw.groupby(keys,dropna=False,sort=True);t=g[vals].sum().reset_index();t['represented_games']=g.game_id.nunique().to_numpy()
        den=t.groupby([k for k in keys if k!='bucket'],dropna=False).fga.transform('sum')
        t['attempt_share_pct']=100*t.fga/den.where(den>0);t['fg_pct']=100*t.fgm/t.fga.where(t.fga>0);t['efg_pct']=50*t.points/t.fga.where(t.fga>0);t['points_per_shot']=t.points/t.fga.where(t.fga>0);t['location_pct']=100*t.located_fga/t.fga.where(t.fga>0)
        t['spatial_coverage_pct']=100*t.spatial_fga/t.fga.where(t.fga>0)
        t['mean_shot_distance_m_est']=t.distance_sum_m_est/t.spatial_fga.where(t.spatial_fga>0)
        out['shot_profile_'+level+'_stats']=t
    return out

def build_shot_tables(data,comp,*,source_csv=False):
    data=Path(data);frames=load_lineup_snapshot(data,comp,source_csv=source_csv);events=load_events(data,comp,source_csv);facts=[];rows=[];quality=[];calibration=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game)
        q=[dict(competition_id=comp,game_id=game,team_side=s,organisation_id=rec.get('team_'+s.lower()+'_organisation_id'),eligible=False,reason='UNAVAILABLE',fga=None,located_fga=None,source_zone_fga=None,shooter_verified=None,lineup_eligible=False,spatial_fga=None,geometric_zone_fga=None,spatial_conflict_fga=None) for s in SIDES]
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams);require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game);require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
            roster={s:set(players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES};require(all(len(roster[s])>=5 and players[players.team_side.eq(s)].organisation_id.eq(teams[s]['organisation_id']).all() for s in SIDES),'PLAYER_TEAM_MISMATCH')
            _,qq=game_data(comp,game,teams,periods,n,roster,frames,rec);require(rec.get('game_play_by_play_status_code')=='VALID','PBP_METADATA_NOT_VALID')
            pbp=read_game_table(path,'pbp',comp,game);stints=frames['stints'][game];records,_,flags=validate_events(pbp,*(events[k][game] for k in EVENT_TABLES),stints,roster,teams,players)
            ff=shot_facts(comp,game,teams,pbp,records,flags,qq)
            cal=assess_frame(ff,rec)
            for f in ff:f.update(annotate_shot(f,cal['frame_eligible']))
            active={int(teams[s]['organisation_id']):{int(r['player_id']) for r in players[players.team_side.eq(s)].to_dict('records') if clean_player(r)['participation']=='PLAYED'} for s in SIDES}
            rr=profile_rows(ff,active);facts.extend(ff);rows.extend(rr)
            calibration.append(dict(competition_id=comp,game_id=game,**cal))
            for x in q:
                s=x['team_side'];own=[r for r in ff if r['organisation_id']==x['organisation_id']];x.update(eligible=True,reason='EVENT_SHOOTING_REFERENCE_MATCHED',fga=len(own),located_fga=sum(r['location_available'] for r in own),source_zone_fga=sum(r['source_zone']!='UNKNOWN' for r in own),spatial_fga=sum(r['shot_distance_m_est'] is not None for r in own),geometric_zone_fga=sum(r['geometry_zone']!='UNKNOWN' for r in own),spatial_conflict_fga=sum(r['geometry_status']=='SHOT_VALUE_CONFLICT' for r in own),shooter_verified=flags[s]['player_shooting_ok'],lineup_eligible=next(a['stint_eligible'] for a in qq if a['team_side']==s))
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            for x in q:x['reason']=str(exc)
            if not any(x['game_id']==game for x in calibration):calibration.append(dict(competition_id=comp,game_id=game,frame_eligible=False,frame_reason='NO_VERIFIED_SHOT_EVENTS'))
        quality.extend(q)
    out=profiles(rows);out['shot_events']=pd.DataFrame(facts,columns=FACT);out['shot_analytics_quality']=pd.DataFrame(quality);out['shot_spatial_calibration']=pd.DataFrame(calibration);return out


def select_shots(events, organisation_id, *, direction='OFF', players=(), shooter=None):
    """Filter any 1-5 player combination without duplicating event facts.

    ``shooter`` selects a verified actor (opponent shooter in DEF direction).
    Unknown lineups never establish co-presence. Empty players allows all shots.
    """
    if direction not in ('OFF','DEF'):
        raise ValueError('direction must be OFF or DEF')
    ids=tuple(players)
    if len(ids)>5 or len(set(ids))!=len(ids) or any(not integer(p) or p<=0 for p in ids):
        raise ValueError('players must be distinct positive IDs, maximum five')
    key='organisation_id' if direction=='OFF' else 'opponent_organisation_id'
    lineup_key='off_lineup' if direction=='OFF' else 'def_lineup'
    out=events[events[key].eq(organisation_id)].copy()
    if ids:
        wanted=set(ids)
        out=out[out[lineup_key].map(lambda v: isinstance(v,str) and wanted.issubset(json.loads(v)))].copy()
    if shooter is not None:
        out=out[out.player_identity_verified.eq(True)&out.player_id.eq(shooter)].copy()
    return out
