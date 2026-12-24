"""Retrospective competition strength and opponent-adjusted shooting (3.8B)."""
import argparse
import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
import pandas as pd
from .team_stats import build_team_tables
from .player_stats import build_player_tables
from .scouting import Policy, build_comparison_tables
from .rapm_inventory import load_schedule, metadata


@dataclass(frozen=True)
class StrengthPolicy:
    ridge_games: float = 3.
    prior_attempts: float = 100.
    min_reference_games: int = 2
    min_coverage: float = .8
    def __post_init__(self):
        if not (np.isfinite(self.ridge_games) and self.ridge_games>0 and np.isfinite(self.prior_attempts) and self.prior_attempts>=0 and self.min_reference_games>=1 and 0<self.min_coverage<=1):
            raise ValueError('INVALID_STRENGTH_POLICY')


def schedule_team_id(value):
    """Accept exact positive integral CSV IDs, never truncate fractional IDs."""
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number <= 0 or number > 2**63-1 or number != number.to_integral_value():
            raise ValueError('INVALID_SCHEDULE_TEAM_ID')
        return int(number)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError('INVALID_SCHEDULE_TEAM_ID: '+str(value)) from exc


def schedule_pairs(s):
    rows=[]
    for r in s[s.status_code.isin(('VALID','CLOS'))].itertuples():
        a,b=schedule_team_id(r.team_a_organisation_id),schedule_team_id(r.team_b_organisation_id)
        if a<=0 or b<=0 or a==b:raise ValueError('INVALID_SCHEDULE_TEAMS')
        rows.extend([(int(r.game_id),a,b),(int(r.game_id),b,a)])
    out=pd.DataFrame(rows,columns=['game_id','organisation_id','opp_organisation_id'])
    if out.duplicated(['game_id','organisation_id']).any():raise ValueError('DUPLICATE_SCHEDULE_GAME')
    return out


def game_facts(g,s):
    keys=['game_id','organisation_id','opp_organisation_id']
    if g.empty:raise ValueError('NO_VERIFIED_TEAM_GAMES')
    if g.duplicated(['game_id','organisation_id']).any():raise ValueError('DUPLICATE_TEAM_GAME')
    if len(g.merge(s,on=keys,validate='one_to_one'))!=len(g):raise ValueError('TEAM_SCHEDULE_MISMATCH')
    cols=['points','fg_attempted','ft_attempted','fg_made','fg3_made','estimated_possessions']
    a=s.merge(g[keys+cols],on=keys,how='left',validate='one_to_one')
    a['ts_n']=a.points; a['ts_d']=2*(a.fg_attempted+.44*a.ft_attempted)
    a['efg_n']=a.fg_made+.5*a.fg3_made; a['efg_d']=a.fg_attempted
    a['rating_ok']=np.isfinite(a.points)&np.isfinite(a.estimated_possessions)&a.estimated_possessions.gt(0)
    a['rating_ok']=a.rating_ok & a.groupby('game_id').rating_ok.transform('all')
    return a


def components(g):
    parent={int(v):int(v) for v in pd.concat([g.organisation_id,g.opp_organisation_id]).unique()}
    def root(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]];x=parent[x]
        return x
    for a,b in zip(g.organisation_id,g.opp_organisation_id):
        a,b=root(int(a)),root(int(b));parent[max(a,b)]=min(a,b)
    return {x:root(x) for x in parent}


