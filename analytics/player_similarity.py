"""Query comparable player profiles using published 3.8A percentiles (Part 3.8C)."""
import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from .scouting import METRICS

# Equal weights within each profile. Role is a box-score proxy, not tracking-based style.
FEATURES = {
    'role': ('estimated_usg_pct', 'three_point_attempt_rate_pct', 'ft_attempt_rate_pct',
             'estimated_ast_pct', 'estimated_oreb_pct', 'estimated_dreb_pct'),
    'production': ('points_per40', 'ts_pct', 'assists_per40', 'reb_total_per40',
                   'steals_per40', 'blocks_per40', 'tov_pct'),
}
COHORT = ('gender', 'age', 'type', 'discipline', 'official', 'zone', 'category')
PROFILE = ('competition_id', 'player_id', 'first_name', 'last_name', 'position_family',
           'position_exact', 'position_games', 'games_played', 'minutes', 'base_status')
RANK = ('competition_id', 'player_id', 'scope', 'metric', 'status', 'percentile', 'value', 'peer_count')
RESULT = ('rank', 'competition_id', 'player_id', 'first_name', 'last_name', 'position_family',
          'games_played', 'minutes', 'shared_features', 'total_features', 'coverage_pct',
          'distance_pp', 'similarity_score', 'competition_name', 'competition_season')
DETAIL = ('rank', 'competition_id', 'player_id', 'metric', 'target_value', 'candidate_value',
          'target_percentile', 'candidate_percentile', 'absolute_percentile_gap', 'shared')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def compatible(a, b):
    """Strict metadata cohort. No automatic equivalence of levels or continents."""
    if not (a.get('cohort_metadata_complete') is True and b.get('cohort_metadata_complete') is True):
        return False
    return all(isinstance(a.get(k), str) and a[k].strip() and a[k] == b.get(k) for k in COHORT)


def read_bundle(root, comp):
    path = Path(root) / str(comp)
    m = json.loads((path / 'manifest.json').read_text(encoding='utf-8'))
    require(m.get('schema_version') == '1.0' and m.get('analytics_type') == 'scouting_comparison'
            and m.get('competition_id') == comp, 'INVALID_SCOUTING_MANIFEST')
    require(m.get('metric_definitions') and m.get('policy') and m.get('competition_metadata'), 'INCOMPLETE_MANIFEST')
    frames = []
    for name, cols in [('scouting_player_profiles', PROFILE), ('scouting_player_percentiles', RANK)]:
        entry = m['tables'][name]
        require(entry['file'] == name+'.csv', 'INVALID_TABLE_PATH')
        df = pd.read_csv(path / entry['file'], encoding='utf-8-sig', low_memory=False)
        require(len(df) == entry['rows'] and set(cols) <= set(df), 'INVALID_TABLE_SCHEMA:'+name)
        require(not df.empty and df.competition_id.eq(comp).all(), 'COMPETITION_MISMATCH')
        require(df.player_id.notna().all() and df.player_id.gt(0).all() and df.player_id.mod(1).eq(0).all(), 'INVALID_PLAYER_ID')
        frames.append(df)
    a, r = frames
    require(not a.duplicated('player_id').any() and not r.duplicated(['player_id','scope','metric']).any(), 'DUPLICATE_PLAYER_OR_PERCENTILE')
    require(set(r.player_id) == set(a.player_id), 'PLAYER_SET_MISMATCH')
    # All rows for a given scope/metric must exist, even if not eligible.
    rc = r[r.scope.eq('COMPETITION')]
    needed = set().union(*FEATURES.values())
    require(needed <= set(rc.metric) and len(rc[rc.metric.isin(needed)]) == len(a)*len(needed), 'INCOMPLETE_PERCENTILES')
    for k in needed:
        definition = m['metric_definitions'].get(k, {})
        require(definition.get('direction') == METRICS[k][0], 'METRIC_DEFINITION_MISMATCH:'+k)
    elig = rc[rc.status.eq('ELIGIBLE')]
    require(np.isfinite(elig.percentile).all() and elig.percentile.between(0,100).all()
            and np.isfinite(elig.value).all() and elig.peer_count.ge(m['policy']['min_peers']).all(), 'INVALID_ELIGIBLE_PERCENTILE')
    for c in ('games_played','position_games'):
        require(np.isfinite(a[c]).all() and a[c].ge(0).all(), 'INVALID_EXPOSURE:'+c)
    minutes=a.minutes.dropna()
    require(np.isfinite(minutes).all() and minutes.ge(0).all() and a.loc[a.base_status.eq('ELIGIBLE'),'minutes'].notna().all(), 'INVALID_EXPOSURE:minutes')
    require(a.position_games.le(a.games_played).all(), 'INVALID_POSITION_EXPOSURE')
    return m, a, rc


