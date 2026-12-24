"""Read current processed game CSVs and the explicit partial snapshot."""
from pathlib import Path
import json
import pandas as pd

SIDES = ('A','B')
STATS = ('points fg_made fg_attempted fg2_made fg2_attempted fg3_made fg3_attempted '
         'ft_made ft_attempted reb_offensive reb_defensive reb_total assists steals blocks '
         'blocks_received turnovers fouls fouls_drawn team_reb_offensive team_reb_defensive '
         'team_reb_total team_turnovers team_fouls paint_fg_made paint_fg_attempted '
         'fast_break_points points_off_turnovers bench_points points_in_paint second_chance_points').split()
TABLES = ('game_manifest','possessions','possession_quality','possession_game_quality','event_possessions')


def read_csv(path):
    return pd.read_csv(path, encoding='utf-8-sig')


def read_game_table(path, name, comp, game):
    file = path / (name+'.csv')
    if not file.exists():
        return pd.DataFrame()
    df = read_csv(file)
    if not df.empty:
        for k,v in [('game_id',game),('competition_id',comp)]:
            if k not in df or not df[k].eq(v).fillna(False).all():
                raise ValueError(f'{name}: {k} mismatch')
    return df


def load_snapshot(data, comp):
    root = data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)
    file = root/'manifest.json'
    if not file.exists():
        if root.exists():
            raise ValueError('Snapshot directory exists without published manifest')
        return None
    info = json.loads(file.read_text(encoding='utf-8'))
    if info.get('competition_id') != comp or info.get('schema_version') != '1.0':
        raise ValueError('Unexpected reconstruction snapshot identity/schema')
    frames={}
    for name in TABLES:
        meta=info['tables'].get(name)
        if not meta or meta['file'] != name+'.parquet':
            raise ValueError(f'Missing snapshot table: {name}')
        df=pd.read_parquet(root/meta['file'],engine='pyarrow')
        if len(df)!=meta['rows'] or not df.competition_id.eq(comp).fillna(False).all():
            raise ValueError(f'Snapshot table count/identity mismatch: {name}')
        frames[name]={int(k):g for k,g in df.groupby('game_id')}
    if set(frames['game_manifest']) != set(info['game_ids']):
        raise ValueError('Snapshot game list mismatch')
    return frames


def schedule_games(data, comp):
    path=data/'metadata'/str(comp)/'schedule.csv'
    if not path.exists():
        raise ValueError('Missing competition schedule: '+str(path))
    df=read_csv(path)
    if df.game_id.isna().any() or df.game_id.duplicated().any():
        raise ValueError('Invalid schedule game identity')
    return df[df.status_code.isin(('VALID', 'CLOS'))].sort_values('game_id')