def fit_ratings(facts,p):
    """Points/100 estimated possessions = intercept + offense - defense.
    Ridge penalty in equivalent average team-game observations, within components.
    """
    g=facts[facts.rating_ok];conn=components(g);result={}
    for c in sorted(set(conn.values())):
        ids=sorted(k for k,v in conn.items() if v==c); lookup={v:i for i,v in enumerate(ids)};n=len(ids)
        a=g[g.organisation_id.isin(ids)];m=len(a)
        X=np.zeros((m,2*n));i=np.arange(m)
        X[i,[lookup[v] for v in a.organisation_id]]=1
        X[i,[n+lookup[v] for v in a.opp_organisation_id]]=-1
        w=a.estimated_possessions.to_numpy(float);w=w/w.mean();y=100*a.points.to_numpy(float)/a.estimated_possessions.to_numpy(float)
        xm=np.average(X,axis=0,weights=w);ym=np.average(y,weights=w);Z=X-xm
        b=np.linalg.solve(Z.T@(w[:,None]*Z)+p.ridge_games*np.eye(2*n),Z.T@(w*(y-ym)))
        intercept=ym-xm@b
        for k,j in lookup.items():
            count=int(a.organisation_id.eq(k).sum());scheduled=int(facts.organisation_id.eq(k).sum())
            result[k]=dict(component_id=c,component_teams=n,reference_games=count,scheduled_games=scheduled,reference_coverage_pct=100*count/scheduled,
                adjusted_ortg=intercept+b[j],adjusted_drtg=intercept-b[n+j],adjusted_net_rating=b[j]+b[n+j],component_baseline=intercept,
                rating_status='ELIGIBLE' if count>=p.min_reference_games and count>=p.min_coverage*scheduled else 'LOW_REFERENCE_COVERAGE_OR_GAMES')
    return result


def shooting_reference(facts,team,opp,metric,p):
    """Opponent allowance excluding every game vs focal team; prior also excludes focal team."""
    n,d=metric+'_n',metric+'_d'
    prior=facts[(facts.organisation_id!=team)&(facts.opp_organisation_id!=team)]
    valid=lambda g: g[np.isfinite(g[n])&np.isfinite(g[d])&g[d].gt(0)]
    ref=prior[prior.opp_organisation_id.eq(opp)];a=valid(ref);b=valid(prior)
    count=len(a);den=float(a[d].sum());out=dict(reference_games=count,reference_scheduled_games=len(ref),reference_denominator=den,expected_pct=np.nan,prior_pct=np.nan)
    if count<p.min_reference_games or count<p.min_coverage*len(ref):return dict(out,status='LOW_REFERENCE_COVERAGE_OR_GAMES')
    if len(b)<p.min_coverage*len(prior) or b[d].sum()<=0:return dict(out,status='LOW_PRIOR_COVERAGE')
    avg=float(b[n].sum()/b[d].sum());strength=p.prior_attempts*(2 if metric=='ts' else 1)
    return dict(out,status='ELIGIBLE',prior_pct=100*avg,expected_pct=100*(a[n].sum()+strength*avg)/(den+strength))


def build_context(facts,p):
    full=fit_ratings(facts,p);cache={};shoot={};rows=[]
    for r in facts.itertuples():
        a,b=int(r.organisation_id),int(r.opp_organisation_id);pair=tuple(sorted((a,b)))
        if pair not in cache:
            ref=facts[~((facts.organisation_id.eq(a)&facts.opp_organisation_id.eq(b))|(facts.organisation_id.eq(b)&facts.opp_organisation_id.eq(a)))];cache[pair]=fit_ratings(ref,p)
        ref=cache[pair];t,o=ref.get(a),ref.get(b);status='ELIGIBLE'
        if not t or not o:status='NO_REFERENCE_RATING'
        elif t['component_id']!=o['component_id']:status='DISCONNECTED_REFERENCE'
        elif t['rating_status']!='ELIGIBLE' or o['rating_status']!='ELIGIBLE':status='LOW_REFERENCE_COVERAGE_OR_GAMES'
        row=dict(game_id=r.game_id,organisation_id=a,opp_organisation_id=b,sos_status=status,opp_reference_games=o['reference_games'] if o else 0,
                 reference_component_id=o['component_id'] if o else None,reference_component_teams=o['component_teams'] if o else None,
                 full_component_id=full.get(a,{}).get('component_id'))
        for k in ('adjusted_ortg','adjusted_drtg','adjusted_net_rating'):
            row['opp_'+k]=o[k] if status=='ELIGIBLE' else np.nan
        for m in ('ts','efg'):
            key=(a,b,m)
            if key not in shoot:shoot[key]=shooting_reference(facts,a,b,m,p)
            row.update({m+'_'+k:v for k,v in shoot[key].items()})
        rows.append(row)
    return pd.DataFrame(rows),full


