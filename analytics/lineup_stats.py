"""Lineup combinations and matchups, based on immutable reconstruction snapshots.

Stint scores and possession-sample scores are deliberately separate. A complete
possession is credited to combinations present in EVERY segment, including
zero-duration event segments. Terminal credit is an alternative, not additive.
"""
from collections import defaultdict
from itertools import combinations
from functools import lru_cache
from pathlib import Path
import json
import math
import pandas as pd
from .loaders import schedule_games, read_game_table
from .quality import integer, validate_box, validate_periods

TABLES = ('game_manifest','stints','possessions','possession_stints','possession_quality',
          'possession_game_quality','possession_team_quality','lineup_team_quality','lineup_game_quality')
SIDES = ('A','B')
GOOD = ('VERIFIED_EXACT','VERIFIED_TOLERANCE','PARTIAL')
METHODS = ('full','supported_full','terminal')
BASE = ['seconds','stints','points_for','points_against']
POS = ['off_possessions','def_possessions','off_points','def_points','off_seconds','def_seconds',
       'off_fga','def_fga','off_fta','def_fta','off_turnovers','def_turnovers','off_oreb','def_oreb']
VALUES = BASE + [m+'_'+v for m in METHODS for v in POS]
KEYS = ['competition_id','game_id','organisation_id','opponent_organisation_id','size','players','opponent_players','period_number','win']


def require(condition, reason):
    if not condition: raise ValueError(reason)


def load_lineup_snapshot(data, comp, *, source_csv=False):
    root = data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)
    require((root/'manifest.json').is_file(),'NO_PUBLISHED_RECONSTRUCTION_SNAPSHOT')
    manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    require(manifest.get('competition_id') == comp and manifest.get('schema_version') == '1.0','SNAPSHOT_IDENTITY')
    frames={}
    for name in TABLES:
        meta=manifest.get('tables',{}).get(name)
        require(meta is not None and meta.get('file')==name+'.parquet','SNAPSHOT_FILE_'+name)
        require((root/(name+('.csv' if source_csv else '.parquet'))).is_file(),'MISSING_SNAPSHOT_TABLE_'+name)
        df=pd.read_csv(root/(name+'.csv')) if source_csv else pd.read_parquet(root/meta['file'],engine='pyarrow')
        require(len(df)==meta['rows'] and df.competition_id.eq(comp).fillna(False).all(),'SNAPSHOT_ROWS_'+name)
        frames[name]={int(k):g for k,g in df.groupby('game_id')}
    require(set(frames['game_manifest'])==set(manifest['game_ids']),'SNAPSHOT_GAME_IDS')
    return frames


def lineup(value, roster):
    if value is None or pd.isna(value): return ()
    a=json.loads(value)
    require(isinstance(a,list) and len(a)==5 and all(type(x)==int and x>0 for x in a) and len(set(a))==5,'INVALID_LINEUP')
    require(set(a)<=roster,'LINEUP_ROSTER_MISMATCH')
    return tuple(sorted(a))


def label(players):
    return json.dumps(list(players),separators=(',',':'))


def common_lineup(lineups):
    if not lineups or any(not x for x in lineups):return ()
    return tuple(sorted(set.intersection(*(set(x) for x in lineups))))


@lru_cache(maxsize=16384)
def groups(a,b):
    out=[(n,label(x),'') for n in range(2,len(a)+1) for x in combinations(a,n)]
    if len(a)==len(b)==5:out.append((5,label(a),label(b)))
    return tuple(out)


def _rows(comp, game, teams, period, side, a,b):
    other='B' if side=='A' else 'A'
    for n,x,y in groups(a,b):
        yield (comp,game,int(teams[side]['organisation_id']),int(teams[other]['organisation_id']),n,x,y,period,int(teams[side]['points']>teams[other]['points']))


def _add(store,key,updates):
    r=store[key]
    for k,v in updates.items(): r[k]+=v


