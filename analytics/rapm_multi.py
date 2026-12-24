"""Sparse multi-competition RAPM. Extract strict samples once, then temporal experiments.

No reconstruction writes. Holdout results must not be used to select hyperparameters.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.sparse.linalg import lsmr

from .rapm import collect, FACT
from .rapm_inventory import (load_schedule, metadata, dates, inspect, require, read_quality, candidate_ids)
from .loaders import read_csv

GRID = (10., 30., 100., 300., 1000., 3000., 10000.)
WINDOWS = [('1Y', 1, None), ('2Y', 2, None), ('4Y', 4, None),
           ('4Y_DECAY', 4, 365.25), ('ALL', None, None)]
DEFAULT_VALID = '2025-01-01'
DEFAULT_TEST = '2025-11-27'
DEFAULT_END = '2026-12-02'  # exclusive; inventory ends Dec 1
COHORT = {'gender':'Men', 'age':'Senior', 'type':'National Teams',
          'discipline':'Basketball', 'official':'Official'}


def selected_inventory(inv, cohort=COHORT):
    require(not inv.competition_id.duplicated().any(), 'DUPLICATE_INVENTORY_COMPETITION')
    mask = inv.inventory_status.eq('OK') & inv.cohort_metadata_complete.eq(True) & inv.candidate_games.gt(0)
    for k,v in cohort.items():
        mask &= inv[k].eq(v)
    result=inv[mask].sort_values('competition_id')
    require(len(result)>0, 'EMPTY_COHORT')
    return result


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def extract(data, inventory_path, out, *, source_csv=False, cohort=COHORT, competition_ids=None):
    """Publish immutable per-competition files and a manifest last, or nothing.
    source_csv is an explicit diagnostic mode for tests, not production.
    """
    data, inventory_path, out=map(Path,(data,inventory_path,out))
    inv=selected_inventory(pd.read_csv(inventory_path),cohort)
    if competition_ids is not None:
        require(set(competition_ids)<=set(inv.competition_id),'COMPETITION_NOT_IN_COHORT')
        inv=inv[inv.competition_id.isin(competition_ids)]
    require(len(inv)>0 and not out.exists(),'EMPTY_SELECTION_OR_OUTPUT_EXISTS')
    out.parent.mkdir(parents=True,exist_ok=True)
    fmt='csv' if source_csv else 'parquet'
    manifest={'schema_version':'1.0','sample':'SUPPORTED_FULL_TEN_EVENT_CHECKED',
              'format':fmt,'cohort':cohort,'inventory_sha256':sha(inventory_path),
              'created_utc':datetime.now(timezone.utc).isoformat(),'competitions':[]}
    game_ids=set(); report=[]; all_quality=[]; name_rows=[]
    with TemporaryDirectory(dir=out.parent,prefix='rapm_extract_') as tmp:
        root=Path(tmp)/'publish';root.mkdir()
        for row in inv.to_dict('records'):
            comp=int(row['competition_id']);sp=data/'metadata'/str(comp)/'schedule.csv'
            mp=data/'analytics'/'reconstruction'/'partial'/'parquet'/'competitions'/str(comp)/'manifest.json'
            hashes=(sha(sp),sha(mp));s=load_schedule(sp,comp);meta=metadata(s)
            require(meta['cohort_metadata_complete'] and all(meta[k]==v for k,v in cohort.items()),'CURRENT_COHORT_MISMATCH')
            current=inspect(data,comp,source_csv)
            require(current['inventory_status']=='OK' and all(current[k]==row[k] for k in ('snapshot_created_utc','candidate_games','candidate_possessions_upper')), 'INVENTORY_STALE_'+str(comp))
            # Keep all completed VALID-PBP games in quality output, including exclusions.
            mask=s.status_code.isin(('VALID','CLOS')) & s.game_play_by_play_status_code.eq('VALID')
            dates_utc, fallback=dates(s);sd=s.assign(game_date=dates_utc,date_fallback=fallback)
            snapshot=json.loads(mp.read_text(encoding='utf-8'))
            gm,lg,lt,pg=(read_quality(mp.parent,snapshot,comp,k,source_csv) for k in ('game_manifest','lineup_game_quality','lineup_team_quality','possession_game_quality'))
            candidates=candidate_ids(s,gm,lg,lt,pg)
            require(len(candidates)==row['candidate_games'],'CANDIDATE_COUNT_MISMATCH')
            eligible_dates=sd[mask & sd.game_id.isin(candidates) & sd.game_date.notna() & ~sd.date_fallback]
            # Use numeric schedule fields for the existing reference checks.
            numeric=read_csv(sp)
            recs=numeric[numeric.game_id.isin(eligible_dates.game_id)].to_dict('records')
            require(len(recs)==len(eligible_dates),'SCHEDULE_RECORD_COUNT_MISMATCH')
            facts,q,names,members=collect(data,comp,source_csv,schedule_records=recs)
            require(hashes==(sha(sp),sha(mp)),'SOURCE_CHANGED_DURING_EXTRACTION')
            require(len(q)==len(recs),'QUALITY_COUNT_MISMATCH')
            if q.empty:q=pd.DataFrame(columns=['competition_id','game_id','eligible','reason','model_possessions'])
            if not q.empty:
                q=q.merge(eligible_dates[['game_id','game_date']],on='game_id',validate='one_to_one')
            excluded=sd[mask & ~sd.game_id.isin(eligible_dates.game_id)]
            if len(excluded):
                q=pd.concat([q,excluded[['game_id','game_date']].assign(competition_id=comp,eligible=False,reason=np.where(excluded.game_id.isin(candidates),'NO_VERIFIED_UTC_DATE','INVENTORY_SCREEN_EXCLUDED'),model_possessions=0)],ignore_index=True)
            facts=facts.merge(eligible_dates[['game_id','game_date']],on='game_id',validate='many_to_one')
            require(not facts.duplicated(['game_id','possession_id']).any(),'DUPLICATE_POSSESSION')
            gids=set(facts.game_id)
            require(not gids & game_ids,'DUPLICATE_GAME_ACROSS_COMPETITIONS')
            game_ids.update(gids)
            if len(facts):
                require(set(q.loc[q.eligible,'game_id'])==gids,'QUALITY_GAME_MISMATCH')
            require(len(facts)<=row['candidate_possessions_upper'],'CANDIDATE_UPPER_BOUND_EXCEEDED')
            file=f'{comp}.{fmt}';path=root/file
            if source_csv:facts.to_csv(path,index=False)
            else:facts.to_parquet(path,index=False,engine='pyarrow',compression='snappy')
            manifest['competitions'].append(dict(competition_id=comp,file=file,rows=len(facts),sha256=sha(path),schedule_sha256=hashes[0],snapshot_manifest_sha256=hashes[1]))
            all_quality.append(q)
            name_rows.extend(dict(competition_id=comp,player_id=k,first_name=v[0],last_name=v[1],team_codes=json.dumps(sorted(members[k]))) for k,v in names.items())
            report.append(dict(competition_id=comp,name=row['name'],candidate_games=int(row['candidate_games']),candidate_possessions_upper=int(row['candidate_possessions_upper']),model_games=len(gids),model_possessions=len(facts)))
            print(f'[{len(report)}/{len(inv)}] {comp}: {len(gids)} games | {len(facts)} possessions',flush=True)
        require(bool(game_ids),'NO_MODEL_GAMES')
        for name,frame in [('cohort_coverage',pd.DataFrame(report)),('game_quality',pd.concat(all_quality,ignore_index=True)),('player_names',pd.DataFrame(name_rows))]:
            frame.to_csv(root/(name+'.csv'),index=False,encoding='utf-8-sig')
        manifest['games']=len(game_ids);manifest['possessions']=sum(r['model_possessions'] for r in report)
        (root/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        root.rename(out)
    print('Output:',out,'| games:',manifest['games'],'| possessions:',manifest['possessions'])
    return manifest


def read_sample(root):
    root=Path(root);m=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    require(m['schema_version']=='1.0' and m['sample']=='SUPPORTED_FULL_TEN_EVENT_CHECKED' and m['format'] in ('csv','parquet'),'INVALID_SAMPLE_MANIFEST')
    frames=[]
    for r in m['competitions']:
        path=root/r['file'];require(path.name==f"{r['competition_id']}.{m['format']}" and sha(path)==r['sha256'],'SAMPLE_FILE_IDENTITY')
        f=pd.read_csv(path) if m['format']=='csv' else pd.read_parquet(path,engine='pyarrow')
        require(len(f)==r['rows'] and f.competition_id.eq(r['competition_id']).all(),'SAMPLE_FILE_ROWS')
        if len(f):frames.append(f)
    f=pd.concat(frames,ignore_index=True);require(len(f)==m['possessions'] and f.game_id.nunique()==m['games'],'SAMPLE_TOTAL_MISMATCH')
    return f,m


def checked_facts(f):
    require(set(FACT+['game_date'])<=set(f),'MISSING_FACT_COLUMNS')
    require(not f.empty and not f.duplicated(['game_id','possession_id']).any(),'EMPTY_OR_DUPLICATE_SAMPLE')
    f=f.copy(); f['game_date']=pd.to_datetime(f.game_date,format='%Y-%m-%d',errors='raise')
    require(f.game_date.notna().all() and f.game_id.notna().all() and f.competition_id.notna().all(),'MISSING_GAME_ID_OR_DATE')
    require(f.groupby('game_id').game_date.nunique().eq(1).all() and f.groupby('game_id').competition_id.nunique().eq(1).all(),'GAME_DATE_OR_COMPETITION_CONFLICT')
    y=f.points.to_numpy(dtype=float);require(np.isfinite(y).all() and (y>=0).all() and (y==np.floor(y)).all(),'INVALID_POINTS')
    return f.reset_index(drop=True)


def design_sparse(f, team=False):
    """One intercept, +1 offense, -1 defense; vocabulary carries no outcomes."""
    if team:
        off=[(int(x),) for x in f.offense_organisation_id];deff=[(int(x),) for x in f.defense_organisation_id];k=1
    else:
        off=f.offense_players.map(json.loads).tolist();deff=f.defense_players.map(json.loads).tolist();k=5
    require(all(len(a)==len(b)==k and len(set(a+b))==2*k and all(type(x)==int and x>0 for x in a+b) for a,b in zip(off,deff)),'INVALID_SPARSE_DESIGN')
    ids=np.unique(np.asarray(off+deff,dtype=np.int64));p=len(ids)
    oi=np.searchsorted(ids,np.asarray(off,dtype=np.int64));di=np.searchsorted(ids,np.asarray(deff,dtype=np.int64))
    cols=np.column_stack([np.zeros(len(f),dtype=np.int64),oi+1,di+1+p]).ravel()
    values=np.tile(np.r_[1.,np.ones(k),-np.ones(k)],len(f));ptr=np.arange(0,len(values)+1,2*k+1)
    X=sparse.csr_matrix((values,cols,ptr),shape=(len(f),2*p+1))
    return X,ids


def fit_sparse(X,y,alpha,w=None):
    require(len(y)>0 and X.shape[0]==len(y) and np.isfinite(alpha) and alpha>0,'INVALID_RIDGE_SAMPLE')
    if w is None:w=np.ones(len(y))
    w=np.asarray(w,dtype=float);require(len(w)==len(y) and np.isfinite(w).all() and (w>0).all(),'INVALID_WEIGHTS')
    sw=np.sqrt(w); A=X.multiply(sw[:,None]).tocsr()
    # Augment with penalty rows; leave intercept unpenalized.
    pen=sparse.diags(np.r_[0.,np.full(X.shape[1]-1,np.sqrt(alpha))],format='csr')
    result=lsmr(sparse.vstack([A,pen],format='csr'),np.r_[y*sw,np.zeros(X.shape[1])],atol=1e-9,btol=1e-9,maxiter=3000)
    require(result[1] in (0,1,2,4,5) and np.isfinite(result[0]).all(),'SPARSE_SOLVER_NOT_CONVERGED')
    return result[0]


def train_mask(f,anchor,years):
    anchor=pd.Timestamp(anchor);m=f.game_date.lt(anchor)
    if years is not None:m &= f.game_date.ge(anchor-pd.DateOffset(years=years))
    return m.to_numpy()


def time_weights(f,mask,anchor,half_life):
    if half_life is None:return np.ones(int(mask.sum()))
    age=(pd.Timestamp(anchor)-f.loc[mask,'game_date']).dt.days.to_numpy()
    require((age>0).all() and half_life>0,'INVALID_DECAY')
    return np.exp2(-age/half_life)


def rmse(y,pred):return float(np.sqrt(np.mean((y-pred)**2)))


def temporal_experiments(f, *, valid_start=DEFAULT_VALID,test_start=DEFAULT_TEST,end=DEFAULT_END,grid=GRID,windows=WINDOWS,eb_baseline=True):
    """Tune exclusively before holdout; compare all windows on identical test rows.
    Each window's validation fit ends at valid_start; test fit ends at test_start.
    Selection across windows is based on validation RMSE only.
    """
    f=checked_facts(f);v,t,e=map(pd.Timestamp,(valid_start,test_start,end));require(v<t<e,'INVALID_TIME_SPLIT')
    f=f[f.game_date.lt(e)].reset_index(drop=True)
    val=(f.game_date.ge(v)&f.game_date.lt(t)).to_numpy();test=(f.game_date.ge(t)&f.game_date.lt(e)).to_numpy()
    require(val.any() and test.any(),'EMPTY_VALIDATION_OR_TEST')
    X,ids=design_sparse(f);T,tids=design_sparse(f,team=True);y=f.points.to_numpy(float)
    tuning=[];results=[];ratings=[];game_predictions=[]
    chosen={}
    def evaluate(name,model,M,identity,train,a,w,validation_rmse,selected=False):
        coef=fit_sparse(M[train],y[train],a,w) if model!='MEAN' else None
        pred=M[test]@coef if coef is not None else np.full(test.sum(),np.average(y[train],weights=w))
        # Unseen player/team-role exposures are prior-zero predictions, not fitted ratings.
        observed=np.asarray(abs(M[train]).sum(axis=0)).ravel()>0
        unseen=np.asarray(abs(M[test][:,~observed]).sum(axis=1)).ravel()>0 if model!='MEAN' else np.zeros(test.sum(),dtype=bool)
        result=dict(window=name,model=model,alpha=a,validation_rmse_ppp=validation_rmse,selected_by_validation=selected,
                    train_games=f.loc[train,'game_id'].nunique(),train_possessions=int(train.sum()),weighted_train_possessions=float(w.sum()),effective_weighted_possessions=float(w.sum()**2/(w@w)),train_first_date=f.loc[train,'game_date'].min().date().isoformat(),train_last_date=f.loc[train,'game_date'].max().date().isoformat(),
                    test_games=f.loc[test,'game_id'].nunique(),test_possessions=int(test.sum()),test_rmse_ppp=rmse(y[test],pred),
                    test_mae_ppp=float(np.mean(abs(y[test]-pred))),test_known_possessions=int((~unseen).sum()),
                    test_known_rmse_ppp=rmse(y[test][~unseen],pred[~unseen]) if (~unseen).any() else np.nan)
        results.append(result)
        g=f.loc[test,['competition_id','game_id','game_date','offense_team_side']].copy();g['actual_points']=y[test];g['predicted_points']=pred;g['squared_error']=(y[test]-pred)**2;g['known']=~unseen
        g=g.groupby(['competition_id','game_id','game_date','offense_team_side'],as_index=False).agg(test_possessions=('actual_points','size'),actual_points=('actual_points','sum'),predicted_points=('predicted_points','sum'),sse=('squared_error','sum'),known_possessions=('known','sum'));g['window']=name;g['model']=model;game_predictions.append(g)
        margins=g.pivot(index='game_id',columns='offense_team_side',values=['actual_points','predicted_points'])
        if set(g.offense_team_side)=={'A','B'}:
            actual=margins[('actual_points','A')]-margins[('actual_points','B')];predicted=margins[('predicted_points','A')]-margins[('predicted_points','B')];ok=actual.notna()&predicted.notna()
            result['test_sample_margin_games']=int(ok.sum());result['test_sample_margin_rmse']=rmse(actual[ok].to_numpy(),predicted[ok].to_numpy()) if ok.any() else np.nan
        if model=='RAPM':
            p=len(identity);exposure=np.asarray(abs(M[train]).sum(axis=0)).ravel().astype(int);o=exposure[1:p+1];d=exposure[p+1:]
            rr=pd.DataFrame(dict(player_id=identity,off_possessions=o,def_possessions=d,rapm_off=np.where(o>0,100*coef[1:p+1],np.nan),rapm_def=np.where(d>0,100*coef[p+1:],np.nan)))
            rr['rapm_net']=rr.rapm_off+rr.rapm_def;rr=rr[(o+d)>0].copy();rr['window']=name;rr['alpha']=a;rr['intercept_pp100']=100*coef[0];rr['sample_flag']=np.where((rr.off_possessions>=100)&(rr.def_possessions>=100),'EXPOSURE_HEURISTIC','LOW_EXPOSURE');ratings.append(rr)
    for name,years,half in windows:
        tr=train_mask(f,v,years);final=train_mask(f,t,years)
        require(f.loc[tr,'game_id'].nunique()>=5 and f.loc[final,'game_id'].nunique()>=5,'INSUFFICIENT_TRAIN_GAMES_'+name)
        w=time_weights(f,tr,v,half)
        print(f'Validation {name}: {tr.sum()} train / {val.sum()} validation possessions',flush=True)
        for model,M,identity in [('RAPM',X,ids),('TEAM_RIDGE',T,tids)]:
            scores=[]
            for alpha in grid:
                pred=M[val]@fit_sparse(M[tr],y[tr],alpha,w);score=rmse(y[val],pred);scores.append((score,-alpha,alpha))
                tuning.append(dict(window=name,model=model,alpha=alpha,train_games=f.loc[tr,'game_id'].nunique(),train_possessions=int(tr.sum()),validation_games=f.loc[val,'game_id'].nunique(),validation_possessions=int(val.sum()),validation_rmse_ppp=score))
            best=min(scores);chosen[name,model]=(best[0],best[2],final,half,M,identity)
    # Select both model families without looking at the holdout.
    winners={model:min((z[0],name) for (name,m),z in chosen.items() if m==model)[1] for model in ('RAPM','TEAM_RIDGE')}
    for (name,model),(score,a,tr,half,M,identity) in chosen.items():
        print(f'Holdout {name} {model}: alpha={a}',flush=True)
        evaluate(name,model,M,identity,tr,a,time_weights(f,tr,t,half),score,name==winners[model])
    tr=train_mask(f,t,None);prior=train_mask(f,v,None)
    evaluate('ALL','MEAN',X,ids,tr,0.,np.ones(tr.sum()),rmse(y[val],np.full(val.sum(),y[prior].mean())))
    if eb_baseline and t>pd.Timestamp('2025-09-14'):
        tr=(f.competition_id.eq(208853)&f.game_date.lt(t)).to_numpy()
        if tr.any():
            # Fixed alpha from 3.7A, entirely pre-holdout. Not compared in validation selection.
            evaluate('EUROBASKET_2025','RAPM',X,ids,tr,1000.,np.ones(tr.sum()),np.nan)
    return {'temporal_alpha_validation':pd.DataFrame(tuning),'temporal_test_metrics':pd.DataFrame(results),'temporal_player_ratings':pd.concat(ratings,ignore_index=True),'temporal_game_predictions':pd.concat(game_predictions,ignore_index=True)}


def run_fit(sample,out,valid_start,test_start,end):
    sample,out=Path(sample),Path(out);require(not out.exists(),'OUTPUT_EXISTS')
    f,m=read_sample(sample);tables=temporal_experiments(f,valid_start=valid_start,test_start=test_start,end=end)
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out.parent,prefix='rapm_fit_') as tmp:
        root=Path(tmp)/'publish';root.mkdir()
        for k,df in tables.items():df.to_csv(root/(k+'.csv'),index=False,encoding='utf-8-sig')
        (root/'manifest.json').write_text(json.dumps(dict(schema_version='1.0',sample_manifest_sha256=sha(sample/'manifest.json'),cohort=m['cohort'],validation_start=valid_start,test_start=test_start,end_exclusive=end,grid=GRID,windows=WINDOWS,selection='VALIDATION_ONLY',rows={k:len(df) for k,df in tables.items()}),indent=2),encoding='utf-8')
        root.rename(out)
    print(tables['temporal_test_metrics'].to_string(index=False));print('Output:',out)


def main():
    from config import DATA_DIR
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    ex=sub.add_parser('extract');ex.add_argument('--inventory',type=Path,required=True);ex.add_argument('--data-dir',type=Path,default=DATA_DIR);ex.add_argument('--output',type=Path,required=True);ex.add_argument('--competition',type=int,action='append');ex.add_argument('--source-csv',action='store_true')
    fit=sub.add_parser('fit');fit.add_argument('--sample',type=Path,required=True);fit.add_argument('--output',type=Path,required=True);fit.add_argument('--validation-start',default=DEFAULT_VALID);fit.add_argument('--test-start',default=DEFAULT_TEST);fit.add_argument('--end',default=DEFAULT_END)
    a=p.parse_args()
    if a.command=='extract':extract(a.data_dir,a.inventory,a.output,source_csv=a.source_csv,competition_ids=a.competition)
    else:run_fit(a.sample,a.output,a.validation_start,a.test_start,a.end)

if __name__=='__main__':main()
