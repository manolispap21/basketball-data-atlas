"""Offline batch reconstruction and versioned competition snapshots."""
import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import pandas as pd
from config import DATA_DIR, PROCESSED_DIR, RAW_DIR
from collectors.raw_storage import raw_path, read_raw, validate_identity, list_raw_paths
from reconstruction.substitutions import normalize_substitutions, SubstitutionError
from reconstruction.lineups import reconstruct_lineups
from reconstruction.stints import build_stints, player_totals
from reconstruction.validation import validate_game
from reconstruction.free_throws import normalize_free_throws
from reconstruction.possessions import reconstruct_possessions
from reconstruction.possession_validation import validate_possessions
from reconstruction.possession_lineups import integrate_possession_lineups
from reconstruction.snapshot_schema import SCHEMA_VERSION, TABLE_COLUMNS, canonical_table

VERSION='0.2.1'
INPUT_NAMES=('pbp','box_players','box_teams','period_scores')
BLOCKING={'FAIL','ERROR'}


class ValidationRejected(ValueError):
    def __init__(self,lineup,possessions):
        self.lineup_status=lineup['status']; self.possession_status=possessions['status']
        super().__init__(f"Validation rejected game: {self.lineup_status} {lineup.get('issues','')} | {self.possession_status} {possessions.get('detail','')}")


def with_ids(frame, comp, game):
    frame=frame.copy()
    for col,v in (('competition_id',comp),('game_id',game)):
        if col in frame and not frame.empty and not frame[col].eq(v).fillna(False).all():
            raise ValueError(f'{col} mismatch')
        frame[col]=v
    return frame


def reconstruct_game(pbp, players, teams, scores, metadata, comp, game):
    """Run the existing engines; retain partial/review outputs, reject FAIL."""
    for name,frame in zip(INPUT_NAMES,(pbp,players,teams,scores)):
        for col,val in (('competition_id',comp),('game_id',game)):
            if col not in frame or not frame[col].eq(val).fillna(False).all():
                raise ValueError(f'{name}: {col} mismatch')
    if pbp.empty:
        return {'lineup_game_quality':with_ids(pd.DataFrame([{'status':'SKIP','issues':'NO_PBP'}]),comp,game),
                'possession_game_quality':with_ids(pd.DataFrame([{'status':'SKIP','detail':'NO_PBP'}]),comp,game)}, 'SKIP','SKIP'
    transitions=normalize_substitutions(pbp)
    results,states=reconstruct_lineups(pbp,players)
    stints,clocks=build_stints(pbp,players,lineup_result=(results,states))
    poss,ledger,issues=reconstruct_possessions(pbp)
    trips=normalize_free_throws(pbp)
    lg,lt,lp,unresolved=validate_game(pbp,players,teams,scores,metadata,lineup_result=(results,states),stint_result=(stints,clocks))
    pg,pt,pr,pq=validate_possessions(pbp,poss,ledger,issues,teams,scores,metadata)
    if lg['status'] in BLOCKING or pg['status'] in BLOCKING:
        raise ValidationRejected(lg,pg)
    segments,event_stints,coverage=integrate_possession_lineups(poss,ledger,stints)
    if (list(states.event_index)!=list(pbp.event_index) or list(event_stints.event_index)!=list(pbp.event_index)
        or len(coverage)!=len(poss) or coverage.segments.le(0).any()):
        raise ValueError('Integration coverage mismatch')
    source_unresolved={(r.period_number,r.team_side):r.conflict_event_indices for r in results}
    for r in unresolved:
        r['conflict_event_indices']=source_unresolved[r['period_number'],r['team_side']]
    frames=dict(substitutions=pd.DataFrame([asdict(t) for t in transitions]),lineup_periods=pd.DataFrame([asdict(r) for r in results]),
        event_lineups=states,stints=stints,period_clock_audit=clocks,player_reconstruction=player_totals(stints,players),free_throw_trips=trips,
        possessions=poss,event_possessions=ledger,issues=issues,possession_stints=segments,event_stints=event_stints,possession_coverage=coverage,
        lineup_game_quality=pd.DataFrame([lg]),lineup_team_quality=pd.DataFrame(lt),lineup_player_quality=lp,unresolved_periods=pd.DataFrame(unresolved),
        possession_game_quality=pd.DataFrame([pg]),possession_team_quality=pd.DataFrame(pt),possession_period_quality=pd.DataFrame(pr),possession_quality=pd.DataFrame(pq))
    return {n:with_ids(f,comp,game) for n,f in frames.items()},lg['status'],pg['status']


