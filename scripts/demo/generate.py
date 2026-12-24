"""Generate and validate a completely synthetic, offline dashboard dataset."""
import argparse
from collections import Counter
import json
from pathlib import Path
import pandas as pd
from config import BASE_DIR, DATA_DIR
from collectors.raw_storage import write_gzip
from processing.parsers import parse_game
from reconstruction.pipeline import run_batch
from analytics.materialization.executor import run
from analytics.materialization.catalog import build
from .simulator import COMPETITION_ID, games

DEFAULT_OUTPUT = BASE_DIR / 'demo_data'
DEFAULT_SEED = 20261235


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_tables(tables, truth):
    """Independently replay the parsed event ledger against every box row."""
    pbp=tables['pbp'];players=tables['box_players'];teams=tables['box_teams'];periods=tables['period_scores']
    require(len(players)==24 and players.player_id.nunique()==24, 'Expected 24 unique player rows')
    require(len(teams)==2 and len(periods)==2*truth['periods'],'Invalid team or period coverage')
    actor=Counter(); scores={'A':0,'B':0}; quarter=Counter(); first_five=Counter()
    for e in pbp.itertuples(index=False):
        gid=int(e.player_id) if pd.notna(e.player_id) else None
        c=e.action_code;s=e.team_side
        if c in ('P2','P3','FT'):
            require(gid is not None and pd.notna(e.made_effective),'Unknown shot result')
            k={'P2':'fg2','P3':'fg3','FT':'ft'}[c];v={'P2':2,'P3':3,'FT':1}[c]
            actor[gid,k+'_attempted']+=1
            if bool(e.made_effective):
                actor[gid,k+'_made']+=1;actor[gid,'points']+=v;scores[s]+=v;quarter[int(e.period_number),s]+=v
                period=int(e.period_number); length=600 if period<=4 else 300
                if length-int(e.clock_seconds)<=min(length,300):
                    first_five[period,s]+=v
                if c=='P2' and any(x in e.description for x in ('under the basket','inside paint')):
                    actor[gid,'paint_fg_made']+=1
            if c=='P2' and any(x in e.description for x in ('under the basket','inside paint')):
                actor[gid,'paint_fg_attempted']+=1
        elif c=='REB':
            actor[gid,'reb_offensive' if 'offensive' in e.description else 'reb_defensive']+=1
        elif c in ('ASS','ST','BS','TO','FOUL','RFOUL'):
            k={'ASS':'assists','ST':'steals','BS':'blocks','TO':'turnovers','FOUL':'fouls','RFOUL':'fouls_drawn'}[c]
            actor[gid,k]+=1
            if c=='BS':
                require(pd.notna(e.player2_id),'Block without shooter')
                actor[int(e.player2_id),'blocks_received']+=1
        require(int(e.score_a)==scores['A'] and int(e.score_b)==scores['B'],'PBP score chain mismatch')
    require(scores=={'A':truth['score_a'],'B':truth['score_b']} and scores['A']!=scores['B'],'Final score mismatch')
    cols=('points','fg2_attempted','fg2_made','fg3_attempted','fg3_made','ft_attempted','ft_made',
          'reb_offensive','reb_defensive','assists','steals','blocks','blocks_received','turnovers',
          'fouls','fouls_drawn','paint_fg_made','paint_fg_attempted')
    for p in players.itertuples(index=False):
        pid=int(p.player_id)
        for k in cols:require(getattr(p,k)==actor[pid,k],f'Player event mismatch {pid}/{k}')
        require(int(p.seconds_played)==truth['player_seconds'].get(pid,0) and int(p.plus_minus)==truth['player_plus_minus'].get(pid,0),'Player time/plus-minus mismatch')
        require(p.fg_attempted==p.fg2_attempted+p.fg3_attempted and p.fg_made==p.fg2_made+p.fg3_made,'Shooting arithmetic mismatch')
        require(p.reb_total==p.reb_offensive+p.reb_defensive,'Rebound arithmetic mismatch')
    for s in 'AB':
        own=players[players.team_side.eq(s)];row=teams[teams.team_side.eq(s)].iloc[0]
        for k in cols+('fg_made','fg_attempted','reb_total'):
            require(own[k].sum()==row[k],f'Team sum mismatch {s}/{k}')
        require(row.score==scores[s] and own.seconds_played.sum()==5*(2400+300*(truth['periods']-4)),'Team time/score mismatch')
        diff=scores[s]-scores['B' if s=='A' else 'A']
        require(own.plus_minus.sum()==5*diff,'Team plus-minus sum mismatch')
        require(own.fouls.le(4).all(),'Unexpected foul-out')
    for r in periods.itertuples(index=False):
        require(r.points==quarter[int(r.period_number),r.team_side],'Period score mismatch')
        require(r.points_first_five_min==first_five[int(r.period_number),r.team_side],'First-five-minute score mismatch')


