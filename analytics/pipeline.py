"""Offline team analytics CLI. No raw-data or reconstruction modifications."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from config import DATA_DIR
from .team_stats import build_team_tables


def add_arguments(parser):
    parser.add_argument('competition_id',type=int)
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--rapm',action='store_true',help='Possession adjusted plus-minus models')
    group.add_argument('--game-flow',action='store_true',help='Game flow and contextual analytics')
    group.add_argument('--playmaking',action='store_true',help='Assist networks and event statistics')
    group.add_argument('--oncourt',action='store_true',help='Observed on-court player rates')
    group.add_argument('--possession-profiles',action='store_true',help='Possession outcome and duration profiles')
    group.add_argument('--shots',action='store_true',help='Shot profiles and coordinates')
    group.add_argument('--rotation',action='store_true',help='Rotation and clutch statistics')
    group.add_argument('--teams',action='store_true',help='Team statistics (default)')
    group.add_argument('--opponents',action='store_true',help='Opponent and event shooting statistics')
    group.add_argument('--onoff',action='store_true',help='Player on/off statistics')
    group.add_argument('--lineups',action='store_true',help='Lineup statistics')
    group.add_argument('--players',action='store_true',help='Player statistics')
    parser.add_argument('--box-only',action='store_true',help='Skip reconstruction; CSV estimates only')
    parser.add_argument('--csv-only',action='store_true',help='Publish CSV without Parquet')


def run(comp, *, box_only=False, csv_only=False, data_dir=DATA_DIR, players=False, lineups=False, onoff=False, opponents=False, rotation=False, shots=False, possession_profiles=False, oncourt=False, playmaking=False, game_flow=False, rapm=False, source_csv=False):
    data=Path(data_dir)
    if source_csv and (not (lineups or onoff or opponents or rotation or shots or possession_profiles or oncourt or playmaking or game_flow or rapm) or not csv_only):raise ValueError('CSV snapshot source is diagnostic only')
    if sum((players,lineups,onoff,opponents,rotation,shots,possession_profiles,oncourt,playmaking,game_flow,rapm))>1:raise ValueError('Select one analytics engine')
    if not csv_only:
        import pyarrow
    if rapm:
        if box_only:raise ValueError('RAPM requires reconstruction')
        from .rapm import build_rapm_tables
        frames=build_rapm_tables(data,comp,source_csv=source_csv)
    elif game_flow:
        if box_only:raise ValueError('Game flow requires reconstruction')
        from .game_flow import build_game_flow_tables
        frames=build_game_flow_tables(data,comp,source_csv=source_csv)
        if frames['game_flow_events'].empty:raise ValueError('No eligible game flow records; nothing published')
    elif playmaking:
        if box_only:raise ValueError('Playmaking requires reconstruction')
        from .playmaking_stats import build_playmaking_tables
        frames=build_playmaking_tables(data,comp,source_csv=source_csv)
        if frames['playmaking_game_stats'].empty:raise ValueError('No eligible playmaking rows; nothing published')
    elif oncourt:
        if box_only:raise ValueError('On-court rates require reconstruction')
        from .oncourt_rates import build_oncourt_tables
        frames=build_oncourt_tables(data,comp,source_csv=source_csv)
        if frames['oncourt_player_game_stats'].empty:raise ValueError('No eligible on-court player rows; nothing published')
    elif possession_profiles:
        if box_only:raise ValueError('Possession profiles require reconstruction')
        from .possession_profiles import build_possession_profile_tables
        frames=build_possession_profile_tables(data,comp,source_csv=source_csv)
        if frames['possession_profile_events'].empty:raise ValueError('No eligible possession profiles; nothing published')
    elif shots:
        if box_only:raise ValueError('Shot analytics require reconstruction')
        from .shot_stats import build_shot_tables
        frames=build_shot_tables(data,comp,source_csv=source_csv)
        if frames['shot_events'].empty:raise ValueError('No verified shot events; nothing published')
    elif rotation:
        if box_only:raise ValueError('Rotation analytics require reconstruction')
        from .rotation_stats import build_rotation_tables
        frames=build_rotation_tables(data,comp,source_csv=source_csv)
        if frames['rotation_game_stats'].empty and frames['clutch_game_stats'].empty:raise ValueError('No eligible rotation or clutch records; nothing published')
    elif opponents:
        from .opponent_stats import build_opponent_tables
        frames=build_opponent_tables(data,comp,box_only=box_only,source_csv=source_csv)
        if frames['opponent_player_game_stats'].empty and frames['lineup_shooting_game_stats'].empty:raise ValueError('No eligible opponent records; nothing published')
    elif onoff:
        if box_only:raise ValueError('On/off analytics require reconstruction')
        from .onoff_stats import build_onoff_tables
        frames=build_onoff_tables(data,comp,source_csv=source_csv)
        if frames['onoff_game_stats'].empty:raise ValueError('No eligible on/off records; nothing published')
    elif lineups:
        if box_only:raise ValueError('Lineup analytics require reconstruction')
        from .lineup_stats import build_lineup_tables
        frames=build_lineup_tables(data,comp,source_csv=source_csv)
        if frames['lineup_game_stats'].empty:raise ValueError('No eligible lineup records; nothing published')
    elif players:
        from .player_stats import build_player_tables
        frames=build_player_tables(data,comp,box_only=box_only)
        if frames['player_game_stats'].empty:raise ValueError('No eligible player box scores; nothing published')
    else:
        frames=build_team_tables(data,comp,box_only=box_only)
        if frames['team_game_stats'].empty:raise ValueError('No verified team box-score pairs; nothing published')
    target=data/'analytics'/('rapm' if rapm else 'game_flow' if game_flow else 'playmaking' if playmaking else 'oncourt' if oncourt else 'possession_profiles' if possession_profiles else 'shots' if shots else 'rotation' if rotation else 'opponents' if opponents else 'onoff' if onoff else 'lineups' if lineups else 'players' if players else 'teams')/('box_only' if box_only else 'full')/('csv' if csv_only else 'parquet')/'competitions'/str(comp)
    target.mkdir(parents=True,exist_ok=True)
    manifest=dict(schema_version='1.0',competition_id=comp,box_only=box_only,csv_only=csv_only,
                  created_utc=datetime.now(timezone.utc).isoformat(),tables={})
    if rapm:manifest.update(analytics_type='rapm',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    if game_flow:manifest.update(analytics_type='game_flow',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    if playmaking:manifest.update(analytics_type='playmaking',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    if oncourt:manifest.update(analytics_type='oncourt',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    if possession_profiles:manifest.update(analytics_type='possession_profiles',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    if shots:manifest.update(analytics_type='shots',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    if rotation:manifest.update(analytics_type='rotation',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    if opponents:manifest.update(analytics_type='opponents',reconstruction_source='none' if box_only else 'csv_diagnostic' if source_csv else 'parquet')
    if lineups or onoff:manifest.update(analytics_type='onoff' if onoff else 'lineups',reconstruction_source='csv_diagnostic' if source_csv else 'parquet')
    with TemporaryDirectory(dir=target) as tmp:
        stage=Path(tmp)
        for name,df in frames.items():
            df.to_csv(stage/(name+'.csv'),index=False,encoding='utf-8-sig')
            files=[name+'.csv']
            if not csv_only:
                df.to_parquet(stage/(name+'.parquet'),engine='pyarrow',compression='zstd',index=False)
                files.append(name+'.parquet')
            manifest['tables'][name]={'rows':len(df),'files':files}
        (stage/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        (target/'manifest.json').unlink(missing_ok=True)
        for p in stage.iterdir():
            if p.name!='manifest.json':p.replace(target/p.name)
        (stage/'manifest.json').replace(target/'manifest.json')
    for name,df in frames.items():print(f'{name}: {len(df)} rows')
    if rapm:
        q=frames['rapm_quality'];m=frames['rapm_model_summary'].iloc[0];print('RAPM games eligible:',int(q.eligible.sum()),'/',len(q));print('Model possessions:',m.possessions,'| alpha:',m.alpha,'| nested CV RMSE:',m.rapm_nested_cv_rmse_ppp)
    elif game_flow:
        q=frames['game_flow_quality'];print('Game flow eligible:',int(q.event_eligible.sum()),'/',len(q));print('Possession eligible:',int(q.possession_eligible.sum()),'/',len(q));print('Quality:',q.reason.value_counts(dropna=False).to_dict())
    elif playmaking:
        q=frames['playmaking_analytics_quality'];print('Playmaking event eligible:',int(q.event_eligible.sum()),'/',len(q));print('Quality:',q.event_reason.value_counts(dropna=False).to_dict())
    elif oncourt:
        q=frames['oncourt_analytics_quality'];print('On-court event eligible:',int(q.event_eligible.sum()),'/',len(q));print('Possession eligible:',int(q.possession_eligible.sum()),'/',len(q));print('Quality:',q.event_reason.value_counts(dropna=False).to_dict())
    elif possession_profiles:
        q=frames['possession_profile_quality'];print('Possession profile games eligible:',int(q.eligible.sum()),'/',len(q));print('Quality:',q.reason.value_counts(dropna=False).to_dict())
    elif shots:
        q=frames['shot_analytics_quality'];print('Shot team-sides eligible:',int(q.eligible.sum()),'/',len(q));print('Shot quality:',q.reason.value_counts(dropna=False).to_dict())
    elif rotation:
        q=frames['rotation_analytics_quality'];print('Rotation team-sides eligible:',int(q.stint_eligible.sum()),'/',len(q));print('Clutch eligible:',int(q.clutch_eligible.sum()),'/',len(q));print('Clutch reasons:',q.clutch_reason.value_counts(dropna=False).to_dict())
    elif opponents:
        q=frames['opponent_analytics_quality'];print('Opponent box eligible:',int(q.opponent_box_eligible.sum()),'/',len(q))
        print('Event eligible:',int(q.event_eligible.sum()),'/',len(q));print('Event quality:',q.event_reason.value_counts(dropna=False).to_dict())
    elif lineups or onoff:
        q=frames['onoff_analytics_quality' if onoff else 'lineup_analytics_quality'];print('Lineup team-sides eligible:',int(q.stint_eligible.sum()),'/',len(q))
        print('Possession eligibility:',q.possession_reason.value_counts(dropna=False).to_dict())
    elif players:
        q=frames['player_analytics_quality'];print('Player team-sides eligible:',int(q.player_box_eligible.sum()),'/',len(q))
        print('Participation:',frames['player_game_stats'].participation.value_counts().to_dict())
        print('Quality:',q.reason.value_counts().to_dict())
    else:
        q=frames['team_analytics_quality'];print('Box eligible:',int(q.box_eligible.sum()),'/',len(q))
        if 'possession_reason' in q:print('Possession eligibility:',q.possession_reason.value_counts(dropna=False).to_dict())
    print('Output:',target)
    return 0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);add_arguments(parser)
    args=parser.parse_args()
    raise SystemExit(run(args.competition_id,box_only=args.box_only,csv_only=args.csv_only,players=args.players,lineups=args.lineups,onoff=args.onoff,opponents=args.opponents,rotation=args.rotation,shots=args.shots,possession_profiles=args.possession_profiles,oncourt=args.oncourt,playmaking=args.playmaking,game_flow=args.game_flow,rapm=args.rapm))
