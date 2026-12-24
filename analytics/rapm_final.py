"""Frozen temporal diagnostics and post-evaluation multi-competition RAPM refit.

Does not select anything using test outcomes or mutate prior experiments.
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from scipy.sparse.csgraph import connected_components

from .rapm_multi import (read_sample, checked_facts, design_sparse, fit_sparse,
                         train_mask, time_weights, rmse, sha, require, WINDOWS)


def frozen_choices(tuning, metrics):
    """Recover window and alpha from validation only, check recorded selections."""
    required={'window','model','alpha','validation_rmse_ppp'}
    require(required<=set(tuning) and required|{'selected_by_validation'}<=set(metrics),'MISSING_EXPERIMENT_COLUMNS')
    require(not tuning.duplicated(['window','model','alpha']).any(),'DUPLICATE_VALIDATION')
    require(np.isfinite(tuning.alpha).all() and (tuning.alpha>0).all() and np.isfinite(tuning.validation_rmse_ppp).all(),'INVALID_VALIDATION')
    choices={}
    winners={}
    for model in ('RAPM','TEAM_RIDGE'):
        part=tuning[tuning.model.eq(model)]
        require(len(part)>0,'MISSING_MODEL_VALIDATION')
        for name,g in part.groupby('window'):
            row=g.sort_values(['validation_rmse_ppp','alpha'],ascending=[True,False]).iloc[0]
            choices[name,model]=(float(row.validation_rmse_ppp),float(row.alpha))
        winners[model]=min((v[0],k[0]) for k,v in choices.items() if k[1]==model)[1]
        recorded=metrics[(metrics.model==model)&(metrics.selected_by_validation==True)]
        require(len(recorded)==1 and recorded.iloc[0].window==winners[model] and recorded.iloc[0].alpha==choices[winners[model],model][1],'VALIDATION_SELECTION_MISMATCH')
    return choices,winners


def exposure(X,mask):
    return np.asarray(abs(X[mask]).sum(axis=0)).ravel()


def known_count(X,tr,te):
    observed=exposure(X,tr)>0
    return np.asarray(abs(X[te][:,~observed]).sum(axis=1)).ravel()


def game_bootstrap_deltas(y, p, q, games, seed=2026, repeats=1000):
    """Paired game cluster bootstrap for fixed holdout predictions, not tuning."""
    require(repeats>=2 and len(y)==len(p)==len(q)==len(games) and len(y)>0,'INVALID_BOOTSTRAP')
    ids,inv=np.unique(games,return_inverse=True)
    n=np.bincount(inv);a=np.bincount(inv,weights=(y-p)**2);b=np.bincount(inv,weights=(y-q)**2)
    rng=np.random.default_rng(seed);draw=[]
    for _ in range(repeats):
        ix=rng.integers(0,len(ids),size=len(ids));den=n[ix].sum()
        draw.append(np.sqrt(a[ix].sum()/den)-np.sqrt(b[ix].sum()/den))
    lo,hi=np.quantile(draw,[.025,.975]) if len(ids)>1 else (np.nan,np.nan)
    return rmse(y,p)-rmse(y,q),float(lo),float(hi)


def diagnostics(f, X, T, y, choices, winners, windows, test_start, end, repeats=1000, seed=2026):
    """Compare only validation-selected models on identical holdout rows."""
    t,e=map(pd.Timestamp,(test_start,end));te=(f.game_date.ge(t)&f.game_date.lt(e)).to_numpy()
    require(te.any(),'EMPTY_TEST')
    preds={};unknown={}
    for model,M in [('RAPM',X),('TEAM_RIDGE',T)]:
        name=winners[model];years,half=windows[name];tr=train_mask(f,t,years)
        coef=fit_sparse(M[tr],y[tr],choices[name,model][1],time_weights(f,tr,t,half))
        preds[model]=M[te]@coef;unknown[model]=known_count(M,tr,te)
    tr=train_mask(f,t,None);preds['MEAN']=np.full(te.sum(),y[tr].mean())
    yt=y[te];games=f.loc[te,'game_id'].to_numpy();rows=[]
    both=(unknown['RAPM']==0)&(unknown['TEAM_RIDGE']==0)
    groups={'ALL':np.ones(te.sum(),dtype=bool),'BOTH_FULLY_KNOWN':both,
            'RAPM_FULLY_KNOWN':unknown['RAPM']==0,
            'TEAM_FULLY_KNOWN':unknown['TEAM_RIDGE']==0,
            'RAPM_1_2_UNKNOWN':(unknown['RAPM']>=1)&(unknown['RAPM']<=2),
            'RAPM_3_5_UNKNOWN':(unknown['RAPM']>=3)&(unknown['RAPM']<=5),
            'RAPM_6_10_UNKNOWN':unknown['RAPM']>=6}
    for name,m in groups.items():
        n=int(m.sum());row=dict(subset=name,possessions=n,games=int(len(np.unique(games[m]))),coverage_pct=100*n/len(yt))
        for model,p in preds.items():row[model.lower()+'_rmse']=rmse(yt[m],p[m]) if n else np.nan
        if n:
            d,lo,hi=game_bootstrap_deltas(yt[m],preds['RAPM'][m],preds['TEAM_RIDGE'][m],games[m],repeats=repeats,seed=seed)
            row.update(rapm_minus_team_rmse=d,delta_p025=lo,delta_p975=hi)
        rows.append(row)
    return pd.DataFrame(rows)


def learning_curve(f,X,T,y,choices,valid_start,test_start,*,seed=2026,repeats=3):
    """Nested random whole-game subsets, fixed ALL alpha, same pretest validation.

    Exploratory volume diagnostic only: alpha was tuned on this validation set.
    No holdout outcomes or post-validation selections enter the curve.
    """
    v,t=map(pd.Timestamp,(valid_start,test_start));train=f.game_date.lt(v).to_numpy();val=(f.game_date.ge(v)&f.game_date.lt(t)).to_numpy()
    ids=np.unique(f.loc[train,'game_id']);require(len(ids)>=5 and val.any(),'INSUFFICIENT_CURVE_DATA')
    rng=np.random.default_rng(seed);rows=[];g=f.game_id.to_numpy()
    for r in range(repeats):
        order=rng.permutation(ids)
        for frac in (.25,.5,.75,1.):
            if frac==1. and r>0:continue
            n=max(1,int(np.ceil(frac*len(ids))));tr=train&np.isin(g,order[:n]);
            for model,M in [('RAPM',X),('TEAM_RIDGE',T)]:
                a=choices['ALL',model][1];pred=M[val]@fit_sparse(M[tr],y[tr],a)
                rows.append(dict(model=model,fraction=frac,repeat=r+1,alpha=a,train_games=n,train_possessions=int(tr.sum()),validation_possessions=int(val.sum()),validation_rmse=rmse(y[val],pred),validation_known_possessions=int((known_count(M,tr,val)==0).sum())))
    return pd.DataFrame(rows)


def refit_one(f,X,ids,y,anchor,window,years,half,alpha,*,repeats=0,seed=2026):
    tr=train_mask(f,anchor,years);require(f.loc[tr,'game_id'].nunique()>=5,'INSUFFICIENT_FINAL_GAMES')
    M=X[tr];z=y[tr];w=time_weights(f,tr,anchor,half);p=len(ids)
    coef=fit_sparse(M,z,alpha,w);obs=np.asarray(abs(M).sum(axis=0)).ravel();o=obs[1:p+1];d=obs[p+1:]
    seen=(o+d)>0
    # Undirected co-appearance graph: useful coverage diagnostic, not identifiability proof.
    B=(M[:,1:p+1]-M[:,p+1:])[:,seen].tocsr();_,labels=connected_components(B.T@B,directed=False)
    component=np.full(p,-1);component[seen]=labels;counts=np.bincount(labels)
    games,gi=np.unique(f.loc[tr,'game_id'],return_inverse=True)
    presence=B.copy();presence.data[:]=1
    # Unique games per player, sparse aggregation.
    from scipy import sparse
    G=sparse.csr_matrix((np.ones(len(gi)),(gi,np.arange(len(gi)))),shape=(len(games),len(gi)))
    player_games=np.asarray(((G@presence)>0).sum(axis=0)).ravel()
    rr=pd.DataFrame(dict(player_id=ids[seen],off_possessions=o[seen].astype(int),def_possessions=d[seen].astype(int),games=player_games.astype(int),component_id=labels,component_players=counts[labels],rapm_off=np.where(o[seen]>0,100*coef[1:p+1][seen],np.nan),rapm_def=np.where(d[seen]>0,100*coef[p+1:][seen],np.nan)))
    rr['rapm_net']=rr.rapm_off+rr.rapm_def;rr['window']=window;rr['alpha']=alpha;rr['as_of_exclusive']=pd.Timestamp(anchor).date().isoformat();rr['sample_flag']=np.where((rr.off_possessions>=100)&(rr.def_possessions>=100),'EXPOSURE_HEURISTIC','LOW_EXPOSURE')
    if repeats:
        require(repeats>=2,'INSUFFICIENT_BOOTSTRAPS');rng=np.random.default_rng(seed);draws=[]
        for b in range(repeats):
            mult=np.bincount(rng.integers(0,len(games),size=len(games)),minlength=len(games))[gi];keep=mult>0
            beta=fit_sparse(M[keep],z[keep],alpha,w[keep]*mult[keep]);ex=np.asarray(abs(M[keep]).sum(axis=0)).ravel();off=np.where(ex[1:p+1][seen]>0,100*beta[1:p+1][seen],np.nan);deff=np.where(ex[p+1:][seen]>0,100*beta[p+1:][seen],np.nan);draws.append(np.stack([off,deff,off+deff]))
            if (b+1)%10==0 or b+1==repeats:print(f'Bootstrap {window}: {b+1}/{repeats}',flush=True)
        a=np.asarray(draws);support=np.isfinite(a).sum(axis=0)
        for i,k in enumerate(('off','def','net')):
            rr[f'bootstrap_{k}_coverage']=support[i]/repeats
            lo=np.full(len(rr),np.nan);hi=lo.copy()
            for j in np.flatnonzero(support[i]>=np.ceil(.9*repeats)):
                lo[j],hi[j]=np.nanquantile(a[:,i,j],[.025,.975])
            rr[f'bootstrap_{k}_p025']=lo;rr[f'bootstrap_{k}_p975']=hi
    info=dict(window=window,alpha=alpha,train_games=len(games),train_possessions=int(tr.sum()),train_first_date=f.loc[tr,'game_date'].min().date().isoformat(),train_last_date=f.loc[tr,'game_date'].max().date().isoformat(),players=int(seen.sum()),components=len(counts),largest_component_players=int(counts.max()),intercept_pp100=100*coef[0],bootstrap_repeats=repeats,weighted_train_possessions=float(w.sum()),effective_weighted_possessions=float(w.sum()**2/(w@w)))
    return rr,info


def run(sample,experiment,out,*,bootstrap=100,seed=2026):
    sample,experiment,out=map(Path,(sample,experiment,out));require(not out.exists(),'OUTPUT_EXISTS')
    m=json.loads((experiment/'manifest.json').read_text(encoding='utf-8'));require(m['schema_version']=='1.0' and m['selection']=='VALIDATION_ONLY' and m['sample_manifest_sha256']==sha(sample/'manifest.json'),'EXPERIMENT_SAMPLE_MISMATCH')
    tuning=pd.read_csv(experiment/'temporal_alpha_validation.csv');metrics=pd.read_csv(experiment/'temporal_test_metrics.csv');choices,winners=frozen_choices(tuning,metrics)
    windows={name:(years,half) for name,years,half in m['windows']};require(set(windows)=={name for name,_,_ in WINDOWS},'UNEXPECTED_WINDOWS')
    f,sm=read_sample(sample);require(m['cohort']==sm['cohort'],'COHORT_MISMATCH');f=checked_facts(f);anchor=m['end_exclusive'];f=f[f.game_date.lt(pd.Timestamp(anchor))].reset_index(drop=True)
    X,ids=design_sparse(f);T,_=design_sparse(f,team=True);y=f.points.to_numpy(float)
    diag=diagnostics(f,X,T,y,choices,winners,windows,m['test_start'],anchor,seed=seed)
    print(diag.to_string(index=False),flush=True)
    curve=learning_curve(f,X,T,y,choices,m['validation_start'],m['test_start'],seed=seed)
    print('Validation learning curve complete',flush=True)
    frames=[];infos=[];primary=winners['RAPM']
    for name in dict.fromkeys([primary,'4Y','4Y_DECAY','ALL']):
        years,half=windows[name];rr,info=refit_one(f,X,ids,y,anchor,name,years,half,choices[name,'RAPM'][1],repeats=bootstrap if name==primary else 0,seed=seed)
        rr['selected_by_validation']=name==primary;info['selected_by_validation']=name==primary;frames.append(rr);infos.append(info);print('Final refit:',name,info['train_games'],'games |',info['train_possessions'],'possessions',flush=True)
    tables={'holdout_common_sample_diagnostics':diag,'validation_learning_curve':curve,'final_player_ratings':pd.concat(frames,ignore_index=True),'final_model_summary':pd.DataFrame(infos)}
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out.parent,prefix='rapm_final_') as tmp:
        root=Path(tmp)/'publish';root.mkdir()
        for k,df in tables.items():df.to_csv(root/(k+'.csv'),index=False,encoding='utf-8-sig')
        (root/'manifest.json').write_text(json.dumps(dict(schema_version='1.0',sample_manifest_sha256=sha(sample/'manifest.json'),experiment_manifest_sha256=sha(experiment/'manifest.json'),cohort=sm['cohort'],as_of_exclusive=anchor,primary_window=primary,bootstrap_repeats=bootstrap,seed=seed,selection='FROZEN_VALIDATION_ONLY',rows={k:len(df) for k,df in tables.items()}),indent=2),encoding='utf-8');root.rename(out)
    print('Output:',out)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--sample',required=True,type=Path);p.add_argument('--experiment',required=True,type=Path);p.add_argument('--output',required=True,type=Path);p.add_argument('--bootstrap',type=int,default=100);p.add_argument('--seed',type=int,default=2026);a=p.parse_args();require(a.bootstrap>=2,'INSUFFICIENT_BOOTSTRAPS');run(a.sample,a.experiment,a.output,bootstrap=a.bootstrap,seed=a.seed)

if __name__=='__main__':main()
