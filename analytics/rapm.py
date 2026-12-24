"""Possession-level split adjusted plus-minus; grouped validation and stability."""
from collections import defaultdict, Counter
from pathlib import Path
import json
import numpy as np
import pandas as pd
from .lineup_stats import SIDES, require, game_data, load_lineup_snapshot, common_lineup, label
from .opponent_stats import EVENT_TABLES, load_events, validate_events
from .possession_profiles import validate_ledger
from .quality import integer, validate_box, validate_periods
from .loaders import schedule_games, read_game_table

GRID=(1.,10.,30.,100.,300.,1000.,3000.,10000.)
SEED=2026
FACT=['competition_id','game_id','period_number','possession_id','offense_team_side','offense_organisation_id','defense_organisation_id','offense_players','defense_players','points','duration_seconds']

def stable_rows(comp,game,teams,p,pq,seg,lookup,ev):
    validate_ledger(p,ev)
    quality=pq.set_index('possession_id');bypos={k:g for k,g in seg.groupby('possession_id')}
    linked={k:g for k,g in ev[ev.possession_id.notna()].groupby('possession_id')}
    rows=[];counts=dict(candidate=len(p),supported=0,excluded_no_link=0,excluded_unknown=0,excluded_mixed=0,excluded_event_stint=0)
    for r in p.itertuples(index=False):
        pid=int(r.possession_id)
        if r.confidence!='SUPPORTED' or bool(quality.loc[pid,'empty_tail']):continue
        counts['supported']+=1
        g=bypos[pid];e=linked.get(pid)
        if e is None or e.empty:counts['excluded_no_link']+=1;continue
        if not set(e.stint_id)<=set(g.stint_id):counts['excluded_event_stint']+=1;continue
        sequence={s:[lookup[s][int(i)] for i in g.stint_id] for s in SIDES}
        if any(not x for seq in sequence.values() for x in seq):counts['excluded_unknown']+=1;continue
        a,b=(common_lineup(sequence[s]) for s in SIDES)
        if len(a)!=5 or len(b)!=5:counts['excluded_mixed']+=1;continue
        require(not set(a)&set(b),'MODEL_DUPLICATE_PLAYER_SIDES')
        s=r.offense_team_side;o='B' if s=='A' else 'A';ls={'A':a,'B':b}
        rows.append(dict(competition_id=comp,game_id=game,period_number=int(r.period_number),possession_id=pid,offense_team_side=s,offense_organisation_id=int(teams[s]['organisation_id']),defense_organisation_id=int(teams[o]['organisation_id']),offense_players=label(ls[s]),defense_players=label(ls[o]),points=int(r.points),duration_seconds=int(r.duration_seconds)))
    counts['model_possessions']=len(rows)
    require(counts['supported']==len(rows)+sum(v for k,v in counts.items() if k.startswith('excluded_')),'MODEL_SAMPLE_PARTITION')
    return rows,counts

def collect(data,comp,source_csv,*,schedule_records=None):
    frames=load_lineup_snapshot(data,comp,source_csv=source_csv);events=load_events(data,comp,source_csv);facts=[];quality=[];names={};members=defaultdict(set)
    for rec in (schedule_games(data,comp).to_dict('records') if schedule_records is None else schedule_records):
        game=int(rec['game_id']);path=data/'processed'/str(comp)/str(game);q=dict(competition_id=comp,game_id=game,eligible=False,reason='UNAVAILABLE',candidate=None,supported=None,model_possessions=0)
        try:
            teams=validate_box(read_game_table(path,'box_teams',comp,game),rec);periods=read_game_table(path,'period_scores',comp,game);n=validate_periods(periods,teams);require(n is not None,'INVALID_PERIOD_REFERENCE')
            players=read_game_table(path,'box_players',comp,game);require(not players.player_id.duplicated().any() and players.player_id.map(lambda x:integer(x) and x>0).all() and players.team_side.isin(SIDES).all(),'INVALID_PLAYER_ID')
            roster={s:set(players[players.team_side.eq(s)].player_id.astype(int)) for s in SIDES};require(all(len(roster[s])>=5 and players[players.team_side.eq(s)].organisation_id.eq(teams[s]['organisation_id']).all() for s in SIDES),'PLAYER_TEAM_MISMATCH')
            _,qq=game_data(comp,game,teams,periods,n,roster,frames,rec,onoff_players=roster)
            require(all(x['possession_eligible'] for x in qq),'MODEL_REFERENCE_'+str(qq[0]['possession_reason'])+'_'+str(qq[1]['possession_reason']))
            p=frames['possessions'][game];pq=frames['possession_quality'][game];seg=frames['possession_stints'][game];stints=frames['stints'][game]
            pbp=read_game_table(path,'pbp',comp,game);ev,el,ep=(events[k][game] for k in EVENT_TABLES);_,lookup,_=validate_events(pbp,ev,el,ep,stints,roster,teams,players)
            rows,c=stable_rows(comp,game,teams,p,pq,seg,lookup,ev);q.update(c)
            require({r['offense_team_side'] for r in rows}==set(SIDES),'NO_BOTH_DIRECTION_SAMPLE')
            q.update(eligible=True,reason='SUPPORTED_FULL_TEN_EVENT_CHECKED',model_possessions_a=sum(r['offense_team_side']=='A' for r in rows),model_possessions_b=sum(r['offense_team_side']=='B' for r in rows),model_points=sum(r['points'] for r in rows),coverage_supported_pct=100*len(rows)/c['supported']);facts.extend(rows)
            for r in players.to_dict('records'):
                pid=int(r['player_id']);names[pid]=(r.get('first_name'),r.get('last_name'));members[pid].add(str(teams[r['team_side']].get('team_code')))
        except (ValueError,KeyError,TypeError,AttributeError) as exc:q.update(reason=str(exc),model_possessions=0)
        quality.append(q)
    return pd.DataFrame(facts,columns=FACT),pd.DataFrame(quality),names,members