def team_summary(ctx,full,p):
    rows=[]
    for org,g in ctx.groupby('organisation_id'):
        r=dict(organisation_id=org,scheduled_games=len(g),**{k:v for k,v in full.get(org,{}).items() if k!='scheduled_games'})
        for k in ('component_id','component_teams','reference_games','reference_coverage_pct','adjusted_ortg','adjusted_drtg','adjusted_net_rating','component_baseline'):r.setdefault(k,np.nan)
        r.setdefault('rating_status','NO_REFERENCE_RATING');valid=g.sos_status.eq('ELIGIBLE');n=int(valid.sum());r.update(sos_games=n,sos_coverage_pct=100*n/len(g))
        ok=n>=p.min_reference_games and n>=p.min_coverage*len(g)
        r['sos_status']='ELIGIBLE' if ok else 'LOW_SOS_COVERAGE'
        for k in ('adjusted_ortg','adjusted_drtg','adjusted_net_rating'):r['sos_opp_'+k]=g.loc[valid,'opp_'+k].mean() if ok else np.nan
        rows.append(r)
    return pd.DataFrame(rows)


def player_summary(games,profiles,ctx,p):
    keys=['game_id','organisation_id','opp_organisation_id'];g=games.merge(ctx,on=keys,how='left',validate='many_to_one')
    if len(g)!=len(games) or g.sos_status.isna().any():raise ValueError('PLAYER_CONTEXT_MISMATCH')
    profile=profiles.set_index('player_id');rows=[]
    for pid,gg in g.groupby('player_id'):
        a=gg[gg.participation.eq('PLAYED')];pr=profile.loc[pid];r=dict(player_id=pid,games_played=len(a),base_status=pr.base_status)
        minutes=a.minutes.where(a.minutes_reference_ok.eq(True)&a.minutes.gt(0));valid=minutes.notna()&a.sos_status.eq('ELIGIBLE');total=float(minutes.sum());matched=float(minutes[valid].sum())
        r.update(sos_matched_games=int(valid.sum()),sos_matched_minutes=matched,sos_verified_minutes=total,sos_minutes_coverage_pct=100*matched/total if total>0 else np.nan)
        ok=pr.base_status=='ELIGIBLE' and len(a)>0 and valid.sum()>=p.min_coverage*len(a) and total>0 and matched>=p.min_coverage*total
        mixed=a.loc[valid,'full_component_id'].nunique()>1
        ok=ok and not mixed
        r['sos_status']='ELIGIBLE' if ok else pr.base_status if pr.base_status!='ELIGIBLE' else 'DISCONNECTED_PLAYER_TEAMS' if mixed else 'LOW_SOS_COVERAGE'
        for k in ('adjusted_ortg','adjusted_drtg','adjusted_net_rating'):r['sos_opp_'+k]=np.average(a.loc[valid,'opp_'+k],weights=minutes[valid]) if ok else np.nan
        for m in ('ts','efg'):
            n,d=m+'_pct_numerator',m+'_pct_denominator';expected=m+'_expected_pct'
            observed=np.isfinite(a[n])&np.isfinite(a[d])&a[d].gt(0);valid=observed&a[m+'_status'].eq('ELIGIBLE')&np.isfinite(a[expected]);den=float(a.loc[valid,d].sum());all_den=float(a.loc[observed,d].sum());baseline=pr[m+'_benchmark_pct'];base_status=pr['relative_'+m+'_status']
            minimum=60 if m=='ts' else 25
            status=base_status if base_status!='ELIGIBLE' else 'LOW_MATCHED_SHOOTING_COVERAGE' if not all_den or den<p.min_coverage*all_den or (valid.sum()<p.min_coverage*observed.sum()) or den<minimum else 'ELIGIBLE'
            r.update({m+'_status':status,m+'_matched_games':int(valid.sum()),m+'_matched_denominator':den,m+'_total_observed_denominator':all_den,m+'_exposure_coverage_pct':100*den/all_den if all_den else np.nan})
            actual=100*a.loc[valid,n].sum()/den if den else np.nan;exp=np.average(a.loc[valid,expected],weights=a.loc[valid,d]) if den else np.nan
            for k,v in {'matched_observed_pct':actual,'expected_pct':exp,'above_opponent_expected_pp':actual-exp,'opponent_adjusted_pct':baseline+actual-exp,'opponent_adjusted_added_points':(actual-exp)*den/100 if m=='ts' else np.nan}.items():
                if k=='opponent_adjusted_added_points' and m!='ts':continue
                r[m+'_'+k]=v if status=='ELIGIBLE' else np.nan
        rows.append(r)
    return pd.DataFrame(rows)