def target_dir(output):
    data=Path(output).resolve(); real=DATA_DIR.resolve()
    require(data!=real and real not in data.parents,'Refusing to write inside the real data directory')
    require(not data.exists(),f'Output already exists: {data}. Choose a new demo directory; no existing data will be overwritten.')
    return data


def write_sources(data, seed):
    schedules=[];truths=[]
    for raw, schedule, truth in games(seed):
        tables=parse_game(raw)
        verify_tables(tables,truth)
        comp=str(COMPETITION_ID);gid=str(truth['game_id'])
        write_gzip(data/'raw'/comp/gid/'raw.json.gz',json.dumps(raw,ensure_ascii=False,allow_nan=False).encode('utf-8'))
        out=data/'processed'/comp/gid;out.mkdir(parents=True)
        for name,frame in tables.items():
            frame.to_csv(out/f'{name}.csv',index=False,encoding='utf-8-sig')
        (out/'game_metadata.json').write_text(json.dumps(raw['game'],ensure_ascii=False),encoding='utf-8')
        schedules.append(schedule);truths.append(truth)
        print(f'Synthetic game {gid}: {truth["score_a"]}–{truth["score_b"]}, {truth["periods"]} periods; event/box audit passed.',flush=True)
    metadata=data/'metadata'/str(COMPETITION_ID);metadata.mkdir(parents=True)
    pd.DataFrame(schedules).to_csv(metadata/'schedule.csv',index=False,encoding='utf-8-sig')
    return truths


def verify_snapshot(data, truths):
    folder=data/'analytics/reconstruction/partial/parquet/competitions'/str(COMPETITION_ID)
    m=pd.read_parquet(folder/'game_manifest.parquet')
    require(len(m)==len(truths) and m.lineup_status.eq('VERIFIED_EXACT').all() and m.possession_status.eq('STRUCTURAL_PASS').all(),'Synthetic reconstruction not fully verified')
    players=pd.read_parquet(folder/'player_reconstruction.parquet')
    poss=pd.read_parquet(folder/'possessions.parquet')
    stints=pd.read_parquet(folder/'stints.parquet')
    for truth in truths:
        gid=truth['game_id'];pp=players[players.game_id.eq(gid)];pv=poss[poss.game_id.eq(gid)]
        sv=stints[stints.game_id.eq(gid)]
        require(sv.duration_seconds.sum()==2400+300*(truth['periods']-4),'Reconstructed stint duration mismatch')
        require(len(pp)==24,'Reconstruction player coverage mismatch')
        for p in pp.itertuples(index=False):
            pid=int(p.player_id)
            require(p.reconstructed_seconds==truth['player_seconds'].get(pid,0) and p.reconstructed_plus_minus==truth['player_plus_minus'].get(pid,0),'Independent reconstruction differs from simulator truth')
        for s in 'AB':
            own=pv[pv.offense_team_side.eq(s)]
            require(len(own)==truth[f'possessions_{s.lower()}'],'Independent possession count differs from simulator truth')
            require(own.points.sum()==truth[f'score_{s.lower()}'] and sv[f'points_{s.lower()}'].sum()==truth[f'score_{s.lower()}'],'Reconstructed possession/stint scoring mismatch')


def build_demo(output=DEFAULT_OUTPUT, seed=DEFAULT_SEED):
    import pyarrow  # fail before creating output if runtime is not installed
    data=target_dir(output)
    data.mkdir(parents=True,exist_ok=False)
    truths=write_sources(data,seed)
    rc=run_batch(COMPETITION_ID,allow_partial=True,processed_root=data/'processed',
                 raw_root=data/'raw',output_root=data/'analytics/reconstruction')
    require(rc==0,'Reconstruction failed')
    verify_snapshot(data,truths)
    print('Independent reconstructed minutes, plus/minus, possessions and scoring all match simulator truth.',flush=True)
    jobs=run(data,[COMPETITION_ID],retry_failed=True)
    require(all(v in ('COMPLETE','UP_TO_DATE','UNAVAILABLE') for v in jobs.values()) and len(jobs)==16,
            'One or more routine analytics jobs failed or were blocked')
    report=build(data,write=True)
    summary=report['summary']
    require(summary['competitions']==1 and summary['games']==6 and summary['teams']==4 and summary['players']==48 and summary['errors']==0,'Unexpected catalog coverage or errors')
    manifest={'synthetic':True,'generator_version':1,'seed':seed,'competition_id':COMPETITION_ID,
              'games':truths,'jobs':{job:v for (_,job),v in jobs.items()},'summary':summary,
              'note':'Entirely fictitious teams, players, game events and results. Not actual FIBA statistics.'}
    (data/'demo_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Demo ready: {data}',flush=True)
    print(f'Open the read-only dashboard: python -m dashboard --data-dir "{data}" --port 8051',flush=True)
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=DEFAULT_OUTPUT,help='New directory; existing paths and real data/ are refused')
    p.add_argument('--seed',type=int,default=DEFAULT_SEED,help='Deterministic seed; default curated for an overtime example')
    args=p.parse_args()
    build_demo(args.output,args.seed)


if __name__=='__main__':
    main()