def player_state_rows(comp, game, teams, period, side, active, lineups):
    """Exhaustive state partition: missing lineups never establish OFF."""
    other = 'B' if side == 'A' else 'A'
    complete = bool(lineups) and all(lineups)
    common = set.intersection(*(set(x) for x in lineups)) if complete else set()
    union = set.union(*(set(x) for x in lineups)) if complete else set()
    for pid in sorted(active):
        state = ('unknown' if not complete else 'on' if pid in common else
                 'mixed' if pid in union else 'off')
        yield (comp, game, int(teams[side]['organisation_id']),
               int(teams[other]['organisation_id']), 1, str(pid), state, period,
               int(teams[side]['points'] > teams[other]['points']))


def game_data(comp, game, teams, periods, n, roster, frames, schedule, *, onoff_players=None):
    """Returns additive period records and two team-side quality records.
    Bad possession links never erase valid stint time and scoring.
    """
    def f(name):return frames.get(name,{}).get(game,pd.DataFrame())
    m=f('game_manifest');s=f('stints');lq=f('lineup_team_quality');gq=f('lineup_game_quality')
    require(len(m)==len(gq)==1 and len(lq)==2 and set(lq.team_side)==set(SIDES),'MISSING_LINEUP_QUALITY')
    m=m.iloc[0];gq=gq.iloc[0];lq=lq.set_index('team_side')
    require(m.status in ('READY','REVIEW') and m.lineup_status==gq.status and len(s)==m.stints and len(s)>0,'NO_PUBLISHED_LINEUPS')
    require(not s.stint_id.duplicated().any() and s.stint_id.map(integer).all(),'DUPLICATE_STINT')
    require(set(s.period_number)==set(range(1,n+1)),'STINT_PERIOD_COVERAGE')
    require(s[['duration_seconds','points_a','points_b','start_elapsed','end_elapsed']].apply(lambda col:col.map(integer)).all().all(),'INVALID_STINT_VALUES')
    require(s.end_elapsed.sub(s.start_elapsed).eq(s.duration_seconds).all(),'STINT_DURATION')
    game_seconds=2400+(n-4)*300
    require(gq.game_seconds==game_seconds,'GAME_DURATION')
    # Time must tile every period; zero-duration scoring stints are retained.
    for p,g in s.groupby('period_number'):
        start=(p-1)*600 if p<=4 else 2400+(p-5)*300
        end=start+(600 if p<=4 else 300)
        g=g.sort_values(['start_elapsed','stint_id'])
        require(g.start_elapsed.iloc[0]==start and g.end_elapsed.iloc[-1]==end and g.start_elapsed.iloc[1:].tolist()==g.end_elapsed.iloc[:-1].tolist(),'STINT_TIME_GAP_OR_OVERLAP')
        for side in SIDES:
            ref=periods[(periods.period_number==p)&(periods.team_side==side)].points.iloc[0]
            require(g['points_'+side.lower()].sum()==ref,'STINT_PERIOD_SCORE_MISMATCH')
    store=defaultdict(lambda:defaultdict(float)); known={}; eligible={}; quality=[]
    for side in SIDES:
        q=lq.loc[side]
        eligible[side]=(q.status in GOOD and q.minutes_reference_valid==True and q.pm_reference_valid==True
                        and q.residual_seconds_violations==0 and q.residual_pm_violations==0 and q.game_seconds==game_seconds)
        known[side]={int(r.stint_id):lineup(getattr(r,'lineup_'+side.lower()),roster[side]) for r in s.itertuples()}
        secs=sum(r.duration_seconds for r in s.itertuples() if known[side][int(r.stint_id)])
        require(secs==q.known_seconds,'LINEUP_KNOWN_TIME_MISMATCH')
        other='B' if side=='A' else 'A'
        known_for=sum(getattr(r,'points_'+side.lower()) for r in s.itertuples() if known[side][int(r.stint_id)])
        known_against=sum(getattr(r,'points_'+other.lower()) for r in s.itertuples() if known[side][int(r.stint_id)])
        quality.append(dict(competition_id=comp,game_id=game,team_side=side,organisation_id=teams[side]['organisation_id'],
            team_code=teams[side].get('team_code'),team_name=teams[side].get('team_name'),lineup_status=q.status,stint_eligible=eligible[side],game_seconds=game_seconds,known_seconds=secs,
            known_time_pct=100*secs/game_seconds,known_points_for=known_for,known_points_against=known_against,
            unknown_points_for=teams[side]['points']-known_for,unknown_points_against=teams[other]['points']-known_against,clock_review=pd.notna(gq.clock_flags) and bool(str(gq.clock_flags).strip()),
            ot_inferred_periods=q.ot_boundary_inferred_team_periods,reason='ELIGIBLE' if eligible[side] else 'LINEUP_REFERENCE_REVIEW',
            possession_eligible=False,possession_reason='NOT_CHECKED',candidate_possessions=0,full_five_possessions=0,
            supported_full_five_possessions=0,terminal_five_possessions=0,unallocated_score_for=math.nan,unallocated_score_against=math.nan))
    if onoff_players is not None:
        # A known on-court appearance is positive participation evidence even
        # if the source participation flag disagrees. Never infer OFF from it.
        onoff_players = {side: set(onoff_players[side]) | set().union(*map(set, known[side].values()))
                         for side in SIDES}
    for r in s.itertuples():
        for side,other in (('A','B'),('B','A')):
            if not eligible[side]:continue
            a=known[side][int(r.stint_id)];b=known[other][int(r.stint_id)] if eligible[other] else ()
            updates=dict(seconds=r.duration_seconds,stints=1,points_for=getattr(r,'points_'+side.lower()),points_against=getattr(r,'points_'+other.lower()))
            keys = (_rows(comp,game,teams,r.period_number,side,a,b) if onoff_players is None else
                    player_state_rows(comp,game,teams,r.period_number,side,onoff_players[side],[a]))
            for key in keys:_add(store,key,updates)
    # Stage possession updates so failure cannot leak partially credited rows.
    try:
        p=f('possessions');seg=f('possession_stints');pq=f('possession_quality');pg=f('possession_game_quality');pt=f('possession_team_quality')
        require(len(pg)==1 and len(pt)==2 and set(pt.team_side)==set(SIDES) and len(p)>0 and len(seg)>0,'MISSING_POSSESSION_TABLES')
        require(pg.iloc[0].status==m.possession_status and m.possession_status in ('STRUCTURAL_PASS','REVIEW') and pg.iloc[0].reference_review==False and schedule.get('game_play_by_play_status_code')=='VALID','POSSESSION_REFERENCE_REVIEW')
        require(len(p)==m.possessions==pg.iloc[0].candidates and len(seg)==m.segments and len(pq)==len(p),'POSSESSION_COUNT_MISMATCH')
        require(not p.possession_id.duplicated().any() and not pq.possession_id.duplicated().any() and not seg.duplicated(['possession_id','stint_id']).any(),'DUPLICATE_POSSESSION_LINK')
        require(pq.structural_fail.eq(False).fillna(False).all() and pq.reference_review.eq(False).fillna(False).all(),'POSSESSION_QUALITY_FAIL')
        require(set(p.possession_id)==set(seg.possession_id)==set(pq.possession_id),'POSSESSION_ID_MISMATCH')
        require(set(p.offense_team_side)==set(SIDES) and set(p.period_number)==set(range(1,n+1)),'POSSESSION_SIDE_PERIOD')
        pt=pt.set_index('team_side');st=s.set_index('stint_id');pq=pq.set_index('possession_id')
        for side in SIDES:
            ps=p[p.offense_team_side==side]
            require(len(ps)==pt.loc[side,'candidates'] and integer(pt.loc[side,'technical_points']) and ps.points.sum()+pt.loc[side,'technical_points']==teams[side]['points'],'POSSESSION_SCORE_REFERENCE')
        # Segment points are a subset of stint scoring (unlinked technical points can remain).
        for col in ('points_a','points_b'):
            sums=seg.groupby('stint_id')[col].sum()
            require(set(sums.index)<=set(st.index) and sums.le(st[col].reindex(sums.index)).all(),'SEGMENT_STINT_SCORE_MISMATCH')
        # Validate all segment totals and identities in vectorized joins, then
        # use lightweight per-possession dictionaries for attribution.
        cols=['duration_seconds','points_a','points_b','offense_points','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds']
        require(seg[cols+['start_elapsed','end_elapsed']].apply(lambda col:col.map(integer)).all().all(),'INVALID_SEGMENT_VALUES')
        require(p[['duration_seconds','points','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds','start_elapsed','end_elapsed']].apply(lambda col:col.map(integer)).all().all(),'INVALID_POSSESSION_VALUES')
        require(p.end_elapsed.sub(p.start_elapsed).eq(p.duration_seconds).all(),'POSSESSION_DURATION')
        pidx=p.set_index('possession_id');ids=seg.possession_id
        for k in ('period_number','offense_team_side','confidence'):
            require(pidx[k].reindex(pq.index).tolist()==pq[k].tolist(),'POSSESSION_QUALITY_IDENTITY')
            c='possession_confidence' if k=='confidence' else k
            require(pidx[k].reindex(ids).tolist()==seg[c].tolist(),'SEGMENT_IDENTITY')
        require(p.confidence.isin(['SUPPORTED','REVIEW']).all() and pq.empty_tail.isin([True,False]).all(),'INVALID_POSSESSION_QUALITY')
        require(pidx.start_reason.eq('EXPECTED_TAIL').reindex(pq.index).tolist()==pq.empty_tail.tolist(),'EMPTY_TAIL_MISMATCH')
        a=seg.offense_team_side.eq('A')
        require((seg.points_a.where(a,seg.points_b)==seg.offense_points).all() and seg.points_b.where(a,seg.points_a).eq(0).all(),'SEGMENT_POINT_SIDE')
        sums=seg.groupby('possession_id')[cols].sum()
        for col in ('duration_seconds','field_goal_attempts','free_throw_attempts','turnovers','offensive_rebounds','offense_points'):
            require(sums[col].eq(pidx['points' if col=='offense_points' else col].reindex(sums.index)).all(),'SEGMENT_TOTAL_MISMATCH_'+col)
        bounds=seg.groupby('possession_id').agg(start=('start_elapsed','min'),end=('end_elapsed','max'))
        require(bounds.start.eq(pidx.start_elapsed.reindex(bounds.index)).all() and bounds.end.eq(pidx.end_elapsed.reindex(bounds.index)).all(),'POSSESSION_SEGMENT_BOUNDS')
        require(seg.terminal_event_link.isin([True,False]).all() and seg.groupby('possession_id').terminal_event_link.sum().le(1).all(),'TERMINAL_LINK_AMBIGUOUS')
        require(set(seg.stint_id)<=set(st.index),'SEGMENT_STINT_IDENTITY')
        for k in ('period_number',):
            require(st[k].reindex(seg.stint_id).tolist()==seg[k].tolist(),'SEGMENT_STINT_IDENTITY')
        require((st.start_elapsed.reindex(seg.stint_id).to_numpy()<=seg.start_elapsed.to_numpy()).all() and (st.end_elapsed.reindex(seg.stint_id).to_numpy()>=seg.end_elapsed.to_numpy()).all() and seg.end_elapsed.sub(seg.start_elapsed).eq(seg.duration_seconds).all(),'SEGMENT_TIME_MISMATCH')
        bypos=defaultdict(list);terminal_ids={}
        for z in seg.itertuples():
            sid=int(z.stint_id);pid=int(z.possession_id)
            bypos[pid].append(sid)
            if z.terminal_event_link:terminal_ids[pid]=sid
            for side in SIDES:
                require(lineup(getattr(z,'lineup_'+side.lower()),roster[side])==known[side][sid],'SEGMENT_LINEUP_MISMATCH')
        tails=pq.empty_tail.to_dict()
        stage=defaultdict(lambda:defaultdict(float));qc={side:defaultdict(int) for side in SIDES}
        for r in p.itertuples():
            ids=bypos[r.possession_id]
            # Keep candidate tails in full sample; supported subset excludes them.
            all_players={side:common_lineup([known[side][i] for i in ids]) if eligible[side] else () for side in SIDES}
            terminal={side:known[side][terminal_ids[r.possession_id]] if eligible[side] and r.possession_id in terminal_ids else () for side in SIDES}
            methods={'full':all_players,'terminal':terminal}
            if r.confidence=='SUPPORTED' and not bool(tails[r.possession_id]):methods['supported_full']=all_players
            for side,other in (('A','B'),('B','A')):
                qc[side]['candidate_possessions']+=1
                prefix='off_' if side==r.offense_team_side else 'def_'
                for method,ls in methods.items():
                    if len(ls[side])==5:qc[side][method+'_five_possessions']+=1
                    updates={method+'_'+prefix+k:v for k,v in dict(possessions=1,points=r.points,seconds=r.duration_seconds,fga=r.field_goal_attempts,fta=r.free_throw_attempts,turnovers=r.turnovers,oreb=r.offensive_rebounds).items()}
                    if onoff_players is None:
                        keys = _rows(comp,game,teams,r.period_number,side,ls[side],ls[other])
                    elif eligible[side]:
                        sequence = ([terminal[side]] if method=='terminal' else
                                    [known[side][i] for i in ids])
                        keys = player_state_rows(comp,game,teams,r.period_number,side,onoff_players[side],sequence)
                    else:
                        keys = ()
                    for key in keys:_add(stage,key,updates)
        for key,row in stage.items():_add(store,key,row)
        for q in quality:
            side=q['team_side'];other='B' if side=='A' else 'A';q.update(qc[side]);q.update(possession_eligible=eligible[side],possession_reason='REFERENCE_CHECKED_BOUNDARIES_MAY_REVIEW' if eligible[side] else 'LINEUP_REFERENCE_REVIEW',
                unallocated_score_for=teams[side]['points']-seg['points_'+side.lower()].sum(),unallocated_score_against=teams[other]['points']-seg['points_'+other.lower()].sum())
    except (ValueError,KeyError,TypeError) as exc:
        for q in quality:q['possession_reason']=str(exc)
    return [dict(zip(KEYS,key),**{v:row.get(v,0) for v in VALUES}) for key,row in store.items()],quality