def compare(bundles, target_comp, target_player, mode='role', position='family', top=10, min_coverage=.8):
    """One query, not an all-pairs materialization. Unknown values never become zero."""
    require(mode in FEATURES and position in ('family','exact','any'), 'INVALID_MODE_OR_POSITION')
    require(top >= 1 and .8 <= min_coverage <= 1, 'INVALID_QUERY_POLICY')
    require(target_comp in bundles, 'MISSING_TARGET_COMPETITION')
    tm, ta, tr = bundles[target_comp]
    features = FEATURES[mode]; n = len(features); minimum = int(np.ceil(n*min_coverage))
    target = ta[ta.player_id.eq(target_player)]
    require(len(target)==1, 'TARGET_PLAYER_NOT_FOUND')
    target = target.iloc[0]
    require(target.base_status=='ELIGIBLE', 'TARGET_NOT_ELIGIBLE:'+str(target.base_status))
    col = 'position_'+position
    def position_ok(row, manifest):
        return (position=='any' or (pd.notna(row[col]) and str(row[col]).strip() and
                row.position_games >= manifest['policy']['min_coverage']*row.games_played))
    require(position_ok(target, tm), 'TARGET_POSITION_UNAVAILABLE_USE_ANY_IF_INTENDED')
    def matrices(r):
        valid = r[r.metric.isin(features) & r.status.eq('ELIGIBLE')]
        return (valid.pivot(index='player_id',columns='metric',values='percentile').reindex(columns=features),
                valid.pivot(index='player_id',columns='metric',values='value').reindex(columns=features))
    tp, tv = matrices(tr)
    require(target_player in tp.index, 'TARGET_NO_ELIGIBLE_FEATURES')
    t = tp.loc[target_player].to_numpy(dtype=float)
    require(np.isfinite(t).sum()>=minimum, 'TARGET_LOW_FEATURE_COVERAGE')
    counts = Counter(); candidates = []; values = {}
    for comp, (m,a,r) in sorted(bundles.items()):
        if comp != target_comp:
            require(compatible(tm['competition_metadata'], m['competition_metadata']), f'INCOMPATIBLE_COHORT:{comp}')
            require(m['policy']==tm['policy'] and m['metric_definitions']==tm['metric_definitions'], f'INCOMPATIBLE_SCOUTING_POLICY:{comp}')
        p,v = matrices(r)
        p=p.reindex(a.player_id); v=v.reindex(a.player_id)
        for i,row in enumerate(a.itertuples(index=False)):
            # exclude all observations of the target identity, not just this competition
            if row.player_id==target_player: counts['SAME_PLAYER']+=1; continue
            if row.base_status!='ELIGIBLE': counts['BASE_INELIGIBLE']+=1; continue
            rr = a.iloc[i]
            if not position_ok(rr,m) or (position!='any' and rr[col]!=target[col]):
                counts['POSITION_MISMATCH_OR_UNAVAILABLE']+=1; continue
            x=p.iloc[i].to_numpy(dtype=float); shared=np.isfinite(t)&np.isfinite(x); k=int(shared.sum())
            if k<minimum: counts['LOW_SHARED_FEATURE_COVERAGE']+=1; continue
            # Missing dimensions incur a fixed 50-point gap, not an imputed percentile.
            # Common denominator avoids systematically rewarding missing features.
            d=float(np.sqrt((np.square(t[shared]-x[shared]).sum()+(n-k)*50**2)/n))
            counts['ELIGIBLE']+=1
            candidates.append(dict(competition_id=int(comp),player_id=int(row.player_id),first_name=row.first_name,last_name=row.last_name,
                position_family=row.position_family,games_played=int(row.games_played),minutes=float(row.minutes),shared_features=k,total_features=n,
                coverage_pct=100*k/n,distance_pp=d,similarity_score=100-d,competition_name=m['competition_metadata'].get('name'),
                competition_season=m['competition_metadata'].get('season')))
            values[(comp,row.player_id)]=(x,v.iloc[i].to_numpy(dtype=float))
    candidates.sort(key=lambda r:(r['distance_pp'],-r['shared_features'],r['competition_id'],r['player_id']))
    out=[]; details=[]; target_values=tv.loc[target_player].to_numpy(dtype=float)
    for rank,row in enumerate(candidates[:top],1):
        out.append(dict(rank=rank,**row));x,v=values[(row['competition_id'],row['player_id'])]
        for j,metric in enumerate(features):
            shared=bool(np.isfinite(t[j]) and np.isfinite(x[j]))
            details.append(dict(rank=rank,competition_id=row['competition_id'],player_id=row['player_id'],metric=metric,
                target_value=target_values[j],candidate_value=v[j],target_percentile=t[j],candidate_percentile=x[j],
                absolute_percentile_gap=abs(t[j]-x[j]) if shared else np.nan,shared=shared))
    query=dict(target_competition=target_comp,target_player=target_player,target_name=f'{target.first_name} {target.last_name}',
               target_position=None if pd.isna(target.position_family) else target.position_family,mode=mode,position_filter=position,
               top=top,min_feature_coverage=min_coverage,features=list(features),missing_gap_pp=50,counts=dict(counts),
               candidate_competitions=sorted(bundles),source_manifests={str(c):b[0].get('created_utc') for c,b in bundles.items()},
               source_policy=tm['policy'],cohort=tm['competition_metadata'])
    return pd.DataFrame(out,columns=RESULT),pd.DataFrame(details,columns=DETAIL),query