def possession_only(pbp, players, teams, scores, metadata, comp, game, failure):
    """Independent candidate possessions; never publish failed lineup rows."""
    for name, frame in zip(INPUT_NAMES, (pbp, players, teams, scores)):
        for col, val in (('competition_id', comp), ('game_id', game)):
            if col not in frame or not frame[col].eq(val).fillna(False).all():
                raise ValueError(f'{name}: {col} mismatch')
    if pbp.empty:
        raise ValueError('No PBP for possession fallback')
    poss, ledger, issues = reconstruct_possessions(pbp)
    pg, pt, pr, pq = validate_possessions(pbp, poss, ledger, issues, teams, scores, metadata)
    if pg['status'] in BLOCKING or pg['status'] == 'SKIP':
        raise ValueError(f"Possession fallback rejected: {pg['status']} {pg.get('detail','')}")
    ls = failure.lineup_status if isinstance(failure, ValidationRejected) else 'ERROR'
    frames = dict(free_throw_trips=normalize_free_throws(pbp), possessions=poss,
        event_possessions=ledger, issues=issues,
        lineup_game_quality=pd.DataFrame([{'status':ls,'issues':str(failure)}]),
        possession_game_quality=pd.DataFrame([pg]), possession_team_quality=pd.DataFrame(pt),
        possession_period_quality=pd.DataFrame(pr), possession_quality=pd.DataFrame(pq))
    return {n:with_ids(f,comp,game) for n,f in frames.items()}, ls, pg['status']


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_game(comp,game,processed_root,raw_root):
    folder=processed_root/str(comp)/str(game)
    paths={name:folder/(name+'.csv') for name in INPUT_NAMES}
    raw=raw_path(raw_root/str(comp)/str(game))
    if raw.exists(): paths['raw']=raw
    hashes={n:sha256(p) for n,p in paths.items()}
    frames=[pd.read_csv(paths[n],dtype={'action_id':'string'} if n=='pbp' else None) for n in INPUT_NAMES]
    metadata=None
    if raw.exists():
        obj=read_raw(raw);validate_identity(obj,comp,game);metadata=obj['game']
    if hashes!={n:sha256(p) for n,p in paths.items()}:
        raise ValueError('Source files changed during read')
    digest=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    return frames,metadata,digest


def discover_games(processed_root,raw_root,competition=None,game=None):
    """Union of local processed game directories and raw payloads."""
    pattern=f'{competition if competition is not None else "*"}/{game if game is not None else "*"}'
    folders=[p for p in processed_root.glob(pattern) if p.is_dir() and p.name.isdigit() and p.parent.name.isdigit()]
    keys={(int(p.parent.name),int(p.name)) for p in folders}
    keys.update((int(p.parent.parent.name),int(p.parent.name)) for p in list_raw_paths(raw_root,competition)
                if p.parent.name.isdigit() and p.parent.parent.name.isdigit() and (game is None or int(p.parent.name)==game))
    return sorted(keys)