def design(facts, lineup_size=5):
    """Local sufficient statistics avoid a huge dense possession matrix."""
    off=[tuple(json.loads(x)) for x in facts.offense_players];deff=[tuple(json.loads(x)) for x in facts.defense_players]
    ids=sorted(set().union(*map(set,off),*map(set,deff)));index={pid:i for i,pid in enumerate(ids)};p=len(ids);blocks={};parent=list(range(p))
    def root(x):
        while parent[x]!=x:parent[x]=parent[parent[x]];x=parent[x]
        return x
    for game,ii in facts.groupby('game_id',sort=True).indices.items():
        active=sorted({index[x] for i in ii for x in off[i]+deff[i]});a=np.array(active,dtype=int);local={k:j for j,k in enumerate(active)};n=len(a);X=np.zeros((len(ii),2*n));y=facts.points.iloc[ii].to_numpy(dtype=float)
        for j,i in enumerate(ii):
            oi=[index[x] for x in off[i]];di=[index[x] for x in deff[i]]
            require(len(set(oi+di))==2*lineup_size and len(oi)==len(di)==lineup_size,'INVALID_MODEL_DESIGN')
            X[j,[local[k] for k in oi]]=1;X[j,[n+local[k] for k in di]]=-1
            for k in oi[1:]+di:parent[root(k)]=root(oi[0])
        cols=np.r_[a,a+p];blocks[int(game)]=(cols,X.T@X,X.sum(axis=0),X.T@y,float(y.sum()),float(y@y),len(y),a,(X[:,:n]>0).sum(axis=0),(X[:,n:]<0).sum(axis=0))
    roots=[root(i) for i in range(p)];mapping={r:i+1 for i,r in enumerate(sorted(set(roots)))}
    return ids,blocks,np.array([mapping[r] for r in roots])

def sufficient(blocks,games,p):
    G=np.zeros((2*p,2*p));sx=np.zeros(2*p);xy=np.zeros(2*p);sy=yy=0.;n=0;off=np.zeros(p,dtype=int);deff=off.copy()
    for game,w in games.items():
        if not w:continue
        c,g,x,b,t,u,k,a,o,d=blocks[game];G[np.ix_(c,c)]+=w*g;sx[c]+=w*x;xy[c]+=w*b;sy+=w*t;yy+=w*u;n+=w*k;off[a]+=w*o;deff[a]+=w*d
    require(n>0,'EMPTY_MODEL_SAMPLE')
    return G,sx,xy,sy,yy,n,off,deff

def center(stats):
    G,sx,xy,sy,_,n,*_=stats
    return G-np.outer(sx,sx)/n,xy-sx*sy/n,sx/n,sy/n

def spectral(stats,alphas):
    """Unpenalized intercept; alpha=0 is minimum-norm centered OLS."""
    G,b,m,y=center(stats);vals,V=np.linalg.eigh(G);tol=max(1.,float(vals[-1]))*1e-10;rank=int((vals>tol).sum());v=V.T@b;out={}
    for a in alphas:
        if a==0:coef=V@(v*np.divide(1.,vals,out=np.zeros_like(vals),where=vals>tol))
        else:coef=V@(v/(np.maximum(vals,0)+a))
        out[float(a)]=(coef,float(y-m@coef))
    return out,rank