def rates(df):
    df=df.copy()
    df['minutes']=df.seconds/60;df['plus_minus']=df.points_for-df.points_against
    df['plus_minus_per40']=2400*df.plus_minus/df.seconds.where(df.seconds>0)
    for m in METHODS:
        for typ in ('off','def'):
            count=df[m+'_'+typ+'_possessions'];pts=df[m+'_'+typ+'_points']
            df[m+'_'+typ+'_ppp']=pts/count.where(count>0)
            df[m+'_'+('ortg' if typ=='off' else 'drtg')]=100*df[m+'_'+typ+'_ppp']
            df[m+'_'+typ+'_tov_pct']=100*df[m+'_'+typ+'_turnovers']/count.where(count>0)
            fga=df[m+'_'+typ+'_fga'];df[m+'_'+typ+'_fta_fga']=df[m+'_'+typ+'_fta']/fga.where(fga>0)
        df[m+'_net_rating']=df[m+'_ortg']-df[m+'_drtg']
        secs=df[m+'_off_seconds']+df[m+'_def_seconds']
        if m!='terminal':
            df[m+'_sample_pace']=1200*(df[m+'_off_possessions']+df[m+'_def_possessions'])/secs.where(secs>0)
    return df


def aggregate(df, keys):
    if df.empty:
        return rates(pd.DataFrame(columns=keys+VALUES+['games']+[m+'_games' for m in METHODS],dtype=object))
    g=df.groupby(keys,sort=True,dropna=False)
    result=g[VALUES].sum().reset_index()
    result['games']=g.game_id.nunique().to_numpy()
    for m in METHODS:
        mask=df[m+'_off_possessions'].gt(0)|df[m+'_def_possessions'].gt(0)
        counts=df[mask].groupby(keys,sort=True,dropna=False).game_id.nunique().rename(m+'_games')
        result=result.merge(counts.reset_index(),on=keys,how='left')
        result[m+'_games']=result[m+'_games'].fillna(0).astype(int)
    return rates(result)