def build_snapshot(comp,games,processed_root,raw_root,*,allow_partial=False):
    tables=defaultdict(list); records=[]
    for game in games:
        rec=dict(competition_id=comp,game_id=game,status='ERROR',lineup_status=None,possession_status=None,detail='',events=0,stints=0,possessions=0,segments=0)
        try:
            inputs,meta,digest=load_game(comp,game,processed_root,raw_root)
            rec['source_sha256']=digest
            fallback_detail = None
            try:
                frames,ls,ps=reconstruct_game(*inputs,meta,comp,game)
            except (SubstitutionError, ValidationRejected) as exc:
                if not allow_partial or (isinstance(exc, ValidationRejected) and exc.possession_status in BLOCKING):
                    raise
                try:
                    frames,ls,ps=possession_only(*inputs,meta,comp,game,exc)
                except Exception as fallback_exc:
                    # No fallback rows survive; retain both causes in the game manifest.
                    rec['detail']=f' | fallback: {type(fallback_exc).__name__}: {fallback_exc}'
                    raise exc from fallback_exc
                fallback_detail=f'{type(exc).__name__}: {exc}'
            normalized={n:canonical_table(n,f) for n,f in frames.items()}
            status='SKIP' if ls=='SKIP' else 'READY' if ls.startswith('VERIFIED_') and ps=='STRUCTURAL_PASS' else 'REVIEW'
            if fallback_detail is not None:
                status='POSSESSION_ONLY'
                rec['detail']=fallback_detail
            rec.update(status=status,lineup_status=ls,possession_status=ps,statistic_system=None if inputs[0].empty else inputs[0].statistic_system.iloc[0],
                       events=len(inputs[0]),stints=len(frames.get('stints',[])),possessions=len(frames.get('possessions',[])),segments=len(frames.get('possession_stints',[])))
            for n,f in normalized.items():tables[n].append(f)
        except ValidationRejected as exc:
            rec.update(status='FAIL',lineup_status=exc.lineup_status,possession_status=exc.possession_status,detail=str(exc)+rec['detail'])
        except Exception as exc:
            rec.update(status='ERROR',detail=f'{type(exc).__name__}: {exc}'+rec['detail'])
        records.append(rec)
    tables['game_manifest']=[canonical_table('game_manifest',pd.DataFrame(records))]
    return {n:pd.concat(tables[n],ignore_index=True) if tables[n] else canonical_table(n,pd.DataFrame()) for n in TABLE_COLUMNS}