def ridge(stats,alpha):
    G,b,m,y=center(stats);G.flat[::len(G)+1]+=alpha;coef=np.linalg.solve(G,b)
    return coef,float(y-m@coef)

def sse(stats,fit):
    G,sx,xy,sy,yy,n,*_=stats;b,c=fit
    return max(0.,float(yy-2*(b@xy+c*sy)+b@G@b+2*c*(sx@b)+n*c*c))

def weights(games):return {int(g):1 for g in games}

def folds(games,k,seed):
    games=np.array(sorted(games),dtype=int);require(2<=k<=len(games),'INSUFFICIENT_FOLDS')
    order=np.random.default_rng(seed).permutation(games)
    return [(sorted(set(games.tolist())-set(test.tolist())),sorted(test.tolist())) for test in np.array_split(order,k)]

def tune(blocks,games,p,grid,k,seed):
    totals=defaultdict(float);rows=[];n=0
    for i,(tr,te) in enumerate(folds(games,k,seed),1):
        train=sufficient(blocks,weights(tr),p);test=sufficient(blocks,weights(te),p);fits,_=spectral(train,grid);n+=test[5]
        for a in grid:
            err=sse(test,fits[a]);totals[a]+=err;rows.append(dict(fold=i,alpha=a,train_games=len(tr),test_games=len(te),test_possessions=test[5],sse=err,rmse_ppp=np.sqrt(err/test[5]),test_game_ids=json.dumps(te)))
    best=min(grid,key=lambda a:(totals[a]/n,-a))
    return best,rows

def effects(coef,p):return np.stack([coef[:p],coef[p:],coef[:p]+coef[p:]],axis=1)*100

def uncertainty(blocks,games,p,alpha,reps,seed,full):
    rng=np.random.default_rng(seed);draws=[];loo=[]
    for _ in range(reps):
        stat=sufficient(blocks,Counter(rng.choice(games,len(games),replace=True)),p);v=effects(ridge(stat,alpha)[0],p);v[(stat[6]==0)|(stat[7]==0),:]=np.nan;draws.append(v)
    for game in games:
        stat=sufficient(blocks,weights(g for g in games if g!=game),p);v=effects(ridge(stat,alpha)[0],p);v[(stat[6]==0)|(stat[7]==0),:]=np.nan;loo.append(v)
    d=np.array(draws);l=np.array(loo);out=[]
    for i in range(p):
        dd=d[:,i,:];dd=dd[np.isfinite(dd).all(axis=1)];ll=l[:,i,:];ll=ll[np.isfinite(ll).all(axis=1)]
        row=dict(bootstrap_valid_draws=len(dd),loo_valid_fits=len(ll))
        for j,k in enumerate(('off','def','net')):
            row.update({f'rapm_{k}_bootstrap_p025':np.quantile(dd[:,j],.025) if len(dd)>=max(20,int(.8*reps)) else np.nan,f'rapm_{k}_bootstrap_p975':np.quantile(dd[:,j],.975) if len(dd)>=max(20,int(.8*reps)) else np.nan,f'rapm_{k}_loo_max_abs_shift':np.max(np.abs(ll[:,j]-full[i,j])) if len(ll) else np.nan})
        out.append(row)
    return out