def build_lineup_tables(data,comp,*,source_csv=False):
    data=Path(data);frames=load_lineup_snapshot(data,comp,source_csv=source_csv)
    rows=[];quality=[]
    for rec in schedule_games(data,comp).to_dict('records'):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game)
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec)
            periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams)
            require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game);roster={}
            require(not players.player_id.duplicated().any() and players.player_id.map(integer).all(),'INVALID_PLAYER_ID')
            for side in SIDES:
                z=players[players.team_side==side]
                require(len(z)>=5 and z.organisation_id.eq(teams[side]['organisation_id']).all(),'PLAYER_TEAM_MISMATCH')
                roster[side]=set(z.player_id.astype(int))
            r,q=game_data(comp,game,teams,periods,n,roster,frames,rec);rows.extend(r);quality.extend(q)
        except (ValueError,KeyError,TypeError) as exc:
            for side in SIDES:quality.append(dict(competition_id=comp,game_id=game,team_side=side,organisation_id=rec.get('team_'+side.lower()+'_organisation_id'),stint_eligible=False,possession_eligible=False,reason=str(exc),possession_reason='NO_ELIGIBLE_STINTS'))
    groups.cache_clear()
    raw=pd.DataFrame(rows,columns=KEYS+VALUES);q=pd.DataFrame(quality)
    if raw.empty:return {'lineup_game_stats':raw,'lineup_competition_stats':raw,'lineup_period_stats':raw,'lineup_matchup_game_stats':raw,'lineup_matchup_competition_stats':raw,'lineup_analytics_quality':q}
    combo=raw[raw.opponent_players.eq('')].drop(columns='opponent_players');match=raw[raw.opponent_players.ne('')]
    gamekeys=['competition_id','game_id','organisation_id','opponent_organisation_id','size','players','win'];compkeys=['competition_id','organisation_id','size','players']
    quality_keys=['competition_id','game_id','organisation_id']
    quality_cols=['team_code','team_name','lineup_status','known_time_pct','clock_review','ot_inferred_periods','possession_eligible','possession_reason']
    def attach(table):
        return table.merge(q[quality_keys+quality_cols],on=quality_keys,how='left',validate='many_to_one')
    def competition(table, keys):
        totals=aggregate(table,keys)
        seen=attach(table[keys+['game_id']].drop_duplicates())
        for name, mask in [('partial_lineup_games',seen.lineup_status.eq('PARTIAL')),
                           ('clock_review_games',seen.clock_review.eq(True)),
                           ('ot_inferred_games',seen.ot_inferred_periods.gt(0)),
                           ('possession_eligible_games',seen.possession_eligible.eq(True))]:
            cnt=seen[mask].groupby(keys,dropna=False).size().rename(name)
            totals=totals.merge(cnt.reset_index(),on=keys,how='left')
            totals[name]=totals[name].fillna(0).astype(int)
        labels=q.groupby(['competition_id','organisation_id'])[['team_code','team_name']].agg(lambda x: x.dropna().iloc[0] if x.dropna().nunique()==1 else None).reset_index()
        return totals.merge(labels,on=['competition_id','organisation_id'],how='left',validate='many_to_one')
    return {'lineup_game_stats':attach(aggregate(combo,gamekeys)),
            'lineup_competition_stats':competition(combo,compkeys),
            'lineup_period_stats':attach(rates(combo)),
            'lineup_matchup_game_stats':attach(aggregate(match,gamekeys+['opponent_players'])),
            'lineup_matchup_competition_stats':competition(match,compkeys+['opponent_organisation_id','opponent_players']),
            'lineup_analytics_quality':q}


def filter_lineups(table, *, method='supported_full', min_minutes=0, min_off_possessions=0, min_def_possessions=0, min_games=1):
    """Descriptive sample filters; no rows are deleted from the published dataset."""
    if method not in METHODS:raise ValueError('Unknown possession method')
    if min(min_minutes,min_off_possessions,min_def_possessions,min_games)<0:raise ValueError('Negative sample threshold')
    return table[table.minutes.ge(min_minutes)&table[method+'_off_possessions'].ge(min_off_possessions)&
                 table[method+'_def_possessions'].ge(min_def_possessions)&table.games.ge(min_games)].copy()