def run(data,comp,player,extra=(),mode='role',position='family',top=10,min_coverage=.8,all_compatible=False):
    data=Path(data);root=data/'analytics'/'scouting'/'csv'/'competitions'
    bundles={comp:read_bundle(root,comp)};skipped={}
    for c in sorted(set(extra)-{comp}): bundles[c]=read_bundle(root,c)
    if all_compatible:
        for p in sorted(root.iterdir()):
            if not p.is_dir() or not p.name.isdigit() or int(p.name) in bundles:continue
            c=int(p.name)
            try:
                m=json.loads((p/'manifest.json').read_text(encoding='utf-8'))
                if not compatible(bundles[comp][0]['competition_metadata'],m.get('competition_metadata',{})):
                    skipped[str(c)]='INCOMPATIBLE_COHORT';continue
                if m.get('policy')!=bundles[comp][0]['policy'] or m.get('metric_definitions')!=bundles[comp][0]['metric_definitions']:
                    skipped[str(c)]='INCOMPATIBLE_SCOUTING_POLICY';continue
                bundles[c]=read_bundle(root,c)
            except (OSError,ValueError,KeyError,TypeError) as e: skipped[str(c)]=f'{type(e).__name__}: {e}'
    a,b,q=compare(bundles,comp,player,mode,position,top,min_coverage)
    q['skipped_competitions']=skipped
    digest=hashlib.sha256(json.dumps([sorted(bundles),top,min_coverage]).encode()).hexdigest()[:12]
    target=data/'analytics'/'player_similarity'/'csv'/'queries'/f'{comp}_{player}_{mode}_{position}_{digest}'
    target.mkdir(parents=True,exist_ok=True)
    q.update(schema_version='1.0',analytics_type='player_similarity',created_utc=datetime.now(timezone.utc).isoformat(),
             tables={'similar_players':len(a),'similarity_feature_details':len(b)})
    with TemporaryDirectory(dir=target) as tmp:
        stage=Path(tmp)
        a.to_csv(stage/'similar_players.csv',index=False,encoding='utf-8-sig');b.to_csv(stage/'similarity_feature_details.csv',index=False,encoding='utf-8-sig')
        (stage/'manifest.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),encoding='utf-8')
        (target/'manifest.json').unlink(missing_ok=True)
        for f in stage.glob('*.csv'):f.replace(target/f.name)
        (stage/'manifest.json').replace(target/'manifest.json')
    print('Target:',q['target_name'],'| mode:',mode,'| position:',position,'| competitions:',len(bundles))
    print('Candidate status:',q['counts']);print('Skipped competitions:',skipped)
    print(a[['rank','competition_id','player_id','first_name','last_name','shared_features','similarity_score']].to_string(index=False));print('Output:',target)
    return a,b,q


def main():
    from config import DATA_DIR
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('competition_id',type=int);p.add_argument('player_id',type=int)
    p.add_argument('--data-dir',type=Path,default=DATA_DIR);p.add_argument('--competition',type=int,action='append',default=[])
    p.add_argument('--all-compatible',action='store_true');p.add_argument('--mode',choices=FEATURES,default='role')
    p.add_argument('--position',choices=('family','exact','any'),default='family');p.add_argument('--top',type=int,default=10)
    p.add_argument('--min-feature-coverage',type=float,default=.8)
    a=p.parse_args();run(a.data_dir,a.competition_id,a.player_id,a.competition,a.mode,a.position,a.top,a.min_feature_coverage,a.all_compatible)

if __name__=='__main__':main()