def fit_models(facts,*,grid=GRID,reps=100,seed=SEED):
    require(len(facts)>0 and not facts.duplicated(['game_id','possession_id']).any(),'NO_OR_DUPLICATE_MODEL_ROWS')
    require(all(np.isfinite(a) and a>0 for a in grid) and len(grid)>0 and reps>=20,'INVALID_MODEL_CONFIGURATION')
    require(facts.points.map(integer).all(),'INVALID_MODEL_OUTCOME')
    ids,blocks,components=design(facts);p=len(ids);games=sorted(blocks);require(len(games)>=5,'RAPM_REQUIRES_AT_LEAST_FIVE_ELIGIBLE_GAMES')
    alpha,cv=tune(blocks,games,p,grid,5,seed);outer=[]
    team_facts=facts.copy();team_facts['offense_players']=facts.offense_organisation_id.map(lambda x:json.dumps([int(x)]));team_facts['defense_players']=facts.defense_organisation_id.map(lambda x:json.dumps([int(x)]));team_ids,team_blocks,_=design(team_facts,lineup_size=1);tp=len(team_ids)
    for i,(tr,te) in enumerate(folds(games,5,seed+1),1):
        a,_=tune(blocks,tr,p,grid,min(4,len(tr)),seed+i+10);train=sufficient(blocks,weights(tr),p);test=sufficient(blocks,weights(te),p);fits,_=spectral(train,(0.,a));baseline=(np.zeros(2*p),train[3]/train[5]);unseen=int((test[1][:p][train[6]==0]).sum()-(test[1][p:][train[7]==0]).sum())
        ta,_=tune(team_blocks,tr,tp,grid,min(4,len(tr)),seed+i+10);ttrain=sufficient(team_blocks,weights(tr),tp);ttest=sufficient(team_blocks,weights(te),tp);tfit=ridge(ttrain,ta)
        for name,fit,aa,ts in [('BASELINE',baseline,0.,test),('APM',fits[0.],0.,test),('RAPM',fits[a],a,test),('TEAM_RIDGE',tfit,ta,ttest)]:
            err=sse(ts,fit);outer.append(dict(fold=i,model=name,alpha=aa,train_games=len(tr),test_games=len(te),test_game_ids=json.dumps(te),test_possessions=test[5],unseen_player_role_exposures=unseen,sse=err,rmse_ppp=np.sqrt(err/test[5])))
    stat=sufficient(blocks,weights(games),p);fits,rank=spectral(stat,(0.,alpha));apm=effects(fits[0.][0],p);rapm=effects(fits[alpha][0],p);unc=uncertainty(blocks,games,p,alpha,reps,seed+100,rapm)
    exposures=defaultdict(set)
    for game,b in blocks.items():
        for i in b[7]:exposures[int(i)].add(game)
    result=[]
    for i,pid in enumerate(ids):
        o,d=int(stat[6][i]),int(stat[7][i]);ng=len(exposures[i]);row=dict(player_id=pid,games=ng,off_possessions=o,def_possessions=d,component_id=int(components[i]),sample_flag='ADEQUATE_EXPOSURE_HEURISTIC' if min(o,d)>=100 and ng>=5 else 'LOW_EXPOSURE',**unc[i])
        for j,k in enumerate(('off','def','net')):
            valid=(o>0 if k=='off' else d>0 if k=='def' else o>0 and d>0)
            row['apm_'+k]=apm[i,j] if valid else np.nan;row['rapm_'+k]=rapm[i,j] if valid else np.nan
        result.append(row)
    metrics=pd.DataFrame(outer);summary=dict(alpha=alpha,alpha_at_grid_boundary=alpha in (min(grid),max(grid)),players=p,games=len(games),possessions=stat[5],intercept_pp100=100*fits[alpha][1],apm_intercept_pp100=100*fits[0.][1],design_rank=rank,design_columns=2*p,rank_deficiency=2*p-rank,connected_components=len(set(components)),bootstrap_reps=reps,seed=seed,alpha_grid=json.dumps(list(grid)),model='SPLIT_POSSESSION_OFF_DEF',sample='SUPPORTED_FULL_TEN_EVENT_CHECKED')
    for name,g in metrics.groupby('model'):summary[name.lower()+'_nested_cv_rmse_ppp']=np.sqrt(g.sse.sum()/g.test_possessions.sum())
    summary['rapm_beats_mean_baseline']=summary['rapm_nested_cv_rmse_ppp']<summary['baseline_nested_cv_rmse_ppp'];summary['rapm_beats_team_baseline']=summary['rapm_nested_cv_rmse_ppp']<summary['team_ridge_nested_cv_rmse_ppp']
    return pd.DataFrame(result),pd.DataFrame(cv),metrics,pd.DataFrame([summary])

def build_rapm_tables(data,comp,*,source_csv=False,allow_unavailable=False):
    facts,q,names,members=collect(Path(data),comp,source_csv)
    if allow_unavailable and facts.game_id.nunique()<5:
        empty = lambda: pd.DataFrame({'competition_id':pd.Series(dtype='int64')})
        return {'rapm_player_ratings':empty(),'rapm_model_summary':empty(),
                'rapm_alpha_cv':empty(),'rapm_nested_cv':empty(),
                'rapm_possession_sample':facts,'rapm_quality':q}
    players,cv,outer,summary=fit_models(facts)
    players['first_name']=players.player_id.map(lambda x:names[x][0]);players['last_name']=players.player_id.map(lambda x:names[x][1]);players['team_codes']=players.player_id.map(lambda x:json.dumps(sorted(members[x])));players['alpha']=summary.alpha.iloc[0]
    for t in (players,cv,outer,summary):t.insert(0,'competition_id',comp)
    return {'rapm_player_ratings':players,'rapm_model_summary':summary,'rapm_alpha_cv':cv,'rapm_nested_cv':outer,'rapm_possession_sample':facts,'rapm_quality':q}