def build_strength_tables(data,comp,p=StrengthPolicy(),*,team_frames=None,player_frames=None,scouting_frames=None):
    data=Path(data);s=load_schedule(data/'metadata'/str(comp)/'schedule.csv',comp);meta=metadata(s)
    if meta['discipline']!='Basketball':raise ValueError('UNSUPPORTED_OR_UNKNOWN_DISCIPLINE')
    pairs=schedule_pairs(s)
    tf=build_team_tables(data,comp,box_only=True) if team_frames is None else team_frames
    pf=build_player_tables(data,comp,box_only=True,team_frames=tf) if player_frames is None else player_frames
    q=pf['player_analytics_quality'];expected=set(map(tuple,pairs[['game_id','organisation_id']].to_numpy()))
    if len(q)!=len(pairs) or set(map(tuple,q[['game_id','organisation_id']].to_numpy()))!=expected:raise ValueError('PLAYER_QUALITY_SCHEDULE_MISMATCH')
    base=Policy(min_coverage=p.min_coverage)
    # Supplied scouting frames must have been built with this exact policy.
    profiles=(build_comparison_tables(pf,meta,base) if scouting_frames is None else scouting_frames)['scouting_player_profiles']
    facts=game_facts(tf['team_game_stats'],pairs);ctx,full=build_context(facts,p)
    tables={'strength_team_ratings':team_summary(ctx,full,p),'strength_game_context':ctx,'strength_player_adjustments':player_summary(pf['player_game_stats'],profiles,ctx,p)}
    for df in tables.values():df.insert(0,'competition_id',comp)
    return tables,meta,base


def run(data,comp,p=StrengthPolicy()):
    data=Path(data);tables,meta,base=build_strength_tables(data,comp,p)
    target=data/'analytics'/'schedule_strength'/'csv'/'competitions'/str(comp)
    target.mkdir(parents=True,exist_ok=True)
    manifest=dict(schema_version='1.0',analytics_type='retrospective_schedule_strength',competition_id=comp,created_utc=datetime.now(timezone.utc).isoformat(),policy=asdict(p),player_policy=asdict(base),competition_metadata=meta,source='validated_box_estimated_possessions',rating_reference='exclude_all_games_between_pair',shooting_reference='exclude_all_games_involving_focal_team',not_predictive=True,tables={})
    with TemporaryDirectory(dir=target) as tmp:
        stage=Path(tmp)
        for name,df in tables.items():
            file=name+'.csv';df.to_csv(stage/file,index=False,encoding='utf-8-sig');manifest['tables'][name]={'file':file,'rows':len(df)}
        (stage/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        (target/'manifest.json').unlink(missing_ok=True)
        for f in stage.glob('*.csv'):f.replace(target/f.name)
        (stage/'manifest.json').replace(target/'manifest.json')
    for k,v in tables.items():print(k+':',len(v),'rows')
    for name,df in tables.items():
        for col in ('rating_status','sos_status','ts_status','efg_status'):
            if col in df:print(name,col,df[col].value_counts().to_dict())
    print('Output:',target);return tables


def main():
    from config import DATA_DIR
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('competition_id',type=int);a.add_argument('--data-dir',type=Path,default=DATA_DIR);a.add_argument('--ridge-games',type=float,default=3);a.add_argument('--prior-attempts',type=float,default=100);a.add_argument('--min-reference-games',type=int,default=2);a.add_argument('--min-coverage',type=float,default=.8);x=a.parse_args();run(x.data_dir,x.competition_id,StrengthPolicy(x.ridge_games,x.prior_attempts,x.min_reference_games,x.min_coverage))

if __name__=='__main__':main()