def publish_snapshot(tables,target,fmt,comp,scope,*,allow_partial=False):
    """Stage and verify. Partial policy retains rejected games only in manifest."""
    game_manifest=tables['game_manifest']
    rejected=game_manifest.loc[game_manifest.status.isin(BLOCKING),'game_id'].astype(int).tolist()
    if rejected and not allow_partial:raise ValueError('Cannot publish failed snapshot')
    # Prevent any rejected game leaking into the analytical tables.
    for name,frame in tables.items():
        if name != 'game_manifest' and frame.game_id.isin(rejected).any():
            raise ValueError(f'Rejected game in {name}')
    possession_ids=game_manifest.loc[game_manifest.status.eq('POSSESSION_ONLY'),'game_id'].astype(int).tolist()
    for name in ('substitutions','lineup_periods','event_lineups','stints','player_reconstruction','possession_stints','event_stints','possession_coverage'):
        if tables[name].game_id.isin(possession_ids).any():raise ValueError(f'Possession-only game in {name}')
    target.mkdir(parents=True,exist_ok=True)
    manifest=dict(pipeline_version=VERSION,schema_version=SCHEMA_VERSION,created_utc=datetime.now(timezone.utc).isoformat(),format=fmt,
                  scope=scope,competition_id=comp,game_ids=tables['game_manifest'].game_id.astype(int).tolist(),
                  status_counts=dict(Counter(tables['game_manifest'].status)),
                  publication_policy='allow_partial' if allow_partial else 'strict',
                  excluded_game_ids=rejected, possession_only_game_ids=possession_ids, tables={})
    with TemporaryDirectory(dir=target) as tmp:
        stage=Path(tmp)
        for name,frame in tables.items():
            file=stage/f'{name}.{fmt}'
            if fmt=='parquet':
                frame.to_parquet(file,engine='pyarrow',compression='zstd',index=False)
                pd.testing.assert_frame_equal(frame,pd.read_parquet(file,engine='pyarrow'),check_exact=True)
            else:frame.to_csv(file,index=False,encoding='utf-8-sig')
            manifest['tables'][name]={'file':file.name,'rows':len(frame),'bytes':file.stat().st_size,'sha256':sha256(file),'schema':{k:str(v) for k,v in frame.dtypes.items()}}
        (stage/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        # The absence of a manifest indicates an interrupted publication.
        (target/'manifest.json').unlink(missing_ok=True)
        for item in manifest['tables'].values():(stage/item['file']).replace(target/item['file'])
        (stage/'manifest.json').replace(target/'manifest.json')
    return manifest


def run_batch(competition=None,game=None,*,csv_only=False,allow_partial=False,processed_root=PROCESSED_DIR,raw_root=RAW_DIR,output_root=DATA_DIR/'analytics'/'reconstruction'):
    if game is not None and competition is None:raise ValueError('--game requires a competition')
    fmt='csv' if csv_only else 'parquet'
    if not csv_only:
        import pyarrow  # preflight, before rebuilding or writing any snapshot
    keys=discover_games(Path(processed_root),Path(raw_root),competition,game)
    if not keys:raise ValueError('No matching local games')
    groups=defaultdict(list)
    for comp,gid in keys:groups[comp].append(gid)
    root=Path(output_root)/('partial' if allow_partial else '')/fmt
    total=Counter();counts=Counter();errors=0
    for comp,games in groups.items():
        target=root/('competitions' if game is None else 'games')/str(comp)
        if game is not None:target=target/str(game)
        # Mark the attempt before reconstruction, not just before publication.
        target.mkdir(parents=True,exist_ok=True)
        attempt=dict(started_utc=datetime.now(timezone.utc).isoformat(),game_ids=games,status='RUNNING')
        (target/'last_attempt.json').write_text(json.dumps(attempt,indent=2),encoding='utf-8')
        (target/'last_attempt.csv').unlink(missing_ok=True)
        report=None
        try:
            tables=build_snapshot(comp,games,Path(processed_root),Path(raw_root),allow_partial=allow_partial); report=tables['game_manifest']
            total.update(report.status.tolist());counts.update({n:len(tables[n]) for n in ('event_lineups','stints','possessions','possession_stints')})
            report.to_csv(target/'last_attempt.csv',index=False,encoding='utf-8-sig')
            manifest=publish_snapshot(tables,target,fmt,comp,'local competition games' if game is None else 'single local game',allow_partial=allow_partial)
            attempt.update(status='PUBLISHED',manifest_sha256=sha256(target/'manifest.json'))
            label='PARTIAL' if report.status.isin(BLOCKING|{'POSSESSION_ONLY'}).any() else 'OK'
            print(f'[{label}] {comp}: {len(games)} games | {dict(Counter(report.status))} | {sum(t["rows"] for t in manifest["tables"].values())} table rows',flush=True)
        except Exception as exc:
            errors+=1
            attempt.update(status='FAILED',detail=f'{type(exc).__name__}: {exc}')
            print(f'[ERROR] {comp}: {exc}; see {target / "last_attempt.csv"}; no new manifest committed',flush=True)
            if report is None: total['ERROR']+=len(games)
            elif report.status.isin(BLOCKING).any():print(report.loc[report.status.isin(BLOCKING),['game_id','detail']].to_string(index=False),flush=True)
        attempt['finished_utc']=datetime.now(timezone.utc).isoformat()
        (target/'last_attempt.json').write_text(json.dumps(attempt,indent=2),encoding='utf-8')
    print('Games:',sum(total.values()),'| statuses:',dict(total))
    for n,v in counts.items():print(f'{n}: {v}')
    print('Output:',root,'| failed snapshots:',errors)
    return int(errors>0)


def add_arguments(parser):
    parser.add_argument('competition_id',nargs='?',type=int)
    parser.add_argument('--game',type=int,help='Only this game (requires competition)')
    parser.add_argument('--allow-partial',action='store_true',help='Publish per-game exclusions and independent possession-only results in a separate output tree')
    parser.add_argument('--csv-only',action='store_true',help='Diagnostic CSV snapshot, separate from Parquet')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);add_arguments(parser);a=parser.parse_args(argv)
    return run_batch(a.competition_id,a.game,csv_only=a.csv_only,allow_partial=a.allow_partial)


if __name__=='__main__':raise SystemExit(main())
